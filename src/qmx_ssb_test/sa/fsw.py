"""R&S FSW via VISA/SCPI. Qualification uses the raw trace, not TOI helpers."""

from __future__ import annotations

from qmx_ssb_test.sa.base import Capture
from qmx_ssb_test.schema import InstrumentInfo


class FswError(RuntimeError):
    pass


def _require_pyvisa():
    try:
        import pyvisa
    except ImportError as exc:
        raise FswError(
            "FSW backend requires pyvisa. Install with: pip install qmx-ssb-test[fsw]"
        ) from exc
    return pyvisa


class FswAnalyzer:
    def __init__(self, resource: str, timeout_ms: int = 30000) -> None:
        pyvisa = _require_pyvisa()
        self.resource = resource
        rm = pyvisa.ResourceManager()
        self._inst = rm.open_resource(resource)
        self._inst.timeout = timeout_ms
        self._center_hz = 0.0
        self._span_hz = 0.0
        self._rbw_hz = 0.0
        self._info: InstrumentInfo | None = None

    def identify(self) -> InstrumentInfo:
        idn = str(self._inst.query("*IDN?")).strip()
        self._info = InstrumentInfo(backend="fsw", idn=idn, resource=self.resource)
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
        self._rbw_hz = rbw_hz
        self._inst.write(f"FREQ:CENT {center_hz}")
        self._inst.write(f"FREQ:SPAN {span_hz}")
        self._inst.write(f"BAND:RES {rbw_hz}")
        self._inst.write(f"DISP:TRAC:Y:RLEV {ref_level_dbm}")
        self._inst.write("INIT:CONT OFF")

    def capture(self) -> Capture:
        self._inst.write("INIT:IMM")
        self._inst.write("*WAI")
        raw = self._inst.query("TRAC:DATA? TRACE1")
        powers = [float(x) for x in raw.replace(",", " ").split() if x]
        n = len(powers)
        if n < 8:
            raise FswError(f"FSW TRACE1 returned too few points ({n})")
        try:
            n_pts = int(float(self._inst.query("SWE:POIN?")))
            if n_pts == n:
                pass
        except Exception:
            n_pts = n
        start = self._center_hz - self._span_hz / 2.0
        stop = self._center_hz + self._span_hz / 2.0
        if n == 1:
            freqs = [self._center_hz]
        else:
            step = (stop - start) / (n - 1)
            freqs = [start + i * step for i in range(n)]
        info = self._info or InstrumentInfo(backend="fsw", resource=self.resource)
        return Capture(
            frequency_hz=freqs,
            power_dbm_sa=powers,
            center_hz=self._center_hz,
            span_hz=self._span_hz,
            rbw_hz=self._rbw_hz,
            instrument=info,
        )

    def close(self) -> None:
        try:
            self._inst.close()
        except Exception:
            pass


def probe_fsw(resource: str | None) -> FswAnalyzer | None:
    if not resource:
        return None
    try:
        sa = FswAnalyzer(resource)
        sa.identify()
        return sa
    except Exception:
        try:
            sa.close()  # type: ignore[possibly-undefined]
        except Exception:
            pass
        return None
