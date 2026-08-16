"""Synthetic two-tone traces with known IMD3 / carrier / opposite SB."""

from __future__ import annotations

import numpy as np

from qmx_ssb_test.qualify import (
    expected_tones,
    imd3_freqs,
    noise_from_wide_trace,
    opposite_tones,
    qualify_trace,
    two_tone_center_hz,
)
from qmx_ssb_test.schema import PointStatus, Thresholds

THRESHOLDS = Thresholds(
    imd3_dbc=-24.0,
    opposite_sb_dbc=-40.0,
    carrier_dbc=-40.0,
    tone_imbalance_db=1.5,
    swr=2.0,
)


def _trace(
    f0: float,
    sideband: str,
    *,
    tone_dbm: float = 30.0,
    imd3_dbc: float = -30.0,
    carrier_dbc: float = -50.0,
    opposite_dbc: float = -45.0,
    imbalance_db: float = 0.2,
    span_hz: float = 20_000,
    rbw_hz: float = 30.0,
    noise_dbm: float = -80.0,
) -> tuple[np.ndarray, np.ndarray]:
    n = int(span_hz / rbw_hz) + 1
    freq = np.linspace(f0 - span_hz / 2, f0 + span_hz / 2, n)
    power = np.full(n, noise_dbm)
    f_lo, f_hi = expected_tones(f0, sideband)
    imd3_lo, imd3_hi = imd3_freqs(f_lo, f_hi)
    opp_lo, opp_hi = opposite_tones(f0, f_lo, f_hi)

    def place(hz: float, dbm: float) -> None:
        idx = int(np.argmin(np.abs(freq - hz)))
        power[idx] = dbm

    place(f_lo, tone_dbm)
    place(f_hi, tone_dbm + imbalance_db)
    place(imd3_lo, tone_dbm + imd3_dbc)
    place(imd3_hi, tone_dbm + imd3_dbc)
    place(f0, tone_dbm + carrier_dbc)
    place(opp_lo, tone_dbm + opposite_dbc)
    place(opp_hi, tone_dbm + opposite_dbc)
    return freq, power


def test_usb_pass_metrics() -> None:
    f0 = 14_200_000
    freq, power = _trace(f0, "USB", imd3_dbc=-30, carrier_dbc=-50, opposite_dbc=-45)
    result = qualify_trace(freq, power, f0, "USB", rbw_hz=30, thresholds=THRESHOLDS)
    assert result.status is PointStatus.ok
    assert result.metrics.imd3_dbc is not None
    assert abs(result.metrics.imd3_dbc - (-30)) < 0.6
    assert result.metrics.carrier_dbc is not None
    assert abs(result.metrics.carrier_dbc - (-50)) < 0.6
    assert result.metrics.opposite_sb_dbc is not None
    assert abs(result.metrics.opposite_sb_dbc - (-45)) < 0.6
    assert result.metrics.tone_lo_hz is not None
    assert abs(result.metrics.tone_lo_hz - (f0 + 700)) < 40
    assert result.metrics.pep_dbm is not None
    assert abs(result.metrics.pep_dbm - (30.1 + 6)) < 0.5


def test_lsb_tone_locations() -> None:
    f0 = 7_150_000
    freq, power = _trace(f0, "LSB")
    result = qualify_trace(freq, power, f0, "LSB", rbw_hz=30, thresholds=THRESHOLDS)
    assert result.status is PointStatus.ok
    assert result.metrics.tone_lo_hz is not None
    assert abs(result.metrics.tone_lo_hz - (f0 - 1900)) < 40
    assert abs(result.metrics.tone_hi_hz - (f0 - 700)) < 40


def test_imd3_fail_spec() -> None:
    f0 = 14_200_000
    freq, power = _trace(f0, "USB", imd3_dbc=-18)
    result = qualify_trace(freq, power, f0, "USB", rbw_hz=30, thresholds=THRESHOLDS)
    assert result.status is PointStatus.fail_spec
    assert "fail_imd3" in result.flags


def test_missing_tones_fail() -> None:
    f0 = 14_200_000
    n = 667
    freq = np.linspace(f0 - 10_000, f0 + 10_000, n)
    power = np.full(n, -90.0)
    result = qualify_trace(freq, power, f0, "USB", rbw_hz=30, thresholds=THRESHOLDS)
    assert result.status is PointStatus.fail_spec
    assert "missing_tone_lo" in result.flags
    assert result.metrics.tone_lo_dbm is None


def test_two_tone_center_hz() -> None:
    f0 = 7_150_000
    # USB: 7150000 + (700 + 1900)/2 = 7151300
    assert two_tone_center_hz(f0, "USB", 700, 1900) == 7_151_300
    # LSB: 7150000 - (700 + 1900)/2 = 7148700
    assert two_tone_center_hz(f0, "LSB", 700, 1900) == 7_148_700


def test_centered_trace_qualification() -> None:
    f0 = 7_150_000
    center_usb = two_tone_center_hz(f0, "USB")
    span = 5_000
    n = 101
    freq = np.linspace(center_usb - span / 2, center_usb + span / 2, n)
    power = np.full(n, -80.0)
    # Tones at f0+700 (7150700) and f0+1900 (7151900)
    idx_lo = int(np.argmin(np.abs(freq - (f0 + 700))))
    idx_hi = int(np.argmin(np.abs(freq - (f0 + 1900))))
    power[idx_lo] = 20.0
    power[idx_hi] = 20.0
    result = qualify_trace(freq, power, f0, "USB", rbw_hz=50, thresholds=THRESHOLDS)
    assert result.status is PointStatus.ok
    assert result.metrics.tone_lo_dbm == 20.0
    assert result.metrics.tone_hi_dbm == 20.0


def test_noise_from_wide_trace_excludes_channel() -> None:
    """Bins inside ±6 kHz of f0 should be excluded from the noise estimate."""
    f0 = 14_200_000.0
    stronger_dbm = 30.0
    # 200 kHz span, 1 kHz RBW → ~201 bins
    span = 200_000.0
    rbw = 1_000.0
    n = int(span / rbw) + 1
    freq = np.linspace(f0 - span / 2, f0 + span / 2, n)
    power = np.full(n, -100.0)  # true noise floor
    # Contaminate in-channel bins with high power
    in_channel = np.abs(freq - f0) <= 6_000
    power[in_channel] = 0.0
    nf_dbm, n_dbc = noise_from_wide_trace(freq, power, f0, stronger_dbm)
    assert abs(nf_dbm - (-100.0)) < 1.0, f"noise floor {nf_dbm} != -100 dBm"
    assert abs(n_dbc - (-100.0 - stronger_dbm)) < 1.0


def test_noise_from_wide_trace_dbc_reference() -> None:
    f0 = 7_150_000.0
    stronger_dbm = 25.0
    freq = np.linspace(f0 - 100_000, f0 + 100_000, 201)
    power = np.full(201, -95.0)
    nf_dbm, n_dbc = noise_from_wide_trace(freq, power, f0, stronger_dbm)
    assert abs(n_dbc - (-95.0 - 25.0)) < 0.1


def test_noise_from_wide_trace_fallback_all_in_channel() -> None:
    """If all bins are inside the guard, fall back to full-span median."""
    f0 = 14_200_000.0
    freq = np.linspace(f0 - 3_000, f0 + 3_000, 7)
    power = np.full(7, -85.0)
    nf_dbm, n_dbc = noise_from_wide_trace(freq, power, f0, 20.0)
    assert abs(nf_dbm - (-85.0)) < 0.1
    assert abs(n_dbc - (-85.0 - 20.0)) < 0.1
