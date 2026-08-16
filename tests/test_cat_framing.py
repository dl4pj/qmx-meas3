from qmx_ssb_test.cat import CatClient, CatTerminalError, encode_command, firmware_at_least, mm_get_cmd, mm_set_cmd, parse_firmware_triple
from typer.testing import CliRunner

from qmx_ssb_test.cli import app


class FakeSerial:
    def __init__(self, reply: bytes) -> None:
        self.written = bytearray()
        self._reply = bytearray(reply)
        self.timeout = 1.0

    def write(self, data: bytes) -> int:
        self.written.extend(data)
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if not self._reply:
            return b""
        chunk = bytes(self._reply[:size])
        del self._reply[:size]
        return chunk

    def close(self) -> None:
        return None


def test_semicolon_termination_no_crlf() -> None:
    payload = encode_command("VN")
    assert payload == b"VN;"
    assert b"\r" not in payload
    assert b"\n" not in payload
    assert encode_command("VN;") == b"VN;"
    assert encode_command("FA14200000") == b"FA14200000;"


def test_encode_rejects_crlf() -> None:
    try:
        encode_command("VN\r")
        assert False, "expected ValueError"
    except ValueError:
        pass
    try:
        encode_command("VN\n")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_client_transact_writes_no_crlf() -> None:
    ser = FakeSerial(b"VN1_04_004QMX;")
    client = CatClient(ser, timeout_s=1.0)
    reply = client.transact("VN")
    assert ser.written == b"VN;"
    assert b"\r" not in ser.written
    assert b"\n" not in ser.written
    assert "1_04_004" in reply


def test_mm_path_encoding() -> None:
    path = "SSB|Predistortion|Ampl. predistort"
    assert mm_get_cmd(path) == "MMSSB|Predistortion|Ampl. predistort"
    assert encode_command(mm_get_cmd(path)) == b"MMSSB|Predistortion|Ampl. predistort;"
    set_cmd = mm_set_cmd(path, "ON")
    assert set_cmd == "MMSSB|Predistortion|Ampl. predistort=ON"
    encoded = encode_command(set_cmd)
    assert encoded.endswith(b";")
    assert b"\r" not in encoded and b"\n" not in encoded
    assert b"=" in encoded


def test_firmware_gate() -> None:
    assert parse_firmware_triple("VN1_02_009QMX;") == (1, 2, 9)
    assert parse_firmware_triple("VN1_04_004QMX;") == (1, 4, 4)
    assert firmware_at_least("VN1_02_009QMX;")
    assert firmware_at_least("VN1_04_004QMX;")
    assert not firmware_at_least("VN1_02_008QMX;")
    assert not firmware_at_least("VN1_00_021QMX;")


def test_cat_terminal_mode_error_on_cr() -> None:
    ser = FakeSerial(b"\rVN1_04_004QMX;")
    client = CatClient(ser, timeout_s=1.0)
    try:
        client.transact("VN")
        assert False, "expected CatTerminalError"
    except CatTerminalError as exc:
        assert "terminal UI" in str(exc)


def test_cat_terminal_mode_error_on_lf() -> None:
    ser = FakeSerial(b"\nVN1_04_004QMX;")
    client = CatClient(ser, timeout_s=1.0)
    try:
        client.transact("VN")
        assert False, "expected CatTerminalError"
    except CatTerminalError:
        pass


def test_doctor_missing_tinysa_port_exits_2() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["doctor", "--sa", "tinysa"])
    assert result.exit_code == 2
    assert "sa.tinysa_port" in result.stderr
    assert "Traceback" not in result.output
