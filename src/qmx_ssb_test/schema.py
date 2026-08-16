"""Archive contract: pydantic models shared with JSON Schema export.

SI units only: Hz, dBm, seconds, dimensionless SWR. Never mix dBc into a dBm column.
UTC timestamps use a trailing Z.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0.0"


class PointStatus(str, Enum):
    ok = "ok"
    ok_no_sa = "ok_no_sa"
    fail_spec = "fail_spec"
    aborted_swr = "aborted_swr"
    error = "error"


class DutIdentity(BaseModel):
    om: str = Field(description="Radio model from OM; e.g. QC")
    vn: str = Field(description="Raw firmware string from VN;")
    ui: str = Field(description="96-bit unique ID from UI;")
    firmware_triple: str | None = Field(
        default=None,
        description="Parsed firmware triple such as 1_04_004",
    )


class InstrumentInfo(BaseModel):
    backend: str = Field(description="tinysa, fsw, or none")
    idn: str | None = Field(default=None, description="IDN or tinySA info string")
    resource: str | None = Field(
        default=None,
        description="Serial port or VISA resource used",
    )


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    imd3_dbc: float = Field(description="Fail if IMD3 dBc is greater (worse) than this")
    opposite_sb_dbc: float = Field(
        description="Fail if opposite-sideband dBc is greater (worse) than this"
    )
    carrier_dbc: float = Field(description="Fail if residual carrier dBc is greater (worse) than this")
    tone_imbalance_db: float = Field(
        description="Fail if abs(tone_imbalance_db) exceeds this"
    )
    swr: float = Field(description="Abort the point if SWR is >= this")


class Metrics(BaseModel):
    """Two-tone qualification. Null when a peak is missing; see flags."""

    tone_lo_hz: float | None = None
    tone_hi_hz: float | None = None
    tone_lo_dbm: float | None = Field(default=None, description="DUT-referred dBm")
    tone_hi_dbm: float | None = Field(default=None, description="DUT-referred dBm")
    tone_imbalance_db: float | None = Field(
        default=None, description="P_hi − P_lo in dB (dimensionless dB, not dBm)"
    )
    imd3_low_dbc: float | None = None
    imd3_high_dbc: float | None = None
    imd3_dbc: float | None = Field(
        default=None, description="Worse of the two 3rd-order products"
    )
    imd5_dbc: float | None = Field(
        default=None, description="Worse 5th-order product if inside the span"
    )
    carrier_dbc: float | None = None
    opposite_sb_dbc: float | None = None
    noise_floor_dbm: float | None = Field(default=None, description="DUT-referred dBm")
    noise_dbc: float | None = Field(
        default=None,
        description="Out-of-channel noise floor relative to the stronger tone (dBc)",
    )
    pep_dbm: float | None = Field(
        default=None,
        description="Two-tone PEP approximation: mean(tone dBm) + 6 dB",
    )


class Telemetry(BaseModel):
    pc_w: float | None = Field(default=None, description="Forward power in watts from PC;")
    swr: float | None = Field(default=None, description="SWR from SW; (dimensionless)")
    sr_locked: bool | None = Field(default=None, description="SWR protection lock from SR;")


class PointSettings(BaseModel):
    band_m: int
    frequency_hz: int
    sideband: str
    amp_pd: str
    phase_pd: str
    phase_pd_requested: str = Field(
        description="Requested phase-predistort flag; v1 does not detect all-zero curves"
    )
    symmetric_phase: str
    ss: int = Field(default=1, description="SSB source: 1 = internal two-tone")


class PointRecord(BaseModel):
    schema_version: str = SCHEMA_VERSION
    point_id: str
    timestamp: str = Field(description="UTC instant ending in Z")
    dut: DutIdentity
    settings: PointSettings
    telemetry: Telemetry
    instrument: InstrumentInfo
    thresholds: Thresholds
    metrics: Metrics
    flags: list[str] = Field(default_factory=list)
    status: PointStatus
    trace: str | None = Field(
        default=None,
        description="Relative path to traces/<point_id>.json, or null",
    )
    noise_trace: str | None = Field(
        default=None,
        description="Relative path to traces/<point_id>_noise.json (wide-span noise sweep), or null",
    )
    error: str | None = None
    external_atten_db: float | None = None
    coupler_coupling_db: float | None = None


class TraceFile(BaseModel):
    schema_version: str = SCHEMA_VERSION
    point_id: str
    frequency_hz: list[float]
    power_dbm_sa: list[float] = Field(description="Power at the SA input, dBm")
    power_dbm_dut: list[float] = Field(description="SA reading plus external attenuator/coupler, dBm")
    center_hz: float
    span_hz: float
    rbw_hz: float
    external_atten_db: float = 0.0
    coupler_coupling_db: float = 0.0


class SweepAxes(BaseModel):
    bands_m: list[int]
    sidebands: list[str]
    amp_pd: list[str]
    phase_pd: list[str]
    symmetric_phase: list[str]


class RunManifest(BaseModel):
    schema_version: str = SCHEMA_VERSION
    tool_version: str
    git_describe: str | None = None
    hostname: str
    argv: list[str]
    config: dict[str, Any]
    dut: DutIdentity | None = None
    instrument: InstrumentInfo | None = None
    external_atten_db: float | None = None
    coupler_coupling_db: float | None = None
    band_preset: str | None = None
    sweep_axes: SweepAxes
    forced_menu_constants: dict[str, str]
    started_at: str
    ended_at: str | None = None
    status_counts: dict[str, int] = Field(default_factory=dict)


def export_json_schemas(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "run.schema.json").write_text(
        json.dumps(RunManifest.model_json_schema(), indent=2) + "\n",
        encoding="utf-8",
    )
    (directory / "point.schema.json").write_text(
        json.dumps(PointRecord.model_json_schema(), indent=2) + "\n",
        encoding="utf-8",
    )


def make_point_id(
    band_m: int,
    sideband: str,
    amp_pd: str,
    phase_pd: str,
    symmetric_phase: str,
) -> str:
    return f"{band_m}m_{sideband}_amp{amp_pd}_ph{phase_pd}_sym{symmetric_phase}"
