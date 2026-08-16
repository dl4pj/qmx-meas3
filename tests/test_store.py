from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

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
    export_json_schemas,
)
from qmx_ssb_test.store import (
    append_point,
    load_points,
    new_run_dir,
    utc_now,
    write_manifest,
    write_trace,
)


def _dut() -> DutIdentity:
    return DutIdentity(om="QC", vn="VN1_04_004QMX", ui="UI00", firmware_triple="1_04_004")


def test_store_round_trip_against_json_schema(tmp_path: Path) -> None:
    schema_dir = tmp_path / "schema"
    export_json_schemas(schema_dir)
    run_schema = json.loads((schema_dir / "run.schema.json").read_text(encoding="utf-8"))
    point_schema = json.loads((schema_dir / "point.schema.json").read_text(encoding="utf-8"))

    run_dir = new_run_dir(tmp_path / "runs")
    axes = SweepAxes(
        bands_m=[20],
        sidebands=["USB"],
        amp_pd=["ON"],
        phase_pd=["OFF"],
        symmetric_phase=["NO"],
    )
    manifest = RunManifest(
        tool_version="1.0.0",
        hostname="test",
        argv=["qmx-ssb-test", "run"],
        config={"sa": {"backend": "none"}},
        dut=_dut(),
        instrument=InstrumentInfo(backend="none"),
        sweep_axes=axes,
        forced_menu_constants={"CESSB": "OFF"},
        started_at=utc_now(),
        band_preset="qmx_high",
    )
    write_manifest(run_dir, manifest)
    jsonschema.validate(json.loads((run_dir / "run.json").read_text(encoding="utf-8")), run_schema)

    point = PointRecord(
        point_id="20m_USB_ampON_phOFF_symNO",
        timestamp=utc_now(),
        dut=_dut(),
        settings=PointSettings(
            band_m=20,
            frequency_hz=14_200_000,
            sideband="USB",
            amp_pd="ON",
            phase_pd="OFF",
            phase_pd_requested="OFF",
            symmetric_phase="NO",
        ),
        telemetry=Telemetry(pc_w=4.5, swr=1.21, sr_locked=False),
        instrument=InstrumentInfo(backend="none"),
        thresholds=Thresholds(
            imd3_dbc=-24,
            opposite_sb_dbc=-40,
            carrier_dbc=-40,
            tone_imbalance_db=1.5,
            swr=2.0,
        ),
        metrics=Metrics(noise_floor_dbm=None),
        flags=["measurement_null"],
        status=PointStatus.ok_no_sa,
        trace=None,
    )
    append_point(run_dir, point)
    loaded = load_points(run_dir)
    assert len(loaded) == 1
    assert loaded[0].point_id == point.point_id
    jsonschema.validate(json.loads(loaded[0].model_dump_json()), point_schema)
    assert (run_dir / "metrics.csv").is_file()

    trace = TraceFile(
        point_id=point.point_id,
        frequency_hz=[14.19e6, 14.20e6, 14.21e6],
        power_dbm_sa=[-40.0, -10.0, -40.0],
        power_dbm_dut=[0.0, 30.0, 0.0],
        center_hz=14.2e6,
        span_hz=20_000,
        rbw_hz=30,
        external_atten_db=40,
    )
    rel = write_trace(run_dir, trace)
    assert (run_dir / rel).is_file()


def _point(pid: str = "20m_USB_ampON_phOFF_symNO") -> PointRecord:
    return PointRecord(
        point_id=pid,
        timestamp=utc_now(),
        dut=_dut(),
        settings=PointSettings(
            band_m=20,
            frequency_hz=14_200_000,
            sideband="USB",
            amp_pd="ON",
            phase_pd="OFF",
            phase_pd_requested="OFF",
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
        metrics=Metrics(),
        flags=["measurement_null"],
        status=PointStatus.ok_no_sa,
        trace=None,
    )


def test_load_points_skips_truncated_trailing_line(tmp_path: Path) -> None:
    run_dir = new_run_dir(tmp_path)
    append_point(run_dir, _point())
    with (run_dir / "points.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"point_id": "20m_USB_ampON_phOFF_symNO", "truncat')
        fh.flush()
    loaded = load_points(run_dir)
    assert len(loaded) == 1
    assert loaded[0].point_id == "20m_USB_ampON_phOFF_symNO"


def test_load_points_raises_on_mid_file_corruption(tmp_path: Path) -> None:
    run_dir = new_run_dir(tmp_path)
    append_point(run_dir, _point("a"))
    with (run_dir / "points.jsonl").open("a", encoding="utf-8") as fh:
        fh.write("not-json\n")
        fh.write(_point("b").model_dump_json() + "\n")
        fh.flush()
    with pytest.raises(ValueError):
        load_points(run_dir)
