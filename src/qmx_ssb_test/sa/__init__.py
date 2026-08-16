"""Open a spectrum analyzer: tinysa, fsw, none, or auto (FSW → tinySA → none)."""

from __future__ import annotations

import sys

from qmx_ssb_test.config import AppConfig
from qmx_ssb_test.sa.base import SpectrumAnalyzer
from qmx_ssb_test.sa.fsw import FswAnalyzer, probe_fsw
from qmx_ssb_test.sa.none import NoneAnalyzer
from qmx_ssb_test.sa.tinysa import TINY_SA_MIN_RBW_KHZ, TinySaAnalyzer, list_serial_ports, looks_like_tinysa


class SaOpenError(RuntimeError):
    pass


def open_analyzer(config: AppConfig, cat_port: str | None = None) -> SpectrumAnalyzer:
    backend = config.sa.backend
    if backend == "none":
        return NoneAnalyzer()
    if backend == "tinysa":
        port = config.sa.tinysa_port
        if not port:
            raise SaOpenError("sa.tinysa_port (or --tinysa-port) is required for --sa tinysa")
        _warn_tiny_rbw(config)
        sa = TinySaAnalyzer(port, timeout_s=config.sa.capture_timeout_s)
        sa.identify()
        return sa
    if backend == "fsw":
        resource = config.sa.fsw_resource
        if not resource:
            raise SaOpenError("sa.fsw_resource (or --fsw-resource) is required for --sa fsw")
        sa = FswAnalyzer(resource)
        sa.identify()
        return sa
    if backend == "auto":
        return _probe_auto(config, cat_port=cat_port)
    raise SaOpenError(f"Unknown SA backend {backend!r}")


def _probe_auto(config: AppConfig, cat_port: str | None) -> SpectrumAnalyzer:
    fsw = probe_fsw(config.sa.fsw_resource)
    if fsw is not None:
        return fsw
    ports: list[str] = []
    if config.sa.tinysa_port:
        ports.append(config.sa.tinysa_port)
    for info in list_serial_ports():
        device = getattr(info, "device", None)
        if device and device not in ports and device != cat_port:
            ports.append(device)
    for port in ports:
        if looks_like_tinysa(port):
            _warn_tiny_rbw(config)
            sa = TinySaAnalyzer(port, timeout_s=config.sa.capture_timeout_s)
            sa.identify()
            return sa
    return NoneAnalyzer()


def _warn_tiny_rbw(config: AppConfig) -> None:
    if config.sa.rbw_hz < TINY_SA_MIN_RBW_KHZ * 1000:
        print(
            f"warning: tinySA RBW floor is {TINY_SA_MIN_RBW_KHZ} kHz; "
            f"configured {config.sa.rbw_hz:.0f} Hz will be clamped (tones are 1.2 kHz apart)",
            file=sys.stderr,
        )
