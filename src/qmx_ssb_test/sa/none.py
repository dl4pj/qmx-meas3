"""No-instrument spectrum backend. configure/capture are no-ops."""

from __future__ import annotations

from qmx_ssb_test.sa.base import Capture, SpectrumAnalyzer
from qmx_ssb_test.schema import InstrumentInfo


class NoneAnalyzer:
    def identify(self) -> InstrumentInfo:
        return InstrumentInfo(backend="none", idn=None, resource=None)

    def configure(
        self,
        center_hz: float,
        span_hz: float,
        rbw_hz: float,
        ref_level_dbm: float,
    ) -> None:
        return None

    def capture(self) -> Capture:
        raise RuntimeError("none backend has no capture; skip at the sweep layer")

    def close(self) -> None:
        return None


def is_none(sa: SpectrumAnalyzer) -> bool:
    return isinstance(sa, NoneAnalyzer)
