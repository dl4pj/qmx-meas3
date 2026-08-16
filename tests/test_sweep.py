from __future__ import annotations

from qmx_ssb_test.bands import SweepPoint
from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.sa.none import NoneAnalyzer
from qmx_ssb_test.schema import DutIdentity, InstrumentInfo, PointStatus
from qmx_ssb_test.sweep import _run_one_point


class FakeRadio:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def select_band(self, band_m: int, frequency_hz: int) -> None:
        self.calls.append(f"select_band:{band_m}:{frequency_hz}")

    def set_sideband(self, sideband: str) -> None:
        self.calls.append(f"sideband:{sideband}")

    def set_combo(self, amp_pd: str, phase_pd: str, symmetric_phase: str) -> None:
        self.calls.append(f"combo:{amp_pd}:{phase_pd}:{symmetric_phase}")

    def two_tone(self) -> None:
        self.calls.append("two_tone")

    def rx(self) -> None:
        self.calls.append("rx")


class FakeAnalyzer:
    def identify(self) -> InstrumentInfo:
        return InstrumentInfo(backend="fsw", idn="fake", resource="x")

    def configure(self, center_hz: float, span_hz: float, rbw_hz: float, ref_level_dbm: float) -> None:
        return None

    def close(self) -> None:
        return None


def _point() -> SweepPoint:
    return SweepPoint(
        band_m=20,
        frequency_hz=14_200_000,
        sideband="USB",
        amp_pd="ON",
        phase_pd="OFF",
        symmetric_phase="NO",
    )


def test_no_tx_with_analyzer_is_ok_no_sa() -> None:
    radio = FakeRadio()
    record = _run_one_point(
        radio=radio,  # type: ignore[arg-type]
        analyzer=FakeAnalyzer(),  # type: ignore[arg-type]
        config=AppConfig(),
        point=_point(),
        run_dir=None,
        dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
        instrument=InstrumentInfo(backend="fsw"),
        thresholds=AppConfig().resolved_thresholds(),
        has_sa=True,
        no_tx=True,
    )
    assert record.status is PointStatus.ok_no_sa
    assert "no_tx" in record.flags
    assert radio.calls[:4] == ["select_band:20:14200000", "sideband:USB", "combo:ON:OFF:NO", "two_tone"]


def test_no_tx_without_analyzer_is_ok_no_sa() -> None:
    radio = FakeRadio()
    record = _run_one_point(
        radio=radio,  # type: ignore[arg-type]
        analyzer=NoneAnalyzer(),
        config=AppConfig(),
        point=_point(),
        run_dir=None,
        dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
        instrument=InstrumentInfo(backend="none"),
        thresholds=AppConfig().resolved_thresholds(),
        has_sa=False,
        no_tx=True,
    )
    assert record.status is PointStatus.ok_no_sa
    assert "no_tx" in record.flags
