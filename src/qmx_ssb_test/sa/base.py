"""Spectrum analyzer protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from qmx_ssb_test.schema import InstrumentInfo


@dataclass
class Capture:
    frequency_hz: list[float]
    power_dbm_sa: list[float]
    center_hz: float
    span_hz: float
    rbw_hz: float
    instrument: InstrumentInfo = field(
        default_factory=lambda: InstrumentInfo(backend="none")
    )


@runtime_checkable
class SpectrumAnalyzer(Protocol):
    def identify(self) -> InstrumentInfo: ...
    def configure(
        self,
        center_hz: float,
        span_hz: float,
        rbw_hz: float,
        ref_level_dbm: float,
    ) -> None: ...
    def capture(self) -> Capture: ...
    def close(self) -> None: ...
