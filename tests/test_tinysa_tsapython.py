"""Unit tests for TinySaAnalyzer using mocked tsapython."""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from qmx_ssb_test.sa.tinysa import (
    TINY_SA4_MIN_RBW_HZ,
    TINY_SA4_RBW_KHZ,
    TinySaAnalyzer,
    TinySaError,
    _parse_floats,
    looks_like_tinysa,
    tiny_sa_rbw_khz,
)


def test_parse_floats() -> None:
    raw = b"-8.671875e+01\r\n-8.337500e+01\r\n-8.237500e+01\r"
    floats = _parse_floats(raw)
    assert len(floats) == 3
    assert pytest.approx(floats[0]) == -86.71875
    assert pytest.approx(floats[1]) == -83.375
    assert pytest.approx(floats[2]) == -82.375


def test_tiny_sa_rbw_khz_quantizes() -> None:
    assert tiny_sa_rbw_khz(30) == TINY_SA4_RBW_KHZ[0]
    assert tiny_sa_rbw_khz(1_000) == 1.0
    assert tiny_sa_rbw_khz(3_000) == 3.0
    assert tiny_sa_rbw_khz(30_000) == 30.0
    assert tiny_sa_rbw_khz(100_000) == 100.0
    assert tiny_sa_rbw_khz(900_000) == 850.0
    assert TINY_SA4_MIN_RBW_HZ == 200


def test_tinysa_lifecycle_and_capture() -> None:
    mock_tsa = MagicMock()
    mock_tsa.connect.return_value = True
    mock_tsa.info.return_value = b"tinySA4_v0.4.5.1 on /dev/ttyACM0\r\n"
    # Provide 10 data points
    mock_tsa.data.return_value = b"-90.0 -85.5 -40.0 -20.0 -10.0 -10.5 -22.0 -41.0 -86.0 -90.5\r\n"
    mock_tsa.frequencies.return_value = b"7140000 7142000 7144000 7146000 7148000 7150000 7152000 7154000 7156000 7158000\r\n"

    with patch("tsapython.tinySA", return_value=mock_tsa):
        sa = TinySaAnalyzer("/dev/ttyACM1", timeout_s=5.0)
        info = sa.identify()
        assert info.backend == "tinysa"
        assert "tinySA4_v0.4.5.1" in info.idn
        assert info.resource == "/dev/ttyACM1"

        sa.configure(center_hz=7_150_000, span_hz=20_000, rbw_hz=3_000, ref_level_dbm=0.0)
        mock_tsa.pause.assert_called_once()
        mock_tsa.set_sweep_center.assert_called_with(7_150_000)
        mock_tsa.set_sweep_span.assert_called_with(20_000)
        mock_tsa.rbw.assert_called_with(3)
        mock_tsa.trace_reflevel.assert_called_with(0.0)

        cap = sa.capture()
        mock_tsa.config_sweep.assert_called_once()
        mock_tsa.wait.assert_called_once_with(None)
        mock_tsa.data.assert_called_once_with(2)
        assert len(cap.power_dbm_sa) == 10
        assert len(cap.frequency_hz) == 10
        assert cap.center_hz == 7_150_000
        assert cap.span_hz == 20_000
        assert cap.rbw_hz == 3_000

        # A sub-kHz request (e.g. the 200 Hz floor) goes out as a raw serial
        # command, because tsapython rbw() only accepts integer kHz.
        sa.configure(center_hz=7_150_000, span_hz=20_000, rbw_hz=30, ref_level_dbm=0.0)
        mock_tsa.tinySA_serial.assert_called_with("rbw 0.2\r\n", printBool=False)
        cap2 = sa.capture()
        assert cap2.rbw_hz == 200.0

        sa.close()
        mock_tsa.resume.assert_called_once()
        mock_tsa.disconnect.assert_called_once()


def test_tinysa_connection_failure() -> None:
    mock_tsa = MagicMock()
    mock_tsa.connect.return_value = False

    with patch("tsapython.tinySA", return_value=mock_tsa):
        with pytest.raises(TinySaError, match="Could not open tinySA"):
            TinySaAnalyzer("/dev/nonexistent")


def test_looks_like_tinysa() -> None:
    mock_tsa = MagicMock()
    mock_tsa.connect.return_value = True
    mock_tsa.info.return_value = b"tinySA Ultra v0.4.5\r\n"

    with patch("tsapython.tinySA", return_value=mock_tsa):
        assert looks_like_tinysa("/dev/ttyACM3")

    mock_tsa.info.return_value = b"Arduino Uno R3\r\n"
    with patch("tsapython.tinySA", return_value=mock_tsa):
        assert not looks_like_tinysa("/dev/ttyACM3")
