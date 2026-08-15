"""Always-RX restore of QMX session state, TX watchdog, and pre-sweep gates."""

from __future__ import annotations

import signal
import threading
from types import FrameType, TracebackType
from typing import Callable

from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.qmx import QmxRadio, RadioSnapshot


class SafetyError(RuntimeError):
    pass


class TxWatchdog:
    """Hard TX cap: a daemon thread keys RX if the main thread wedges."""

    def __init__(self, rx: Callable[[], None], max_tx_s: float) -> None:
        self._rx = rx
        self._max_tx_s = max_tx_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.fired = False

    def start(self) -> None:
        self._stop.clear()
        self.fired = False
        self._thread = threading.Thread(target=self._run, name="qmx-tx-watchdog", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        if not self._stop.wait(self._max_tx_s):
            self.fired = True
            try:
                self._rx()
            except Exception:
                pass

    def cancel(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None


class RadioSession:
    """Snapshot menus + SS/MD/FA on enter; RX + restore on exit, SIGINT, or exception."""

    def __init__(self, radio: QmxRadio, config: AppConfig) -> None:
        self.radio = radio
        self.config = config
        self.snapshot: RadioSnapshot | None = None
        self._prev_handlers: dict[int, object] = {}

    def __enter__(self) -> RadioSession:
        self.snapshot = self.radio.snapshot()
        self.radio.apply_forced(
            self.config.forced.cessb,
            self.config.forced.band_auto_ulsb,
            self.config.forced.vox,
        )
        self._install_signals()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self.radio.rx()
            if self.snapshot is not None:
                self.radio.restore(self.snapshot)
        finally:
            self._restore_signals()
        return None

    def _install_signals(self) -> None:
        for sig in _handled_signals():
            self._prev_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, self._on_signal)

    def _restore_signals(self) -> None:
        for sig, handler in self._prev_handlers.items():
            signal.signal(sig, handler)  # type: ignore[arg-type]
        self._prev_handlers.clear()

    def _on_signal(self, signum: int, frame: FrameType | None) -> None:
        try:
            self.radio.rx()
            if self.snapshot is not None:
                self.radio.restore(self.snapshot)
        finally:
            raise SystemExit(128 + signum)


def _handled_signals() -> list[int]:
    sigs = [signal.SIGINT]
    if hasattr(signal, "SIGTERM"):
        sigs.append(signal.SIGTERM)
    return sigs


def refuse_if_no_dummy_load(config: AppConfig, i_am_on_a_dummy_load: bool) -> None:
    if i_am_on_a_dummy_load or config.safety.dummy_load_ack:
        return
    raise SafetyError(
        "Refusing to transmit: pass --i-am-on-a-dummy-load or set safety.dummy_load_ack: true"
    )


def refuse_if_atten_missing(config: AppConfig, backend: str) -> None:
    if backend in ("tinysa", "fsw") and config.rf.external_atten_db is None:
        raise SafetyError(
            f"Refusing to TX toward {backend}: set rf.external_atten_db "
            "(5 W is +37 dBm; tinySA input is typically ≤ +10 dBm)"
        )


def refuse_if_swr_locked(radio: QmxRadio, reset_swr: bool) -> None:
    locked = radio.sr_locked()
    if not locked:
        return
    if reset_swr:
        radio.reset_swr_lock()
        return
    raise SafetyError(
        "SWR protection is locked (SR1). Pass --reset-swr to clear it, or fix the load."
    )
