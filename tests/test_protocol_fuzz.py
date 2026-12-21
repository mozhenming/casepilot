"""协议异常用例生成 + 虚拟从站执行单测（移植策略 / 用例覆盖 / 结果判定）。

运行：pytest tests/test_protocol_fuzz.py -q
"""
from __future__ import annotations

import pathlib
import random
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import modbus_rtu as mrtu  # noqa: E402
from app import protocol_fuzz as pf  # noqa: E402
from app.modbus_sim import VirtualModbusSlave, VirtualSerialPair  # noqa: E402


@pytest.fixture
def rig():
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.04, retries=0)
    try:
        yield slave, client, pair
    finally:
        client.close()
        slave.stop()
        pair.close()


def test_ported_dictionary_and_strategies():
    assert pf.INVALID_FUNCTION_CODES == (0xFF, 0x00, 0xFE, 0x80, 0x81, 0x82, 0x90, 0x91)
    assert 0x41 in pf.MODBUS_FUNCTION_MATRIX and 0x10 in pf.MODBUS_FUNCTION_MATRIX
    assert 0xFF in pf.EXTREME_VALUES and 0x00 in pf.EXTREME_VALUES
    assert set(pf.STRATEGIES) == {"random", "bitflip", "overflow", "dictionary", "sequence_violation"}


def test_generate_cases_structure():
    cases = pf.generate_abnormal_cases()
    assert len(cases) == 26
    names = [c["name"] for c in cases]
    assert len(names) == len(set(names))
    frames = [c["frame"] for c in cases]
    assert len(frames) == len(set(frames))
    for c in cases:
        assert c["frame"] and c["frame_hex"] == c["frame"].hex("-").upper()
        assert c["expect"] in pf.EXPECT_LABELS
        assert c["layer"] in {"frame", "protocol", "application", "timeout"}


def test_cases_cover_required_categories():
    cases = pf.generate_abnormal_cases()
    categories = {c["category"] for c in cases}
    for required in ("bad_crc", "short_frame", "illegal_function", "out_of_range",
                     "illegal_value", "write_protected", "timeout"):
        assert required in categories, required
    expects = {c["expect"] for c in cases}
    assert {"no_response", "exception:1", "exception:2", "exception:3", "timeout", "any"} <= expects
    layers = {c["layer"] for c in cases}
    assert layers == {"frame", "protocol", "application", "timeout"}


def test_mutate_strategies():
    body = mrtu.build_read_request(1, 3, 0, 4)[:-2]
    assert len(body) == 6
    rng = random.Random(1)
    for strategy in ("random", "bitflip", "overflow"):
        mutated = pf.mutate_body(body, strategy, rng, rate=1.0)
        assert mutated[:2] == body[:2]  # 从站地址 + 功能码保持不变
        assert mutated != body
    seq = pf.mutate_body(body, "sequence_violation")
    assert seq[0] == 0xFF and seq[1:] == body[1:]
    dic = pf.mutate_body(body, "dictionary", random.Random(2))
    assert dic[1] in pf.INVALID_FUNCTION_CODES
    with pytest.raises(ValueError):
        pf.mutate_body(body, "not-a-strategy")
    with pytest.raises(ValueError):
        pf.mutate_body(b"\x01", "random")


def test_outcome_from_raw_and_judge():
    assert pf.outcome_from_raw(b"")["kind"] == "no_response"
    exc = mrtu.append_crc(bytes([1, 0x83, 2]))
    o = pf.outcome_from_raw(exc)
    assert o["kind"] == "exception" and o["code"] == 2
    assert pf.judge_outcome("exception:2", o)
    assert not pf.judge_outcome("exception:3", o)
    ok = mrtu.append_crc(bytes([1, 3, 4, 0, 1, 0, 2]))
    assert pf.outcome_from_raw(ok)["kind"] == "response"
    assert pf.judge_outcome("any", pf.outcome_from_raw(ok))
    assert pf.judge_outcome("no_response", pf.outcome_from_raw(b""))
    assert pf.judge_outcome("timeout", pf.outcome_from_raw(b""))
    assert not pf.judge_outcome("no_response", pf.outcome_from_raw(ok))


def test_run_cases_against_virtual_slave(rig):
    slave, client, _pair = rig
    all_cases = pf.generate_abnormal_cases()
    cases = [c for c in all_cases if c["expect"] != "timeout"]  # 超时用例单独用静默从站验证
    results = pf.run_cases(client, cases)
    failed = [(r["name"], r["expect"], r["outcome_label"], r["response_hex"]) for r in results if not r["matched"]]
    assert not failed, failed
    assert len(results) == 25
    assert slave.counters["dropped_bad_crc"] >= 3
    assert slave.counters["dropped_short"] >= 1
    assert slave.counters["ignored_other_slave"] >= 3
    assert slave.counters["exceptions_sent"] >= 15
    # 跑完异常用例后从站仍能正常响应（没被异常帧打崩）
    assert client.read_holding_registers(0, 2) == [100, 200]


def test_illegal_function_returns_exception_1(rig):
    _slave, client, _pair = rig
    case = next(c for c in pf.generate_abnormal_cases() if c["name"] == "illegal_function_ff")
    result = pf.run_case(client, case)
    assert result["matched"]
    assert result["outcome"]["kind"] == "exception"
    assert result["outcome"]["code"] == 1


def test_protected_register_returns_exception_2(rig):
    _slave, client, _pair = rig
    case = next(c for c in pf.generate_abnormal_cases() if c["name"] == "write_protected_register")
    result = pf.run_case(client, case)
    assert result["matched"]
    assert result["outcome"]["code"] == 2


def test_timeout_case_with_silent_slave():
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1, silent=True).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.03, retries=0)
    try:
        case = next(c for c in pf.generate_abnormal_cases() if c["name"] == "timeout_silent_slave")
        result = pf.run_case(client, case)
        assert result["matched"] and result["outcome"]["kind"] == "no_response"
        assert result["elapsed_ms"] >= 20
    finally:
        client.close()
        slave.stop()
        pair.close()