from __future__ import annotations

from pathlib import Path

from qmx_ssb_test.plot import plot_run
from qmx_ssb_test.qualify import expected_tones
from qmx_ssb_test.schema import (
    DutIdentity,
    InstrumentInfo,
    Metrics,
    PointRecord,
    PointSettings,
    PointStatus,
    RunManifest,
    SweepAxes,
    Telemetry,
    Thresholds,
    TraceFile,
)
from qmx_ssb_test.store import append_point, new_run_dir, utc_now, write_manifest, write_trace


def test_plot_none_backend_writes_coverage(tmp_path: Path) -> None:
    run_dir = new_run_dir(tmp_path)
    write_manifest(
        run_dir,
        RunManifest(
            tool_version="1.0.0",
            hostname="test",
            argv=["qmx-ssb-test"],
            config={},
            dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
            instrument=InstrumentInfo(backend="none"),
            sweep_axes=SweepAxes(
                bands_m=[20, 40],
                sidebands=["USB", "LSB"],
                amp_pd=["ON", "OFF"],
                phase_pd=["ON", "OFF"],
                symmetric_phase=["YES", "NO"],
            ),
            forced_menu_constants={},
            started_at=utc_now(),
        ),
    )
    for band, sb, amp, ph, sym in (
        (20, "USB", "ON", "ON", "NO"),
        (20, "USB", "OFF", "OFF", "NO"),
        (40, "LSB", "ON", "OFF", "YES"),
    ):
        append_point(
            run_dir,
            PointRecord(
                point_id=f"{band}m_{sb}_amp{amp}_ph{ph}_sym{sym}",
                timestamp=utc_now(),
                dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
                settings=PointSettings(
                    band_m=band,
                    frequency_hz=14_200_000 if band == 20 else 7_150_000,
                    sideband=sb,
                    amp_pd=amp,
                    phase_pd=ph,
                    phase_pd_requested=ph,
                    symmetric_phase=sym,
                ),
                telemetry=Telemetry(),
                instrument=InstrumentInfo(backend="none"),
                thresholds=Thresholds(
                    imd3_dbc=-24,
                    opposite_sb_dbc=-40,
                    carrier_dbc=-40,
                    tone_imbalance_db=1.5,
                    swr=2.0,
                ),
                metrics=Metrics(),
                flags=["measurement_null"],
                status=PointStatus.ok_no_sa,
                trace=None,
            ),
        )
    written = plot_run(run_dir)
    assert any(p.name == "coverage.png" for p in written)
    assert (run_dir / "figures" / "coverage.png").is_file()
    assert (run_dir / "figures" / "coverage.svg").is_file()
    # No traces → no per-point spectra, and no crash.
    assert not any(p.stem.startswith("20m_") for p in written)


def test_plot_with_synthetic_trace(tmp_path: Path) -> None:
    import numpy as np

    run_dir = new_run_dir(tmp_path)
    f0 = 14_200_000.0
    freq = np.linspace(f0 - 10_000, f0 + 10_000, 401)
    power = np.full(401, -80.0)
    f_lo, f_hi = expected_tones(f0, "USB")
    for hz, dbm in ((f_lo, 30.0), (f_hi, 30.0)):
        power[int(np.argmin(np.abs(freq - hz)))] = dbm
    point_id = "20m_USB_ampON_phON_symNO"
    rel = write_trace(
        run_dir,
        TraceFile(
            point_id=point_id,
            frequency_hz=freq.tolist(),
            power_dbm_sa=(power - 40).tolist(),
            power_dbm_dut=power.tolist(),
            center_hz=f0,
            span_hz=20_000,
            rbw_hz=50,
            external_atten_db=40,
        ),
    )
    write_manifest(
        run_dir,
        RunManifest(
            tool_version="1.0.0",
            hostname="test",
            argv=[],
            config={},
            sweep_axes=SweepAxes(
                bands_m=[20],
                sidebands=["USB"],
                amp_pd=["ON"],
                phase_pd=["ON"],
                symmetric_phase=["NO"],
            ),
            forced_menu_constants={},
            started_at=utc_now(),
        ),
    )
    append_point(
        run_dir,
        PointRecord(
            point_id=point_id,
            timestamp=utc_now(),
            dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
            settings=PointSettings(
                band_m=20,
                frequency_hz=int(f0),
                sideband="USB",
                amp_pd="ON",
                phase_pd="ON",
                phase_pd_requested="ON",
                symmetric_phase="NO",
            ),
            telemetry=Telemetry(),
            instrument=InstrumentInfo(backend="none"),
            thresholds=Thresholds(
                imd3_dbc=-24,
                opposite_sb_dbc=-40,
                carrier_dbc=-40,
                tone_imbalance_db=1.5,
                swr=2.0,
            ),
            metrics=Metrics(imd3_dbc=-30.0),
            flags=[],
            status=PointStatus.ok,
            trace=rel,
        ),
    )
    written = plot_run(run_dir)
    assert (run_dir / "figures" / f"{point_id}.png").is_file()
    assert any(p.name == "coverage.png" for p in written)
    assert (run_dir / "figures" / "summary_imd3_USB_ranked.png").is_file()


def test_summary_ranked_orders_by_quality(tmp_path: Path) -> None:
    run_dir = new_run_dir(tmp_path)
    write_manifest(
        run_dir,
        RunManifest(
            tool_version="1.0.0",
            hostname="test",
            argv=[],
            config={},
            sweep_axes=SweepAxes(
                bands_m=[40],
                sidebands=["USB", "LSB"],
                amp_pd=["ON", "OFF"],
                phase_pd=["OFF"],
                symmetric_phase=["NO"],
            ),
            forced_menu_constants={},
            started_at=utc_now(),
        ),
    )
    imd3_by_id = {
        "40m_USB_ampON_phOFF_symNO": -35.0,
        "40m_USB_ampOFF_phOFF_symNO": -22.0,
        "40m_LSB_ampON_phOFF_symNO": -30.0,
        "40m_LSB_ampOFF_phOFF_symNO": -28.0,
    }
    for point_id, imd3 in imd3_by_id.items():
        parts = point_id.split("_")
        append_point(
            run_dir,
            PointRecord(
                point_id=point_id,
                timestamp=utc_now(),
                dut=DutIdentity(om="QC", vn="VN1_04_004QMX", ui="x"),
                settings=PointSettings(
                    band_m=40,
                    frequency_hz=7_150_000,
                    sideband=parts[1],
                    amp_pd=parts[2].replace("amp", ""),
                    phase_pd=parts[3].replace("ph", ""),
                    phase_pd_requested=parts[3].replace("ph", ""),
                    symmetric_phase=parts[4].replace("sym", ""),
                ),
                telemetry=Telemetry(),
                instrument=InstrumentInfo(backend="none"),
                thresholds=Thresholds(
                    imd3_dbc=-24,
                    opposite_sb_dbc=-40,
                    carrier_dbc=-40,
                    tone_imbalance_db=1.5,
                    swr=2.0,
                ),
                metrics=Metrics(imd3_dbc=imd3),
                flags=[],
                status=PointStatus.ok,
                trace=None,
            ),
        )
    written = plot_run(run_dir)
    assert (run_dir / "figures" / "summary_imd3_USB_ranked.png").is_file()
    assert (run_dir / "figures" / "summary_imd3_LSB_ranked.png").is_file()
    assert any(p.name == "summary_imd3_USB_ranked.svg" for p in written)
