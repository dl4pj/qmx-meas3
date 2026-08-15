"""tinySA / tinySA Ultra USB serial backend."""

from __future__ import annotations

import re
import time
from typing import Any

from qmx_ssb_test.sa.base import Capture
from qmx_ssb_test.schema import InstrumentInfo

_FLOAT_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")


class TinySaError(RuntimeError):
    pass


class TinySaAnalyzer:
    def __init__(self, port: str, timeout_s: float = 30.0, baud: int = 115200) -> None:
        import serial

        self.port = port
        self.timeout_s = timeout_s
        self._ser = serial.Serial(port=port, baudrate=baud, timeout=2.0, write_timeout=2.0)
        time.sleep(0.2)
        self._drain()
        self._center_hz = 0.0
        self._span_hz = 0.0
        self._rbw_hz = 0.0
        self._info: InstrumentInfo | None = None

    def _write(self, line: str) -> None:
        self._ser.write((line.strip() + "\r\n").encode("ascii"))

    def _drain(self) -> None:
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            n = getattr(self._ser, "in_waiting", 0) or 0
            if n:
                self._ser.read(n)
            else:
                time.sleep(0.02)

    def _read_until_idle(self, idle_s: float = 0.25, max_s: float | None = None) -> str:
        max_s = max_s if max_s is not None else self.timeout_s
        deadline = time.monotonic() + max_s
        buf = bytearray()
        last = time.monotonic()
        while time.monotonic() < deadline:
            remaining = min(0.2, max(0.05, deadline - time.monotonic()))
            self._ser.timeout = remaining
            chunk = self._ser.read(4096)
            if chunk:
                buf.extend(chunk)
                last = time.monotonic()
            elif time.monotonic() - last >= idle_s and buf:
                break
        return buf.decode("ascii", errors="replace")

    def _cmd(self, line: str, idle_s: float = 0.25) -> str:
        self._drain()
        self._write(line)
        return self._read_until_idle(idle_s=idle_s)

    def identify(self) -> InstrumentInfo:
        raw = self._cmd("info")
        text = " ".join(raw.split())
        self._info = InstrumentInfo(backend="tinysa", idn=text or "tinySA", resource=self.port)
        return self._info

    def configure(
        self,
        center_hz: float,
        span_hz: float,
        rbw_hz: float,
        ref_level_dbm: float,
    ) -> None:
        self._center_hz = center_hz
        self._span_hz = span_hz
        self._rbw_hz = rbw_hz
        rbw_khz = rbw_hz / 1000.0
        self._cmd("pause")
        self._cmd(f"freq {int(center_hz)}")
        self._cmd(f"span {int(span_hz)}")
        self._cmd(f"rbw {rbw_khz:g}")
        self._cmd(f"trace reflevel {ref_level_dbm:g}")

    def capture(self) -> Capture:
        self._cmd("sweep", idle_s=0.1)
        self._cmd("wait", idle_s=min(self.timeout_s, 20.0))
        raw = self._cmd("data 2", idle_s=0.5)
        powers = _parse_floats(raw)
        if len(powers) < 8:
            raise TinySaError(f"tinySA data 2 returned too few points ({len(powers)})")
        freqs = self._frequency_axis(len(powers))
        info = self._info or InstrumentInfo(backend="tinysa", resource=self.port)
        return Capture(
            frequency_hz=freqs,
            power_dbm_sa=powers,
            center_hz=self._center_hz,
            span_hz=self._span_hz,
            rbw_hz=self._rbw_hz,
            instrument=info,
        )

    def _frequency_axis(self, n: int) -> list[float]:
        raw = self._cmd("frequencies")
        freqs = _parse_floats(raw)
        if len(freqs) == n:
            return freqs
        start = self._center_hz - self._span_hz / 2.0
        stop = self._center_hz + self._span_hz / 2.0
        if n == 1:
            return [self._center_hz]
        step = (stop - start) / (n - 1)
        return [start + i * step for i in range(n)]

    def close(self) -> None:
        try:
            self._write("resume")
        except Exception:
            pass
        self._ser.close()


def looks_like_tinysa(port: str, timeout_s: float = 2.0) -> bool:
    try:
        sa = TinySaAnalyzer(port, timeout_s=timeout_s)
    except Exception:
        return False
    try:
        info = sa.identify()
        text = (info.idn or "").lower()
        return "tinysa" in text or "tiny sa" in text
    except Exception:
        return False
    finally:
        try:
            sa.close()
        except Exception:
            pass


def _parse_floats(text: str) -> list[float]:
    values: list[float] = []
    for token in _FLOAT_RE.findall(text):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def list_serial_ports() -> list[Any]:
    from serial.tools import list_ports

    return list(list_ports.comports())
