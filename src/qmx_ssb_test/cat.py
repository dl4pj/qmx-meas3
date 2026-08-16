"""Kenwood-style CAT framing for QRP Labs QMX.

Commands are ASCII and semicolon-terminated. Never send CR or LF: a carriage
return drops the USB ACM port into the terminal UI.
"""

from __future__ import annotations

import re
import time
from typing import Protocol

MIN_FIRMWARE = (1, 2, 9)
_VN_RE = re.compile(r"(\d+)_(\d+)_(\d+)")


class CatError(Exception):
    """Radio returned `?;` or a malformed reply."""


class CatTimeout(CatError):
    """Timed out waiting for a semicolon-terminated reply."""


class CatTerminalError(CatError):
    """QMX CAT never emits CR/LF; seeing one means the port dropped into the terminal UI."""


class SerialLike(Protocol):
    def write(self, data: bytes) -> int: ...
    def read(self, size: int = 1) -> bytes: ...
    def close(self) -> None: ...
    @property
    def timeout(self) -> float | None: ...
    @timeout.setter
    def timeout(self, value: float | None) -> None: ...


def encode_command(command: str) -> bytes:
    """Build a CAT payload: command body plus `;`, never CR/LF."""
    if "\r" in command or "\n" in command:
        raise ValueError("CAT command must not contain CR or LF")
    body = command.strip()
    if body.endswith(";"):
        body = body[:-1]
    if "\r" in body or "\n" in body:
        raise ValueError("CAT command must not contain CR or LF")
    payload = body + ";"
    encoded = payload.encode("ascii")
    if b"\r" in encoded or b"\n" in encoded:
        raise ValueError("CAT payload must not contain CR or LF")
    return encoded


def mm_get_cmd(path: str) -> str:
    return f"MM{path}"


def mm_set_cmd(path: str, value: str) -> str:
    if ";" in path or ";" in value:
        raise ValueError("MM path/value must not contain a semicolon")
    return f"MM{path}={value}"


def mm_query_cmd(path: str) -> str:
    return f"MM{path}?"


def parse_firmware_triple(vn_reply: str) -> tuple[int, int, int]:
    text = vn_reply.strip().rstrip(";").removeprefix("VN")
    match = _VN_RE.search(text)
    if not match:
        raise CatError(f"Cannot parse firmware from VN reply {vn_reply!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def firmware_at_least(vn_reply: str, minimum: tuple[int, int, int] = MIN_FIRMWARE) -> bool:
    return parse_firmware_triple(vn_reply) >= minimum


def format_firmware_triple(triple: tuple[int, int, int]) -> str:
    return f"{triple[0]}_{triple[1]:02d}_{triple[2]:03d}"


def strip_prefix(reply: str, prefix: str) -> str:
    text = reply.strip().rstrip(";")
    if text.startswith(prefix):
        return text[len(prefix) :]
    return text


class CatClient:
    def __init__(self, serial: SerialLike, timeout_s: float = 2.0) -> None:
        self._ser = serial
        self.timeout_s = timeout_s
        self._ser.timeout = timeout_s

    @classmethod
    def open(cls, port: str, baud: int = 38400, timeout_s: float = 2.0) -> CatClient:
        import serial

        ser = serial.Serial(
            port=port,
            baudrate=baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout_s,
            write_timeout=timeout_s,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )
        return cls(ser, timeout_s=timeout_s)

    def close(self) -> None:
        self._ser.close()

    def write_raw(self, command: str) -> None:
        self._ser.write(encode_command(command))

    def _read_until_semicolon(self, timeout_s: float) -> str:
        deadline = time.monotonic() + timeout_s
        buf = bytearray()
        while time.monotonic() < deadline:
            remaining = max(0.01, deadline - time.monotonic())
            old = self._ser.timeout
            self._ser.timeout = remaining
            try:
                chunk = self._ser.read(1)
            finally:
                self._ser.timeout = old
            if not chunk:
                continue
            if chunk in (b"\r", b"\n"):
                raise CatTerminalError(
                    "QMX CAT never emits CR/LF; the port may have dropped into the "
                    "terminal UI. Never send CR on the CAT port; reopen the port."
                )
            buf.extend(chunk)
            if chunk == b";":
                text = buf.decode("ascii", errors="replace")
                if text == "?;" or text.endswith("?;"):
                    raise CatError(f"CAT error reply {text!r}")
                return text
        raise CatTimeout(f"Timeout waiting for CAT reply, buffer={bytes(buf)!r}")

    def transact(self, command: str, timeout_s: float | None = None) -> str:
        self.write_raw(command)
        return self._read_until_semicolon(timeout_s if timeout_s is not None else self.timeout_s)

    def send_noreply(self, command: str, drain_s: float = 0.25) -> str | None:
        """Send a command that may have no reply (TX, RX, MU)."""
        self.write_raw(command)
        try:
            return self._read_until_semicolon(drain_s)
        except CatTimeout:
            return None

    def get(self, command: str) -> str:
        return self.transact(command)

    def mm_get(self, path: str) -> str:
        reply = self.transact(mm_get_cmd(path))
        return strip_prefix(reply, "MM")

    def mm_set(self, path: str, value: str) -> str | None:
        return self.send_noreply(mm_set_cmd(path, value), drain_s=0.4)

    def mm_query(self, path: str) -> str:
        reply = self.transact(mm_query_cmd(path))
        return strip_prefix(reply, "MM")
