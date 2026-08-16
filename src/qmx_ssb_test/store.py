"""Append-only run archive: JSONL points, JSON traces, CSV, JSON Schema copies."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pydantic import ValidationError

from qmx_ssb_test import __version__
from qmx_ssb_test.schema import (
    SCHEMA_VERSION,
    PointRecord,
    RunManifest,
    TraceFile,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def git_describe(cwd: Path | None = None) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "describe", "--always", "--dirty"],
            capture_output=True,
            text=True,
            timeout=2,
            cwd=cwd,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    text = proc.stdout.strip()
    return text or None


def new_run_dir(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    name = f"{utc_stamp()}-{uuid.uuid4().hex[:8]}"
    path = out / name
    path.mkdir(parents=False, exist_ok=False)
    (path / "traces").mkdir()
    (path / "figures").mkdir()
    (path / "schema").mkdir()
    return path


def _repo_file(*parts: str) -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2].joinpath(*parts),
        here.parent / "data" / parts[-1],
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def copy_contract_docs(run_dir: Path) -> None:
    schema_md = _repo_file("SCHEMA.md")
    if schema_md:
        shutil.copy2(schema_md, run_dir / "SCHEMA.md")
    for name in ("run.schema.json", "point.schema.json"):
        src = _repo_file("schema", name)
        if src:
            shutil.copy2(src, run_dir / "schema" / name)
        else:
            from qmx_ssb_test.schema import PointRecord as PR
            from qmx_ssb_test.schema import RunManifest as RM

            payload = RM.model_json_schema() if name.startswith("run") else PR.model_json_schema()
            (run_dir / "schema" / name).write_text(
                json.dumps(payload, indent=2) + "\n", encoding="utf-8"
            )


def write_manifest(run_dir: Path, manifest: RunManifest) -> None:
    path = run_dir / "run.json"
    path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")


def load_manifest(run_dir: Path) -> RunManifest:
    return RunManifest.model_validate_json((run_dir / "run.json").read_text(encoding="utf-8"))


def append_point(run_dir: Path, point: PointRecord) -> None:
    with (run_dir / "points.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(point.model_dump_json() + "\n")
        fh.flush()
    rewrite_metrics_csv(run_dir)


def load_points(run_dir: Path) -> list[PointRecord]:
    path = run_dir / "points.jsonl"
    if not path.is_file():
        return []
    points: list[PointRecord] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(lines):
        line = line.strip()
        if not line:
            continue
        try:
            points.append(PointRecord.model_validate_json(line))
        except ValidationError:
            if idx == len(lines) - 1:
                # A killed run can leave a truncated trailing line; skip it.
                continue
            raise
    return points


def completed_ok_ids(run_dir: Path) -> set[str]:
    done: set[str] = set()
    for point in load_points(run_dir):
        if point.status.value in ("ok", "ok_no_sa"):
            done.add(point.point_id)
    return done


def write_trace(run_dir: Path, trace: TraceFile) -> str:
    rel = f"traces/{trace.point_id}.json"
    path = run_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(trace.model_dump_json() + "\n", encoding="utf-8")
    return rel


def write_noise_trace(run_dir: Path, trace: TraceFile) -> str:
    """Write the wide-span noise capture as traces/<point_id>_noise.json."""
    rel = f"traces/{trace.point_id}_noise.json"
    path = run_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(trace.model_dump_json() + "\n", encoding="utf-8")
    return rel


def load_trace(run_dir: Path, rel: str) -> TraceFile:
    return TraceFile.model_validate_json((run_dir / rel).read_text(encoding="utf-8"))


def rewrite_metrics_csv(run_dir: Path) -> None:
    points = load_points(run_dir)
    rows: list[dict] = []
    for p in points:
        row: dict = {
            "schema_version": p.schema_version,
            "point_id": p.point_id,
            "timestamp": p.timestamp,
            "status": p.status.value,
            "band_m": p.settings.band_m,
            "frequency_hz": p.settings.frequency_hz,
            "sideband": p.settings.sideband,
            "amp_pd": p.settings.amp_pd,
            "phase_pd": p.settings.phase_pd,
            "symmetric_phase": p.settings.symmetric_phase,
            "pc_w": p.telemetry.pc_w,
            "swr": p.telemetry.swr,
            "sr_locked": p.telemetry.sr_locked,
            "flags": "|".join(p.flags),
            "trace": p.trace,
            "error": p.error,
            "om": p.dut.om,
            "vn": p.dut.vn,
            "ui": p.dut.ui,
            "sa_backend": p.instrument.backend,
        }
        row.update(p.metrics.model_dump())
        rows.append(row)
    csv_path = run_dir / "metrics.csv"
    if not rows:
        csv_path.write_text("", encoding="utf-8")
        return
    pd.DataFrame(rows).to_csv(csv_path, index=False)


def bump_counts(manifest: RunManifest, points: list[PointRecord]) -> None:
    counts: dict[str, int] = {}
    for p in points:
        key = p.status.value
        counts[key] = counts.get(key, 0) + 1
    manifest.status_counts = counts


def host_name() -> str:
    return socket.gethostname()


def new_manifest(
    *,
    argv: list[str],
    config: dict,
    axes,
    forced: dict[str, str],
    band_preset: str | None,
    external_atten_db: float | None,
    coupler_coupling_db: float | None,
) -> RunManifest:
    return RunManifest(
        schema_version=SCHEMA_VERSION,
        tool_version=__version__,
        git_describe=git_describe(),
        hostname=host_name(),
        argv=argv,
        config=config,
        band_preset=band_preset,
        sweep_axes=axes,
        forced_menu_constants=forced,
        started_at=utc_now(),
        external_atten_db=external_atten_db,
        coupler_coupling_db=coupler_coupling_db,
    )
