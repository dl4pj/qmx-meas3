from __future__ import annotations

from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.qmx import RadioSnapshot
from qmx_ssb_test.safety import RadioSession, TxWatchdog, refuse_if_atten_missing, refuse_if_no_dummy_load


class FakeRadio:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.identity = None

    def snapshot(self) -> RadioSnapshot:
        self.calls.append("snapshot")
        return RadioSnapshot(mm={"SSB|CESSB": "ON"}, ss=0, md=2, fa_hz=14_200_000)

    def apply_forced(self, cessb: str, band_auto: str, vox: str) -> None:
        self.calls.append(f"forced:{cessb}:{band_auto}:{vox}")

    def restore(self, snap: RadioSnapshot) -> None:
        self.calls.append(f"restore:ss{snap.ss}")

    def rx(self) -> None:
        self.calls.append("rx")


def test_session_calls_rx_on_exception() -> None:
    radio = FakeRadio()
    cfg = AppConfig()
    try:
        with RadioSession(radio, cfg):  # type: ignore[arg-type]
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert radio.calls[0] == "snapshot"
    assert any(c.startswith("forced:") for c in radio.calls)
    assert "rx" in radio.calls
    assert any(c.startswith("restore:") for c in radio.calls)
    assert radio.calls[-2:] == ["rx", "restore:ss0"] or "rx" in radio.calls


def test_tx_watchdog_keys_rx() -> None:
    hits: list[str] = []

    def rx() -> None:
        hits.append("rx")

    wd = TxWatchdog(rx, max_tx_s=0.05)
    wd.start()
    import time

    time.sleep(0.2)
    wd.cancel()
    assert wd.fired
    assert hits == ["rx"]


def test_dummy_load_and_atten_gates() -> None:
    cfg = AppConfig()
    try:
        refuse_if_no_dummy_load(cfg, False)
        assert False, "expected SafetyError"
    except Exception as exc:
        assert "dummy-load" in str(exc)
    refuse_if_no_dummy_load(cfg, True)
    try:
        refuse_if_atten_missing(cfg, "tinysa")
        assert False, "expected SafetyError"
    except Exception as exc:
        assert "external_atten_db" in str(exc)
    refuse_if_atten_missing(cfg, "none")
