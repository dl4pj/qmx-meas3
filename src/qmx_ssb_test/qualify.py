"""Two-tone qualification on a raw DUT-referred spectrum trace."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from qmx_ssb_test.schema import Metrics, PointStatus, Thresholds


@dataclass
class QualifyResult:
    metrics: Metrics
    flags: list[str]
    status: PointStatus


def expected_tones(
    f0_hz: float,
    sideband: str,
    tone_lo_offset_hz: float = 700.0,
    tone_hi_offset_hz: float = 1900.0,
) -> tuple[float, float]:
    if sideband.upper() == "USB":
        return f0_hz + tone_lo_offset_hz, f0_hz + tone_hi_offset_hz
    return f0_hz - tone_hi_offset_hz, f0_hz - tone_lo_offset_hz


def two_tone_center_hz(
    f0_hz: float,
    sideband: str,
    tone_lo_offset_hz: float = 700.0,
    tone_hi_offset_hz: float = 1900.0,
) -> float:
    """Return the RF center frequency midway between the two transmitted audio tones."""
    f_lo, f_hi = expected_tones(f0_hz, sideband, tone_lo_offset_hz, tone_hi_offset_hz)
    return (f_lo + f_hi) / 2.0


def opposite_tones(f0_hz: float, f_lo: float, f_hi: float) -> tuple[float, float]:
    return 2 * f0_hz - f_hi, 2 * f0_hz - f_lo


def imd3_freqs(f_lo: float, f_hi: float) -> tuple[float, float]:
    return 2 * f_lo - f_hi, 2 * f_hi - f_lo


def imd5_freqs(f_lo: float, f_hi: float) -> tuple[float, float]:
    return 3 * f_lo - 2 * f_hi, 3 * f_hi - 2 * f_lo


def peak_in_window(
    freq: np.ndarray,
    power: np.ndarray,
    target_hz: float,
    window_hz: float,
) -> tuple[float, float] | None:
    if freq.size == 0:
        return None
    mask = np.abs(freq - target_hz) <= window_hz
    if not np.any(mask):
        return None
    idx_local = int(np.argmax(power[mask]))
    idx = np.flatnonzero(mask)[idx_local]
    return float(freq[idx]), float(power[idx])


def _dbc(product_dbm: float, reference_dbm: float) -> float:
    return product_dbm - reference_dbm


def qualify_trace(
    frequency_hz: list[float] | np.ndarray,
    power_dbm_dut: list[float] | np.ndarray,
    f0_hz: float,
    sideband: str,
    rbw_hz: float,
    thresholds: Thresholds,
    *,
    tone_lo_offset_hz: float = 700.0,
    tone_hi_offset_hz: float = 1900.0,
    search_windows_rbw: float = 5.0,
) -> QualifyResult:
    freq = np.asarray(frequency_hz, dtype=float)
    power = np.asarray(power_dbm_dut, dtype=float)
    flags: list[str] = []
    window = max(float(rbw_hz) * search_windows_rbw, 50.0)
    noise_est = float(np.median(power)) if power.size else -200.0
    prominence_db = 6.0

    def real_peak(target_hz: float) -> tuple[float, float] | None:
        peak = peak_in_window(freq, power, target_hz, window)
        if peak is None:
            return None
        if peak[1] < noise_est + prominence_db:
            return None
        return peak

    f_lo, f_hi = expected_tones(f0_hz, sideband, tone_lo_offset_hz, tone_hi_offset_hz)
    peak_lo = real_peak(f_lo)
    peak_hi = real_peak(f_hi)

    metrics = Metrics()
    if peak_lo is None:
        flags.append("missing_tone_lo")
    else:
        metrics.tone_lo_hz, metrics.tone_lo_dbm = peak_lo
    if peak_hi is None:
        flags.append("missing_tone_hi")
    else:
        metrics.tone_hi_hz, metrics.tone_hi_dbm = peak_hi

    if metrics.tone_lo_dbm is not None and metrics.tone_hi_dbm is not None:
        metrics.tone_imbalance_db = metrics.tone_hi_dbm - metrics.tone_lo_dbm
        metrics.pep_dbm = (metrics.tone_lo_dbm + metrics.tone_hi_dbm) / 2.0 + 6.0

    stronger = None
    if metrics.tone_lo_dbm is not None and metrics.tone_hi_dbm is not None:
        stronger = max(metrics.tone_lo_dbm, metrics.tone_hi_dbm)
    elif metrics.tone_lo_dbm is not None:
        stronger = metrics.tone_lo_dbm
    elif metrics.tone_hi_dbm is not None:
        stronger = metrics.tone_hi_dbm

    def nearer_tone(product_hz: float) -> float | None:
        candidates: list[float] = []
        if metrics.tone_lo_dbm is not None:
            candidates.append(metrics.tone_lo_dbm)
        if metrics.tone_hi_dbm is not None:
            candidates.append(metrics.tone_hi_dbm)
        if not candidates:
            return None
        if metrics.tone_lo_hz is not None and metrics.tone_hi_hz is not None:
            if abs(product_hz - metrics.tone_lo_hz) <= abs(product_hz - metrics.tone_hi_hz):
                return metrics.tone_lo_dbm
            return metrics.tone_hi_dbm
        return max(candidates)

    imd3_lo_hz, imd3_hi_hz = imd3_freqs(f_lo, f_hi)
    span_lo = float(freq.min()) if freq.size else f0_hz
    span_hi = float(freq.max()) if freq.size else f0_hz

    def product_dbc(target_hz: float, flag: str) -> float | None:
        if target_hz < span_lo or target_hz > span_hi:
            flags.append(f"{flag}_outside_span")
            return None
        peak = real_peak(target_hz)
        if peak is None:
            flags.append(flag)
            return None
        ref = nearer_tone(target_hz)
        if ref is None:
            flags.append(flag)
            return None
        return _dbc(peak[1], ref)

    metrics.imd3_low_dbc = product_dbc(imd3_lo_hz, "missing_imd3_low")
    metrics.imd3_high_dbc = product_dbc(imd3_hi_hz, "missing_imd3_high")
    present_imd3 = [v for v in (metrics.imd3_low_dbc, metrics.imd3_high_dbc) if v is not None]
    if present_imd3:
        metrics.imd3_dbc = max(present_imd3)

    imd5_lo_hz, imd5_hi_hz = imd5_freqs(f_lo, f_hi)
    imd5_vals: list[float] = []
    for hz, flag in ((imd5_lo_hz, "missing_imd5_low"), (imd5_hi_hz, "missing_imd5_high")):
        if hz < span_lo or hz > span_hi:
            continue
        val = product_dbc(hz, flag)
        if val is not None:
            imd5_vals.append(val)
    if imd5_vals:
        metrics.imd5_dbc = max(imd5_vals)

    if stronger is not None:
        carrier = real_peak(f0_hz)
        if carrier is None:
            flags.append("missing_carrier")
        else:
            metrics.carrier_dbc = _dbc(carrier[1], stronger)
        opp_lo, opp_hi = opposite_tones(f0_hz, f_lo, f_hi)
        opp_peaks: list[float] = []
        for hz, flag in ((opp_lo, "missing_opposite_lo"), (opp_hi, "missing_opposite_hi")):
            peak = real_peak(hz)
            if peak is None:
                flags.append(flag)
            else:
                opp_peaks.append(peak[1])
        if opp_peaks:
            metrics.opposite_sb_dbc = _dbc(max(opp_peaks), stronger)

    occupied = [f_lo, f_hi, imd3_lo_hz, imd3_hi_hz, f0_hz]
    occupied.extend(opposite_tones(f0_hz, f_lo, f_hi))
    guard = max(window * 2.0, 1500.0)
    outside = np.ones(freq.shape, dtype=bool)
    for hz in occupied:
        outside &= np.abs(freq - hz) > guard
    if np.any(outside):
        metrics.noise_floor_dbm = float(np.median(power[outside]))
    elif power.size:
        metrics.noise_floor_dbm = float(np.median(power))
    if metrics.noise_floor_dbm is not None and stronger is not None:
        metrics.noise_dbc = _dbc(metrics.noise_floor_dbm, stronger)

    status = _apply_thresholds(metrics, flags, thresholds)
    return QualifyResult(metrics=metrics, flags=flags, status=status)


def _apply_thresholds(metrics: Metrics, flags: list[str], thresholds: Thresholds) -> PointStatus:
    if "missing_tone_lo" in flags or "missing_tone_hi" in flags:
        return PointStatus.fail_spec
    failures: list[str] = []
    if metrics.imd3_dbc is not None and metrics.imd3_dbc > thresholds.imd3_dbc:
        failures.append("fail_imd3")
    if metrics.opposite_sb_dbc is not None and metrics.opposite_sb_dbc > thresholds.opposite_sb_dbc:
        failures.append("fail_opposite_sb")
    if metrics.carrier_dbc is not None and metrics.carrier_dbc > thresholds.carrier_dbc:
        failures.append("fail_carrier")
    if (
        metrics.tone_imbalance_db is not None
        and abs(metrics.tone_imbalance_db) > thresholds.tone_imbalance_db
    ):
        failures.append("fail_imbalance")
    flags.extend(failures)
    if failures:
        return PointStatus.fail_spec
    return PointStatus.ok


def dut_referred(
    power_dbm_sa: list[float],
    external_atten_db: float,
    coupler_coupling_db: float = 0.0,
) -> list[float]:
    offset = external_atten_db + coupler_coupling_db
    return [p + offset for p in power_dbm_sa]


def noise_from_wide_trace(
    frequency_hz: list[float] | np.ndarray,
    power_dbm_dut: list[float] | np.ndarray,
    f0_hz: float,
    stronger_tone_dbm: float,
    *,
    channel_guard_hz: float = 6_000.0,
) -> tuple[float, float]:
    """Extract out-of-channel noise from a wide-span trace.

    Averages (median) all bins that are more than *channel_guard_hz* away from
    the carrier f0_hz, then returns *(noise_floor_dbm, noise_dbc)*.

    Parameters
    ----------
    frequency_hz:
        Frequency axis of the wide-span capture (Hz).
    power_dbm_dut:
        DUT-referred power in each bin (dBm).
    f0_hz:
        Carrier (suppressed carrier) frequency in Hz.
    stronger_tone_dbm:
        Power of the stronger of the two tones (dBm), used as the dBc reference.
    channel_guard_hz:
        Half-width of the exclusion zone around f0_hz.  Bins within this guard
        are treated as in-channel and excluded from the noise estimate.
        Default 6 kHz (comfortably outside a 3 kHz SSB channel).
    """
    freq = np.asarray(frequency_hz, dtype=float)
    power = np.asarray(power_dbm_dut, dtype=float)
    outside = np.abs(freq - f0_hz) > channel_guard_hz
    if np.any(outside):
        noise_floor_dbm = float(np.median(power[outside]))
    elif power.size:
        noise_floor_dbm = float(np.median(power))
    else:
        noise_floor_dbm = float("nan")
    noise_dbc = noise_floor_dbm - stronger_tone_dbm
    return noise_floor_dbm, noise_dbc


def expected_markers(
    f0_hz: float,
    sideband: str,
    tone_lo_offset_hz: float = 700.0,
    tone_hi_offset_hz: float = 1900.0,
) -> dict[str, float]:
    f_lo, f_hi = expected_tones(f0_hz, sideband, tone_lo_offset_hz, tone_hi_offset_hz)
    imd3_lo, imd3_hi = imd3_freqs(f_lo, f_hi)
    imd5_lo, imd5_hi = imd5_freqs(f_lo, f_hi)
    opp_lo, opp_hi = opposite_tones(f0_hz, f_lo, f_hi)
    return {
        "tone_lo": f_lo,
        "tone_hi": f_hi,
        "imd3_low": imd3_lo,
        "imd3_high": imd3_hi,
        "imd5_low": imd5_lo,
        "imd5_high": imd5_hi,
        "carrier": f0_hz,
        "opposite_lo": opp_lo,
        "opposite_hi": opp_hi,
    }
