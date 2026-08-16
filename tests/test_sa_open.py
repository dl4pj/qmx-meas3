"""Unit tests for SA backend selection: tinySA4-only guard and auto probe."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.sa import SaOpenError, open_analyzer
from qmx_ssb_test.sa.none import NoneAnalyzer
from qmx_ssb_test.schema import InstrumentInfo


def _fake_analyzer(info_text: str) -> MagicMock:
    mock = MagicMock()
    mock.identify.return_value = InstrumentInfo(
        backend="tinysa", idn=info_text, resource="/dev/ttyACM9"
    )
    return mock


def test_open_tinysa_accepts_ultra() -> None:
    mock = _fake_analyzer("tinySA4_v0.4.5.1 on /dev/ttyACM9")
    with patch("qmx_ssb_test.sa.TinySaAnalyzer", return_value=mock):
        cfg = AppConfig(sa={"backend": "tinysa", "tinysa_port": "/dev/ttyACM9"})
        sa = open_analyzer(cfg)
    assert sa is mock


def test_open_tinysa_rejects_classic() -> None:
    mock = _fake_analyzer("tinySA_v1.4.6 on /dev/ttyACM9")
    with patch("qmx_ssb_test.sa.TinySaAnalyzer", return_value=mock):
        cfg = AppConfig(sa={"backend": "tinysa", "tinysa_port": "/dev/ttyACM9"})
        with pytest.raises(SaOpenError, match="Ultra/Ultra+"):
            open_analyzer(cfg)
    mock.close.assert_called_once()


def test_probe_auto_skips_classic_tiny_sa() -> None:
    classic = _fake_analyzer("tinySA_v1.4.6 on /dev/ttyACM9")
    with (
        patch("qmx_ssb_test.sa.probe_fsw", return_value=None),
        patch("qmx_ssb_test.sa.looks_like_tinysa", return_value=True),
        patch("qmx_ssb_test.sa.list_serial_ports", return_value=[SimpleNamespace(device="/dev/ttyACM9")]),
        patch("qmx_ssb_test.sa.TinySaAnalyzer", return_value=classic),
    ):
        sa = open_analyzer(AppConfig(sa={"backend": "auto"}))
    assert isinstance(sa, NoneAnalyzer)
    classic.close.assert_called_once()
