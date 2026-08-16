"""Full-factorial two-tone sweep runner."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from qmx_ssb_test.bands import SweepPoint
from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.qualify import dut_referred, noise_from_wide_trace, qualify_trace, two_tone_center_hz
from qmx_ssb_test.qmx import ComboMismatch, QmxRadio
from qmx_ssb_test.sa.base import SpectrumAnalyzer
from qmx_ssb_test.sa.none import NoneAnalyzer
from qmx_ssb_test.safety import TxWatchdog
from qmx_ssb_test.schema import (
    DutIdentity,
    InstrumentInfo,
    Metrics,
    PointRecord,
    PointSettings,
    PointStatus,
    Telemetry,
    Thresholds,
    TraceFile,
)
from qmx_ssb_test.store import (
    append_point,
    bump_counts,
    completed_ok_ids,
    load_manifest,
    load_points,
    utc_now,
    write_manifest,
    write_noise_trace,
    write_trace,
)


@dataclass
class SweepHooks:
    on_point: Callable[[Path, PointRecord], None] | None = None
    echo: Callable[[str], None] | None = None


def run_sweep(
    *,
    radio: QmxRadio,
    analyzer: SpectrumAnalyzer,
    config: AppConfig,
    points: list[SweepPoint],
    run_dir,
    no_tx: bool = False,
    resume: bool = False,
    hooks: SweepHooks | None = None,
) -> None:
    hooks = hooks or SweepHooks()
    skip = completed_ok_ids(run_dir) if resume else set()
    dut = radio.identity or radio.identify()
    instrument = analyzer.identify()
    thresholds = config.resolved_thresholds()
    has_sa = not isinstance(analyzer, NoneAnalyzer)
    swr_aborts = 0
    total = len(points)

    for index, point in enumerate(points, start=1):
        if point.point_id in skip:
            _echo(hooks, f"[{index}/{total}] skip {point.point_id} (resume)")
            continue
        _echo(hooks, f"[{index}/{total}] {point.point_id}")
        record = _run_one_point(
            radio=radio,
            analyzer=analyzer,
            config=config,
            point=point,
            run_dir=run_dir,
            dut=dut,
            instrument=instrument,
            thresholds=thresholds,
            has_sa=has_sa,
            no_tx=no_tx,
        )
        append_point(run_dir, record)
        if hooks.on_point:
            hooks.on_point(run_dir, record)
        if record.status is PointStatus.aborted_swr:
            swr_aborts += 1
            limit = config.sweep.max_swr_aborts
            if limit is not None and swr_aborts >= limit:
                _echo(hooks, f"Stopping: {swr_aborts} SWR aborts (limit {limit})")
                break

    manifest = load_manifest(run_dir)
    manifest.dut = dut
    manifest.instrument = instrument
    manifest.ended_at = utc_now()
    bump_counts(manifest, load_points(run_dir))
    write_manifest(run_dir, manifest)


def _run_one_point(
    *,
    radio: QmxRadio,
    analyzer: SpectrumAnalyzer,
    config: AppConfig,
    point: SweepPoint,
    run_dir,
    dut: DutIdentity,
    instrument: InstrumentInfo,
    thresholds: Thresholds,
    has_sa: bool,
    no_tx: bool,
) -> PointRecord:
    settings = PointSettings(
        band_m=point.band_m,
        frequency_hz=point.frequency_hz,
        sideband=point.sideband,
        amp_pd=point.amp_pd,
        phase_pd=point.phase_pd,
        phase_pd_requested=point.phase_pd,
        symmetric_phase=point.symmetric_phase,
        ss=1,
    )
    telemetry = Telemetry()
    flags: list[str] = []
    error: str | None = None
    status = PointStatus.error
    metrics = Metrics()
    trace_rel: str | None = None
    noise_trace_rel: str | None = None
    watchdog: TxWatchdog | None = None

    try:
        radio.select_band(point.band_m, point.frequency_hz)
        radio.set_sideband(point.sideband)
        radio.set_combo(point.amp_pd, point.phase_pd, point.symmetric_phase)
        radio.two_tone()
        if has_sa:
            center_hz = two_tone_center_hz(
                float(point.frequency_hz),
                point.sideband,
                tone_lo_offset_hz=config.sweep.tone_lo_hz,
                tone_hi_offset_hz=config.sweep.tone_hi_hz,
            )
            analyzer.configure(
                center_hz=center_hz,
                span_hz=config.sa.span_hz,
                rbw_hz=config.sa.rbw_hz,
                ref_level_dbm=config.sa.ref_level_dbm,
            )
        if no_tx:
            # Never keyed, so no measurement exists regardless of SA presence.
            status = PointStatus.ok_no_sa
            flags.append("no_tx")
            return _point(
                point, dut, settings, telemetry, instrument, thresholds,
                metrics, flags, status, None, None, None, config,
            )

        watchdog_timeout = max(
            config.sweep.max_tx_s,
            config.sweep.settle_s + config.sa.capture_timeout_s + 5.0,
        )
        watchdog = TxWatchdog(radio.rx, watchdog_timeout)
        watchdog.start()
        radio.tx()
        time.sleep(config.sweep.settle_s)
        telemetry.pc_w = radio.power_w()
        telemetry.swr = radio.swr()
        telemetry.sr_locked = radio.sr_locked()
        if telemetry.swr is not None and telemetry.swr >= thresholds.swr:
            radio.rx()
            watchdog.cancel()
            return _point(
                point, dut, settings, telemetry, instrument, thresholds,
                Metrics(), ["aborted_swr"], PointStatus.aborted_swr, None, None, None, config,
            )
        if has_sa:
            cap = analyzer.capture()
            atten = config.rf.external_atten_db or 0.0
            coupler = config.rf.coupler_coupling_db or 0.0
            dut_pwr = dut_referred(cap.power_dbm_sa, atten, coupler)
            trace = TraceFile(
                point_id=point.point_id,
                frequency_hz=cap.frequency_hz,
                power_dbm_sa=cap.power_dbm_sa,
                power_dbm_dut=dut_pwr,
                center_hz=cap.center_hz,
                span_hz=cap.span_hz,
                rbw_hz=cap.rbw_hz,
                external_atten_db=atten,
                coupler_coupling_db=coupler,
            )
            trace_rel = write_trace(run_dir, trace)
            instrument = cap.instrument
            result = qualify_trace(
                cap.frequency_hz,
                dut_pwr,
                f0_hz=float(point.frequency_hz),
                sideband=point.sideband,
                rbw_hz=cap.rbw_hz,
                thresholds=thresholds,
                tone_lo_offset_hz=config.sweep.tone_lo_hz,
                tone_hi_offset_hz=config.sweep.tone_hi_hz,
                search_windows_rbw=config.sweep.search_windows_rbw,
            )
            metrics = result.metrics
            flags = result.flags
            status = result.status
            # --- wide-span noise capture ---
            if config.sa.noise_enabled:
                stronger_dbm = None
                if metrics.tone_lo_dbm is not None and metrics.tone_hi_dbm is not None:
                    stronger_dbm = max(metrics.tone_lo_dbm, metrics.tone_hi_dbm)
                elif metrics.tone_lo_dbm is not None:
                    stronger_dbm = metrics.tone_lo_dbm
                elif metrics.tone_hi_dbm is not None:
                    stronger_dbm = metrics.tone_hi_dbm
                if stronger_dbm is not None:
                    try:
                        analyzer.configure(
                            center_hz=float(point.frequency_hz),
                            span_hz=config.sa.noise_span_hz,
                            rbw_hz=config.sa.noise_rbw_hz,
                            ref_level_dbm=config.sa.ref_level_dbm,
                        )
                        noise_cap = analyzer.capture()
                        noise_dut = dut_referred(noise_cap.power_dbm_sa, atten, coupler)
                        noise_trace = TraceFile(
                            point_id=point.point_id,
                            frequency_hz=noise_cap.frequency_hz,
                            power_dbm_sa=noise_cap.power_dbm_sa,
                            power_dbm_dut=noise_dut,
                            center_hz=noise_cap.center_hz,
                            span_hz=noise_cap.span_hz,
                            rbw_hz=noise_cap.rbw_hz,
                            external_atten_db=atten,
                            coupler_coupling_db=coupler,
                        )
                        noise_trace_rel = write_noise_trace(run_dir, noise_trace)
                        nf_dbm, n_dbc = noise_from_wide_trace(
                            noise_cap.frequency_hz,
                            noise_dut,
                            float(point.frequency_hz),
                            stronger_dbm,
                        )
                        metrics.noise_floor_dbm = nf_dbm
                        metrics.noise_dbc = n_dbc
                    except Exception as exc:
                        flags.append(f"noise_capture_error:{type(exc).__name__}")
        else:
            status = PointStatus.ok_no_sa
            flags.append("measurement_null")
        radio.rx()
        if watchdog.fired:
            flags.append("tx_watchdog")
            if status not in (PointStatus.fail_spec, PointStatus.aborted_swr):
                status = PointStatus.error
                error = "TX watchdog keyed RX"
    except ComboMismatch as exc:
        error = str(exc)
        flags.append("combo_mismatch")
        status = PointStatus.error
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        status = PointStatus.error
    finally:
        if watchdog is not None:
            watchdog.cancel()
        try:
            radio.rx()
        except Exception:
            pass

    return _point(
        point, dut, settings, telemetry, instrument, thresholds,
        metrics, flags, status, trace_rel, error, noise_trace_rel, config,
    )


def _point(
    point: SweepPoint,
    dut: DutIdentity,
    settings: PointSettings,
    telemetry: Telemetry,
    instrument: InstrumentInfo,
    thresholds: Thresholds,
    metrics: Metrics,
    flags: list[str],
    status: PointStatus,
    trace_rel: str | None,
    error: str | None,
    noise_trace_rel: str | None,
    config: AppConfig,
) -> PointRecord:
    return PointRecord(
        point_id=point.point_id,
        timestamp=utc_now(),
        dut=dut,
        settings=settings,
        telemetry=telemetry,
        instrument=instrument,
        thresholds=thresholds,
        metrics=metrics,
        flags=flags,
        status=status,
        trace=trace_rel,
        noise_trace=noise_trace_rel,
        error=error,
        external_atten_db=config.rf.external_atten_db,
        coupler_coupling_db=config.rf.coupler_coupling_db,
    )


def _echo(hooks: SweepHooks, message: str) -> None:
    fn = hooks.echo
    if fn is None:
        print(message, file=sys.stderr)
        return
    fn(message)
