"""串口报文自动分析单测（CRC / 字段 / 异常归类 / 日志格式 / 报告 / 寄存器解码）。

运行：pytest tests/test_serial_analyzer.py -q
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import serial_analyzer as sa  # noqa: E402
from app.modbus_rtu import append_crc, build_read_request  # noqa: E402


def test_parse_hex_frame_variants():
    expected = bytes.fromhex("0103000000044409")
    assert sa.parse_hex_frame("01-03-00-00-00-04-44-09") == expected
    assert sa.parse_hex_frame("01 03 00 00 00 04 44 09") == expected
    assert sa.parse_hex_frame("0103000000044409") == expected
    assert sa.parse_hex_frame("0x01 0x03 0x00 0x00 0x00 0x04 0x44 0x09") == expected
    with pytest.raises(ValueError):
        sa.parse_hex_frame("0103A")
    with pytest.raises(ValueError):
        sa.parse_hex_frame("ZZZZ")
    with pytest.raises(ValueError):
        sa.parse_hex_frame("   ")


def test_analyze_request_frame():
    info = sa.analyze_frame(build_read_request(1, 3, 0, 4))
    assert info["err"] == "NO" and info["crc_ok"]
    assert info["slave"] == 1 and info["function"] == 3
    assert info["function_name"] == "READ_HOLDING_REGISTERS"
    assert info["frame_type"] == "request"
    assert info["fields"] == {"address": 0, "quantity": 4}


def test_analyze_response_frame():
    resp = append_crc(bytes([1, 3, 4, 0, 100, 0, 200]))
    info = sa.analyze_frame(resp)
    assert info["err"] == "NO" and info["frame_type"] == "response"
    assert info["fields"]["byte_count"] == 4
    assert info["fields"]["registers"] == [100, 200]


def test_analyze_exception_frame():
    info = sa.analyze_frame(append_crc(bytes([1, 0x83, 2])))
    assert info["err"] == "EXCEPT_FRAME"
    assert info["is_exception"] and info["exception_code"] == 2
    assert info["exception_name"] == "ILLEGAL DATA ADDRESS"


def test_bad_crc_and_short_frame():
    req = build_read_request(1, 3, 0, 4)
    bad = req[:-1] + bytes([req[-1] ^ 0xFF])
    assert sa.analyze_frame(bad)["err"] == "BAD_CRC"
    assert sa.analyze_frame(b"\x01\x03\x00")["err"] == "SHORT_FRAME"
    assert sa.analyze_frame(b"\x01\x03")["err"] == "SHORT_FRAME"


def test_write_frames_parse():
    fc05 = sa.analyze_frame(append_crc(bytes([1, 5, 0, 3, 0xFF, 0])))
    assert fc05["fields"]["address"] == 3 and fc05["fields"]["coil_value"] is True
    fc06 = sa.analyze_frame(append_crc(bytes([1, 6, 0, 1, 0, 2])))
    assert fc06["fields"] == {"address": 1, "value": 2}
    fc16 = sa.analyze_frame(append_crc(bytes([1, 16, 0, 4, 0, 2, 4, 4, 0x57, 8, 0xAE])))
    assert fc16["frame_type"] == "request"
    assert fc16["fields"]["registers"] == [1111, 2222]


def test_parse_sourceperl_csv_line():
    # 原仓库 README 示例行：DATE=2015-11-05T17:31:27.977;ERR=NO;FRAME=01-03-50-00-00-04-55-09;SLAVE=1;
    line = "DATE=2015-11-05T17:31:27.977;ERR=NO;FRAME=01-03-50-00-00-04-55-09;SLAVE=1;"
    parsed = sa.parse_log_line(line)
    assert parsed is not None
    assert parsed["raw"] == "01-03-50-00-00-04-55-09"
    assert parsed["source"] == "csv"
    assert parsed["ts"] == "2015-11-05T17:31:27.977"
    result = sa.analyze_log(line)
    assert result["summary"]["total"] == 1
    assert result["frames"][0]["slave"] == 1
    assert result["frames"][0]["function"] == 3


def test_parse_trace_and_plain_lines():
    trace = "2026-12-22T10:00:00.123 | TX | 01-03-00-00-00-04-44-09 | attempt=1"
    p = sa.parse_log_line(trace)
    assert p["ts"] == "2026-12-22T10:00:00.123"
    assert p["direction"] == "TX" and p["source"] == "trace"
    assert p["raw"] == "01-03-00-00-00-04-44-09"

    plain = sa.parse_log_line("RX: 01 03 04 00 64 00 C8 3B F0")
    assert plain["direction"] == "RX" and plain["raw"].startswith("01-03-04")

    raw_only = sa.parse_log_line("0103000000044409")
    assert raw_only is not None and raw_only["source"] == "hex"
    # 空 RX 的 trace 行不能把时间戳误当 hex 帧（26-12-22）
    assert sa.parse_log_line("2026-12-22T10:00:00.123 | RX |  | attempt=1") is None
    assert sa.parse_log_line("这不是一行报文") is None


def test_to_csv_line_roundtrip():
    req = build_read_request(1, 3, 0, 4)
    line = sa.to_csv_line(sa.analyze_frame(req), date="2026-12-22T10:00:00.000")
    assert line.startswith("DATE=2026-12-22T10:00:00.000;ERR=NO;FRAME=01-03-00-00-00-04-44-09;SLAVE=1;")
    parsed = sa.parse_log_line(line)
    assert parsed["raw"] == req.hex("-").upper()
    assert sa.analyze_log(line)["summary"]["ok"] == 1


def test_summarize_counts():
    req = build_read_request(1, 3, 0, 4)
    resp = append_crc(bytes([1, 3, 4, 0, 100, 0, 200]))
    exc = append_crc(bytes([1, 0x83, 2]))
    bad = req[:-1] + bytes([req[-1] ^ 0xFF])
    log = "\n".join([req.hex("-"), resp.hex("-"), exc.hex("-"), bad.hex("-")])
    result = sa.analyze_log(log)
    summary = result["summary"]
    assert summary["total"] == 4
    assert summary["ok"] == 2
    assert summary["errors"] == 2
    assert summary["error_rate"] == 0.5
    assert summary["error_counts"]["BAD_CRC"] == 1
    assert summary["error_counts"]["EXCEPT_FRAME"] == 1
    assert summary["exception_frames"] == 1
    assert summary["exception_codes"]["0x02 ILLEGAL DATA ADDRESS"] == 1
    assert summary["function_counts"]["0x03 READ_HOLDING_REGISTERS"] == 4
    assert summary["slave_counts"]["1"] == 4


def test_render_markdown():
    req = build_read_request(1, 3, 0, 4)
    bad = req[:-1] + bytes([req[-1] ^ 0xFF])
    exc = append_crc(bytes([1, 0x83, 2]))
    result = sa.analyze_log("\n".join([req.hex("-"), bad.hex("-"), exc.hex("-")]))
    md = sa.render_markdown(result, title="测试报告")
    assert "# 测试报告" in md
    assert "错误分类统计" in md and "BAD_CRC" in md and "EXCEPT_FRAME" in md
    assert "帧明细" in md and "异常帧列表" in md
    assert req.hex("-").upper() in md
    assert "异常码 0x02 ILLEGAL DATA ADDRESS" in md


def test_silent_interval():
    value = sa.silent_interval_seconds(9600)
    assert value == pytest.approx((1.0 / 9600) * 11 * 3.5 * 1.3)
    assert 0.005 < value < 0.006
    with pytest.raises(ValueError):
        sa.silent_interval_seconds(0)


def test_register_conversions():
    assert sa.registers_to_int32([0x0001, 0x0002]) == 65538
    assert sa.registers_to_int32([0xFFFF, 0xFFFF]) == -1
    assert sa.registers_to_uint32([0xFFFF, 0xFFFF]) == 4294967295
    assert sa.registers_to_float32([0x3F80, 0x0000]) == pytest.approx(1.0)
    assert sa.registers_to_double([0x3FF0, 0x0000, 0x0000, 0x0000]) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        sa.registers_to_float32([0x3F80])


def test_analyze_file(tmp_path):
    req = build_read_request(1, 3, 0, 4)
    path = tmp_path / "trace.txt"
    path.write_text(f"2026-12-22T10:00:00.000 | TX | {req.hex('-').upper()} | attempt=1\n", encoding="utf-8")
    result = sa.analyze_file(path)
    assert result["summary"]["total"] == 1
    assert result["frames"][0]["direction"] == "TX"


def test_cli_hex_mode(capsys):
    req = build_read_request(1, 3, 0, 4)
    assert sa.main(["-e", req.hex("-")]) == 0
    out = capsys.readouterr().out
    assert "ERR=NO" in out and "READ_HOLDING_REGISTERS" in out
    assert sa.main(["-e", "01-83-02-00-00"]) == 1