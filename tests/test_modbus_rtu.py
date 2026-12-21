"""Modbus RTU 执行器 + 虚拟串口从站单测（无硬件、无网络）。

运行：pytest tests/test_modbus_rtu.py -q
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import modbus_rtu as mrtu  # noqa: E402
from app.modbus_sim import VirtualModbusSlave, VirtualSerialPair  # noqa: E402


@pytest.fixture
def rig():
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.05, retries=1)
    try:
        yield slave, client, pair
    finally:
        client.close()
        slave.stop()
        pair.close()


class StubTransport:
    """返回固定响应字节的传输桩，用于构造坏 CRC / 错从站 / 异常响应。"""

    def __init__(self, response: bytes):
        self.response = bytes(response)
        self.inbox = bytearray(self.response)
        self.written: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.written.append(bytes(data))

    def read(self, n: int, timeout: float) -> bytes:
        out = bytes(self.inbox[:n])
        del self.inbox[:n]
        return out

    def reset_input(self) -> None:
        self.inbox = bytearray(self.response)

    def close(self) -> None:
        pass


def test_crc16_known_vectors():
    assert mrtu.crc16(bytes.fromhex("01030000000A")) == 0xCDC5
    assert mrtu.crc16_bytes(bytes.fromhex("01030000000A")) == bytes.fromhex("C5CD")
    assert mrtu.crc16_bytes(bytes.fromhex("010600010002")) == bytes.fromhex("59CB")
    assert mrtu.crc_ok(bytes.fromhex("0103000000044409"))
    assert not mrtu.crc_ok(bytes.fromhex("0103000000044408"))
    assert not mrtu.crc_ok(b"\x01\x03")


def test_build_read_request():
    req = mrtu.build_read_request(1, 3, 0, 4)
    assert req == bytes.fromhex("0103000000044409")
    assert mrtu.parse_frame(req)["frame_type"] == "request"
    assert mrtu.parse_frame(req)["fields"] == {"address": 0, "quantity": 4}


def test_build_write_requests():
    coil = mrtu.build_write_single_coil(1, 3, True)
    assert coil[:6] == bytes.fromhex("01050003FF00") and mrtu.crc_ok(coil)

    single = mrtu.build_write_single_register(1, 1, 2)
    assert single == bytes.fromhex("01060001000259CB")

    multi = mrtu.build_write_multiple_registers(1, 4, [1111, 2222])
    assert multi[:11] == bytes.fromhex("01100004000204045708AE")
    assert mrtu.crc_ok(multi)
    fields = mrtu.parse_frame(multi)["fields"]
    assert fields["address"] == 4 and fields["quantity"] == 2
    assert fields["registers"] == [1111, 2222]

    coils = mrtu.build_write_multiple_coils(1, 4, [True, True, False])
    assert mrtu.crc_ok(coils)
    cfields = mrtu.parse_frame(coils)["fields"]
    assert cfields["address"] == 4 and cfields["quantity"] == 3
    assert cfields["bits"] == [True, True, False]


def test_parse_frame_types():
    ok_resp = mrtu.append_crc(bytes([1, 3, 4, 0, 100, 0, 200]))
    info = mrtu.parse_frame(ok_resp)
    assert info["frame_type"] == "response" and info["crc_ok"]
    assert info["fields"]["registers"] == [100, 200]

    exc = mrtu.append_crc(bytes([1, 0x83, 2]))
    einfo = mrtu.parse_frame(exc)
    assert einfo["is_exception"] and einfo["frame_type"] == "exception"
    assert einfo["exception_code"] == 2 and einfo["exception_name"] == "ILLEGAL DATA ADDRESS"

    bad = ok_resp[:-1] + bytes([ok_resp[-1] ^ 0xFF])
    binfo = mrtu.parse_frame(bad)
    assert binfo["error"] == "BAD_CRC" and not binfo["crc_ok"]

    sinfo = mrtu.parse_frame(b"\x01\x03\x00")
    assert sinfo["error"] == "SHORT_FRAME"

    mismatch = mrtu.parse_frame(mrtu.append_crc(bytes([1, 3, 4, 0, 1])))
    assert mismatch["error"] == "LENGTH_MISMATCH"

    # 功能码 0xFF 的 8 字节请求：不是异常响应（异常响应固定 5 字节），按未知功能码处理
    weird = mrtu.parse_frame(mrtu.append_crc(bytes([1, 0xFF, 0, 0, 0, 4])))
    assert not weird["is_exception"] and weird["crc_ok"] and weird["error"] is None


def test_build_validation_errors():
    with pytest.raises(ValueError):
        mrtu.build_read_request(1, 3, 0, 0)
    with pytest.raises(ValueError):
        mrtu.build_read_request(1, 3, 0, 126)
    with pytest.raises(ValueError):
        mrtu.build_read_request(1, 1, 0, 2001)
    with pytest.raises(ValueError):
        mrtu.build_read_request(300, 3, 0, 1)
    with pytest.raises(ValueError):
        mrtu.build_read_request(1, 3, -1, 1)
    with pytest.raises(ValueError):
        mrtu.build_write_single_register(1, 0, 70000)
    with pytest.raises(ValueError):
        mrtu.build_write_multiple_registers(1, 0, [])


def test_read_holding_input_and_bits(rig):
    _slave, client, _pair = rig
    assert client.read_holding_registers(0, 4) == [100, 200, 300, 400]
    assert client.read_input_registers(0, 2) == [1000, 1001]
    assert client.read_coils(0, 4) == [True, False, True, False]
    assert client.read_discrete_inputs(0, 4) == [True, False, False, True]
    assert client.stats["requests"] == 4
    assert client.stats["tx_bytes"] > 0 and client.stats["rx_bytes"] > 0


def test_write_single_and_readback(rig):
    slave, client, _pair = rig
    client.write_single_register(2, 999)
    assert client.read_holding_registers(2, 1) == [999]
    assert slave.holding[2] == 999
    client.write_single_coil(1, True)
    assert client.read_coils(1, 1) == [True]
    assert slave.coils[1] is True
    client.write_single_coil(1, False)
    assert client.read_coils(1, 1) == [False]


def test_write_multiple_and_readback(rig):
    slave, client, _pair = rig
    client.write_multiple_registers(4, [1111, 2222, 3333])
    assert client.read_holding_registers(4, 3) == [1111, 2222, 3333]
    assert [slave.holding[4], slave.holding[5], slave.holding[6]] == [1111, 2222, 3333]
    client.write_multiple_coils(4, [True, True, False, True])
    assert client.read_coils(4, 4) == [True, True, False, True]


def test_boundary_max_quantities(rig):
    _slave, client, _pair = rig
    regs = client.read_holding_registers(0, 125)
    assert len(regs) == 125 and regs[0] == 100 and regs[4] == 500
    bits = client.read_coils(0, 2000)
    assert len(bits) == 2000 and bits[:4] == [True, False, True, False]


def test_exception_illegal_address(rig):
    _slave, client, _pair = rig
    with pytest.raises(mrtu.SlaveReportedException) as ei:
        client.read_holding_registers(0xFFFF, 1)
    assert ei.value.exceptioncode == 2
    assert ei.value.exception_name == "ILLEGAL DATA ADDRESS"
    assert client.stats["exception_responses"] == 1


def test_exception_illegal_value_raw(rig):
    slave, client, _pair = rig
    raw = client.send_raw(mrtu.append_crc(bytes([1, 3, 0, 0, 0, 0])))
    info = mrtu.parse_frame(raw)
    assert info["is_exception"] and info["exception_code"] == 3
    assert slave.holding[0] == 100  # 未误写


def test_timeout_retries():
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1, silent=True).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.03, retries=1)
    try:
        with pytest.raises(mrtu.NoResponseError):
            client.read_holding_registers(0, 1)
        assert client.stats["requests"] == 2
        assert client.stats["retries"] == 1
        assert client.stats["timeouts"] == 2
        assert len(client.raw_log) == 2  # 两次 TX，无 RX
    finally:
        client.close()
        slave.stop()
        pair.close()


def test_bad_crc_response_raises_crc_error():
    good = mrtu.append_crc(bytes([1, 3, 4, 0, 100, 0, 200]))
    bad = good[:-1] + bytes([good[-1] ^ 0xFF])
    stub = StubTransport(bad)
    client = mrtu.ModbusRTUClient(stub, slave=1, timeout=0.05, retries=0)
    with pytest.raises(mrtu.CRCError):
        client.read_holding_registers(0, 2)
    assert client.stats["crc_errors"] == 1


def test_wrong_slave_response_rejected():
    stub = StubTransport(mrtu.append_crc(bytes([2, 3, 4, 0, 1, 0, 2])))
    client = mrtu.ModbusRTUClient(stub, slave=1, timeout=0.05, retries=0)
    with pytest.raises(mrtu.InvalidResponseError) as ei:
        client.read_holding_registers(0, 2)
    assert not isinstance(ei.value, mrtu.CRCError)


def test_exception_via_stub():
    stub = StubTransport(mrtu.append_crc(bytes([1, 0x83, 2])))
    client = mrtu.ModbusRTUClient(stub, slave=1, timeout=0.05, retries=0)
    with pytest.raises(mrtu.SlaveReportedException) as ei:
        client.read_holding_registers(0, 2)
    assert ei.value.exceptioncode == 2 and ei.value.functioncode == 3


def test_save_raw_log(rig, tmp_path):
    _slave, client, _pair = rig
    client.read_holding_registers(0, 2)
    path = tmp_path / "raw_trace.json"
    client.save_raw_log(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["stats"]["requests"] == 1
    dirs = [item["direction"] for item in data["log"]]
    assert dirs == ["TX", "RX"]
    assert data["log"][0]["hex"].startswith("01-03-00-00")
    assert data["log"][1]["hex"].startswith("01-03-04-00-64")