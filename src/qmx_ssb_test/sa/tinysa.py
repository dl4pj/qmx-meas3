"""tinySA / tinySA Ultra backend using tsapython (LC-Linkous/tinySA_python)."""

from __future__ import annotations

import re
from typing import Any

from qmx_ssb_test.sa.base import Capture
from qmx_ssb_test.schema import InstrumentInfo

_FLOAT_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")

# tinySA RBW is set in kHz (tsapython docstring: auto|3..600). The classic
# tinySA floor is 3 kHz; finer values silently become "auto", which is worse.
TINY_SA_MIN_RBW_KHZ = 3


def tiny_sa_rbw_khz(rbw_hz: float) -> int:
    """Quantize a requested RBW in Hz to the nearest tinySA-supported kHz."""
    return max(TINY_SA_MIN_RBW_KHZ, int(round(rbw_hz / 1000.0)))


class TinySaError(RuntimeError):
    pass


class TinySaAnalyzer:
    """Spectrum analyzer backend using tsapython."""

    def __init__(self, port: str, timeout_s: float = 30.0) -> None:
        from tsapython import tinySA

        self.port = port
        self.timeout_s = timeout_s
        self._tsa = tinySA()
        if not self._tsa.connect(port, timeout=timeout_s):
            raise TinySaError(f"Could not open tinySA on port {port}")
        self._center_hz = 0.0
        self._span_hz = 0.0
        self._rbw_hz = 0.0
        self._info: InstrumentInfo | None = None

    def identify(self) -> InstrumentInfo:
        raw = self._tsa.info()
        text = ""
        if isinstance(raw, (bytes, bytearray)):
            text = raw.decode("ascii", errors="replace")
        elif raw is not None:
            text = str(raw)
        clean_text = " ".join(text.split())
        self._info = InstrumentInfo(
            backend="tinysa",
            idn=clean_text or "tinySA",
            resource=self.port,
        )
        return self._info

    def configure(
        self,
        center_hz: float,
        span_hz: float,
        rbw_hz: float,
        ref_level_dbm: float,
    ) -> None:
        self._center_hz = center_hz
        self._span_hz = span_hz
        rbw_khz = tiny_sa_rbw_khz(rbw_hz)
        self._rbw_hz = float(rbw_khz * 1000.0)

        self._tsa.pause()
        self._tsa.set_sweep_center(int(center_hz))
        self._tsa.set_sweep_span(int(span_hz))
        self._tsa.rbw(rbw_khz)
        self._tsa.trace_reflevel(ref_level_dbm)

    def capture(self) -> Capture:
        self._tsa.config_sweep()
        self._tsa.wait(None)
        raw = self._tsa.data(2)
        powers = _parse_floats(raw)
        if len(powers) < 8:
            raise TinySaError(f"tinySA data 2 returned too few points ({len(powers)})")
        freqs = self._frequency_axis(len(powers))
        info = self._info or InstrumentInfo(backend="tinysa", resource=self.port)
        return Capture(
            frequency_hz=freqs,
            power_dbm_sa=powers,
            center_hz=self._center_hz,
            span_hz=self._span_hz,
            rbw_hz=self._rbw_hz,
            instrument=info,
        )

    def _frequency_axis(self, n: int) -> list[float]:
        try:
            raw = self._tsa.frequencies()
            freqs = _parse_floats(raw)
            if len(freqs) == n:
                return freqs
        except Exception:
            pass
        start = self._center_hz - self._span_hz / 2.0
        stop = self._center_hz + self._span_hz / 2.0
        if n == 1:
            return [self._center_hz]
        step = (stop - start) / (n - 1)
        return [start + i * step for i in range(n)]

    def close(self) -> None:
        try:
            self._tsa.resume()
        except Exception:
            pass
        try:
            self._tsa.disconnect()
        except Exception:
            pass


def looks_like_tinysa(port: str, timeout_s: float = 2.0) -> bool:
    try:
        sa = TinySaAnalyzer(port, timeout_s=timeout_s)
    except Exception:
        return False
    try:
        info = sa.identify()
        text = (info.idn or "").lower()
        return "tinysa" in text or "tiny sa" in text
    except Exception:
        return False
    finally:
        try:
            sa.close()
        except Exception:
            pass


def _parse_floats(data: Any) -> list[float]:
    if isinstance(data, (bytes, bytearray)):
        text = data.decode("ascii", errors="replace")
    else:
        text = str(data or "")
    values: list[float] = []
    for token in _FLOAT_RE.findall(text):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def list_serial_ports() -> list[Any]:
    from serial.tools import list_ports

    return list(list_ports.comports())
