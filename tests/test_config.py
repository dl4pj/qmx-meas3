from __future__ import annotations

import pytest
from pydantic import ValidationError

from qmx_ssb_test.config import (
    AppConfig,
    EnvSettings,
    apply_env,
    load_config,
    overlay,
)


def test_unknown_keys_are_rejected() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"rf": {"externa_atten_db": 40}})
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"thresholds": {"imd3_dbc": -30, "imd3": -30}})
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"sa": {"rbw": 30}})


def test_known_config_round_trip() -> None:
    cfg = AppConfig.model_validate(
        {
            "cat": {"port": "COM3", "baud": 38400, "timeout_s": 3.0},
            "sa": {
                "backend": "tinysa",
                "tinysa_port": "COM4",
                "span_hz": 20000,
                "rbw_hz": 200,
                "ref_level_dbm": 0,
                "capture_timeout_s": 30.0,
            },
            "rf": {"external_atten_db": 40, "coupler_coupling_db": 0.0},
            "sweep": {"settle_s": 1.5, "max_tx_s": 8.0},
            "safety": {"swr_threshold": 2.0},
            "thresholds": {
                "imd3_dbc": -24.0,
                "opposite_sb_dbc": -40.0,
                "carrier_dbc": -40.0,
                "tone_imbalance_db": 1.5,
                "swr": 2.0,
            },
            "forced": {"cessb": "OFF", "band_auto_ulsb": "NO", "vox": "OFF"},
            "frequencies_hz": {20: 14_200_000},
        }
    )
    assert cfg.cat.port == "COM3"
    assert cfg.sa.backend == "tinysa"
    assert cfg.frequencies_hz == {20: 14_200_000}


def test_overlay_and_env_round_trip() -> None:
    cfg = AppConfig()
    patched = overlay(cfg, port="COM9", sa="fsw", fsw_resource="TCPIP::host::INSTR")
    assert patched.cat.port == "COM9"
    assert patched.sa.backend == "fsw"
    assert patched.sa.fsw_resource == "TCPIP::host::INSTR"


def test_env_settings_reject_unknown_env() -> None:
    import os

    os.environ["QMX_SSB_TEST_BOGUS"] = "x"
    try:
        env = EnvSettings()
        assert env.port is None
    finally:
        del os.environ["QMX_SSB_TEST_BOGUS"]


def test_default_config_loads(tmp_path) -> None:
    cfg = load_config(None)
    assert isinstance(cfg, AppConfig)
    assert cfg.safety.swr_threshold == 2.0


def test_apply_env_keeps_unknown_keys_out() -> None:
    cfg = apply_env(AppConfig())
    assert isinstance(cfg, AppConfig)


def test_swr_threshold_single_source_of_truth(tmp_path) -> None:
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        "safety:\n  swr_threshold: 2.5\n"
        "thresholds:\n"
        "  imd3_dbc: -24.0\n"
        "  opposite_sb_dbc: -40.0\n"
        "  carrier_dbc: -40.0\n"
        "  tone_imbalance_db: 1.5\n"
        "  swr: 9.9\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    # safety.swr_threshold wins; thresholds.swr is derived, not honored.
    assert cfg.safety.swr_threshold == 2.5
    assert cfg.resolved_thresholds().swr == 2.5
    assert cfg.thresholds.swr == 2.5


def test_resolved_thresholds_uses_safety_swr() -> None:
    cfg = AppConfig(safety={"swr_threshold": 3.0})
    assert cfg.resolved_thresholds().swr == 3.0
