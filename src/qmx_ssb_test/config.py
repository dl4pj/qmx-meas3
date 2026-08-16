"""YAML + pydantic config with CLI overlays."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from qmx_ssb_test.schema import Thresholds

SaBackend = Literal["tinysa", "fsw", "none", "auto"]


class CatConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: str | None = None
    baud: int = 38400
    timeout_s: float = 2.0


class SaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backend: SaBackend = "auto"
    tinysa_port: str | None = None
    fsw_resource: str | None = None
    span_hz: float = 20_000
    rbw_hz: float = 200
    ref_level_dbm: float = 0
    capture_timeout_s: float = 30.0
    # Dedicated wide-span noise sweep (second capture per point)
    noise_enabled: bool = True
    noise_span_hz: float = 200_000
    noise_rbw_hz: float = 1_000


class RfConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_atten_db: float | None = None
    coupler_coupling_db: float = 0.0


class SweepConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settle_s: float = 1.5
    max_tx_s: float = 8.0
    tone_lo_hz: float = 700
    tone_hi_hz: float = 1900
    search_windows_rbw: float = 5
    max_swr_aborts: int | None = None


class SafetyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    swr_threshold: float = 2.0


class ForcedMenuConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cessb: str = "OFF"
    band_auto_ulsb: str = "NO"
    vox: str = "OFF"


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cat: CatConfig = Field(default_factory=CatConfig)
    sa: SaConfig = Field(default_factory=SaConfig)
    rf: RfConfig = Field(default_factory=RfConfig)
    sweep: SweepConfig = Field(default_factory=SweepConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    thresholds: Thresholds = Field(
        default_factory=lambda: Thresholds(
            imd3_dbc=-24.0,
            opposite_sb_dbc=-40.0,
            carrier_dbc=-40.0,
            tone_imbalance_db=1.5,
            swr=2.0,
        )
    )
    forced: ForcedMenuConfig = Field(default_factory=ForcedMenuConfig)
    frequencies_hz: dict[int, int] = Field(default_factory=dict)

    def dut_offset_db(self) -> float:
        atten = self.rf.external_atten_db or 0.0
        return atten + (self.rf.coupler_coupling_db or 0.0)

    def resolved_thresholds(self) -> Thresholds:
        return self.thresholds.model_copy(update={"swr": self.safety.swr_threshold})


class EnvSettings(BaseSettings):
    """Optional environment overrides (QMX_SSB_TEST_PORT, …)."""

    model_config = SettingsConfigDict(env_prefix="QMX_SSB_TEST_", extra="ignore")

    port: str | None = None
    sa: str | None = None


def default_config_path() -> Path:
    cwd = Path.cwd() / "configs" / "default.yaml"
    if cwd.is_file():
        return cwd
    packaged = Path(__file__).resolve().parent / "data" / "default.yaml"
    if packaged.is_file():
        return packaged
    repo = Path(__file__).resolve().parents[2] / "configs" / "default.yaml"
    return repo


def load_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return data or {}


def load_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or default_config_path()
    if not cfg_path.is_file():
        return AppConfig()
    raw = load_yaml(cfg_path)
    freqs = raw.get("frequencies_hz") or {}
    raw["frequencies_hz"] = {int(k): int(v) for k, v in freqs.items()}
    thresholds = raw.get("thresholds") or {}
    safety = raw.get("safety") or {}
    # safety.swr_threshold is the only SWR abort input; thresholds.swr (the
    # archive contract field) is derived from it, never set directly.
    thresholds["swr"] = safety.get("swr_threshold", 2.0)
    raw["thresholds"] = thresholds
    return AppConfig.model_validate(raw)


def apply_env(cfg: AppConfig) -> AppConfig:
    env = EnvSettings()
    data = cfg.model_dump()
    if env.port:
        data["cat"]["port"] = env.port
    if env.sa in ("tinysa", "fsw", "none", "auto"):
        data["sa"]["backend"] = env.sa
    return AppConfig.model_validate(data)


def overlay(
    cfg: AppConfig,
    *,
    port: str | None = None,
    sa: str | None = None,
    tinysa_port: str | None = None,
    fsw_resource: str | None = None,
) -> AppConfig:
    data = cfg.model_dump()
    if port:
        data["cat"]["port"] = port
    if sa:
        data["sa"]["backend"] = sa
    if tinysa_port:
        data["sa"]["tinysa_port"] = tinysa_port
    if fsw_resource:
        data["sa"]["fsw_resource"] = fsw_resource
    return AppConfig.model_validate(data)
