"""协议异常用例生成与执行：Modbus RTU 异常帧（坏 CRC / 截断 / 非法功能码 / 越界 / 写保护 / 超时…）。

开源移植说明（真实来源，非原创声明）：
- 仓库：ridpath/ics-scada-fuzzer（MIT）
  https://github.com/ridpath/ics-scada-fuzzer
  commit：09c328fb773a5e5f12e9f6e489a31913cea7f255
  移植内容（文件 ics_fuzzer.c）：
  1) 变异策略枚举 RANDOM / BITFLIP / OVERFLOW / DICTIONARY / SEQUENCE_VIOLATION
     → STRATEGIES 与 mutate_body()
  2) init_ot_dictionary() 的非法功能码字典 {0xFF,0x00,0xFE,0x80,0x81,0x82,0x90,0x91}
     → INVALID_FUNCTION_CODES
  3) modbus_function_matrix[] → MODBUS_FUNCTION_MATRIX
  4) extreme_values[] → EXTREME_VALUES
  改写点：原项目面向 Modbus TCP 的 12 字节报文；本项目适配为 Modbus RTU 帧
  （从站地址 + 功能码 + 负载 + CRC16），变异后重算 CRC16，并新增「语义异常用例」
  （越界寄存器 / 数量越界 / 写保护 / 非法线圈值 / 超时静默）以及基于虚拟从站的结果判定。
- 字段布局参考：y1t2r4/boofuzz-modbus（Apache-2.0，commit 16fac442dc85054ac27bf26e4c7039b7f5731127）
  中的 function code / start address / quantity 定义，未直接嵌入其代码。
- 许可证与完整说明见仓库根目录 THIRD_PARTY_NOTICES.md 与 third_party/licenses/。
"""
from __future__ import annotations

import random
import time
from typing import Any, Sequence

from app.modbus_rtu import (
    EXCEPTION_NAMES,
    FUNC_READ_HOLDING_REGISTERS,
    append_crc,
    build_read_request,
    build_write_single_register,
    parse_frame,
)

# 移植自 ics_fuzzer.c：init_ot_dictionary() / modbus_function_matrix[]
INVALID_FUNCTION_CODES = (0xFF, 0x00, 0xFE, 0x80, 0x81, 0x82, 0x90, 0x91)
MODBUS_FUNCTION_MATRIX = (
    0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x0F, 0x10,
    0x07, 0x08, 0x14, 0x16, 0x41, 0x42, 0x43, 0x44,
    0x45, 0x46, 0x47, 0x48,
)
EXTREME_VALUES = (0xFF, 0x7F, 0x80, 0x00, 0x01, 0x02, 0xFD, 0xFE, 0x7F, 0x3F)
STRATEGIES = ("random", "bitflip", "overflow", "dictionary", "sequence_violation")

EXPECT_LABELS = {
    "no_response": "从站静默丢弃（无响应）",
    "timeout": "主站超时重试后抛 NoResponseError",
    "exception:1": "异常响应 0x01 ILLEGAL FUNCTION",
    "exception:2": "异常响应 0x02 ILLEGAL DATA ADDRESS",
    "exception:3": "异常响应 0x03 ILLEGAL DATA VALUE",
    "any": "从站不崩溃，任意响应均可接受",
}


def mutate_body(body: bytes, strategy: str, rng: random.Random | None = None, rate: float = 1.0) -> bytes:
    """按 ics_fuzzer.c 的策略变异 RTU 帧体（从站地址 + 功能码 + 负载，不含 CRC）。

    - random / bitflip / overflow：从第 3 个字节（寄存器地址起始）按 rate 概率逐字节变异；
    - dictionary：把功能码替换为非法功能码字典中的值；
    - sequence_violation：把从站地址置 0xFF（对应原 C 代码 packet[0]=0xFF）。
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"未知策略：{strategy!r}，可选 {STRATEGIES}")
    if len(body) < 2:
        raise ValueError("帧体过短（至少需要从站地址 + 功能码）")
    rng = rng or random.Random(0)
    data = bytearray(body)
    if strategy == "sequence_violation":
        data[0] = 0xFF
        return bytes(data)
    if strategy == "dictionary":
        data[1] = rng.choice(INVALID_FUNCTION_CODES)
        return bytes(data)
    for i in range(2, len(data)):
        if rng.random() >= rate:
            continue
        if strategy == "random":
            data[i] = rng.randrange(256)
        elif strategy == "bitflip":
            data[i] ^= 1 << rng.randrange(8)
        elif strategy == "overflow":
            data[i] = 0xFF
    return bytes(data)


def _raw_body(slave: int, functioncode: int, payload: bytes) -> bytes:
    return bytes((slave & 0xFF, functioncode & 0xFF)) + bytes(payload)


def generate_abnormal_cases(
    slave: int = 1,
    base_address: int = 0,
    base_quantity: int = 4,
    seed: int = 20261222,
) -> list[dict[str, Any]]:
    """生成确定性的 Modbus RTU 异常用例列表（默认 25 条，覆盖帧 / 协议 / 应用 / 超时四层）。"""
    rng = random.Random(seed)
    base = build_read_request(slave, FUNC_READ_HOLDING_REGISTERS, base_address, base_quantity)
    body = base[:-2]
    cases: list[dict[str, Any]] = []

    def add(name: str, category: str, layer: str, frame: bytes, expect: str, description: str) -> None:
        cases.append(
            {
                "name": name,
                "category": category,
                "layer": layer,
                "frame": bytes(frame),
                "frame_hex": bytes(frame).hex("-").upper(),
                "expect": expect,
                "expect_label": EXPECT_LABELS.get(expect, expect),
                "description": description,
            }
        )

    # ---- 帧层：CRC / 截断 / 多余字节 ----
    add("bad_crc_tail", "bad_crc", "frame", base[:-1] + bytes((base[-1] ^ 0xFF,)), "no_response",
        "CRC 尾字节翻转，从站应静默丢弃")
    bad_body = bytes((body[0], body[1], body[2] ^ 0x01)) + body[3:]
    add("bad_crc_payload", "bad_crc", "frame", bad_body + base[-2:], "no_response",
        "负载改 1 字节但不重算 CRC，从站应静默丢弃")
    add("short_frame_truncated", "short_frame", "frame", base[:-2], "no_response",
        "合法请求截掉 CRC 两字节，帧不完整应从站丢弃")
    add("short_frame_2bytes", "short_frame", "frame", base[:2], "no_response",
        "只发从站地址 + 功能码 2 字节，从站应丢弃")
    add("extra_trailing_bytes", "length_mismatch", "frame", base + b"\xAA\x55", "no_response",
        "合法帧后追加 2 字节垃圾（AA 55），CRC 校验失败应从站丢弃")

    # ---- 协议层：非法功能码 / 越界地址 / 数量越界 ----
    add("illegal_function_07", "illegal_function", "protocol",
        append_crc(_raw_body(slave, 0x07, body[2:])), "exception:1",
        "未支持功能码 0x07（读异常状态），应回异常码 0x01")
    add("illegal_function_ff", "illegal_function", "protocol",
        append_crc(_raw_body(slave, 0xFF, body[2:])), "exception:1",
        "非法功能码字典中的 0xFF，应回异常码 0x01")
    add("illegal_function_00", "illegal_function", "protocol",
        append_crc(_raw_body(slave, 0x00, body[2:])), "exception:1",
        "非法功能码 0x00，应回异常码 0x01")
    add("matrix_unsupported_0x41", "illegal_function", "protocol",
        append_crc(_raw_body(slave, 0x41, body[2:])), "exception:1",
        "功能码矩阵里的厂商自定义码 0x41（从站未实现），应回异常码 0x01")
    add("out_of_range_register", "out_of_range", "protocol",
        build_read_request(slave, 3, 0xFFFF, 1), "exception:2",
        "读保持寄存器地址 0xFFFF（越界），应回异常码 0x02")
    add("out_of_range_coil", "out_of_range", "protocol",
        build_read_request(slave, 1, 0xFFFF, 8), "exception:2",
        "读线圈地址 0xFFFF（越界），应回异常码 0x02")
    add("quantity_zero", "illegal_value", "protocol",
        append_crc(_raw_body(slave, 3, b"\x00\x00\x00\x00")), "exception:3",
        "FC03 读取数量为 0，应回异常码 0x03")
    add("quantity_too_large", "illegal_value", "protocol",
        append_crc(_raw_body(slave, 3, b"\x00\x00\x00\x7E")), "exception:3",
        "FC03 读取数量 126（超过单次上限 125），应回异常码 0x03")
    add("read_too_many_bits", "illegal_value", "protocol",
        append_crc(_raw_body(slave, 1, b"\x00\x00\x07\xD1")), "exception:3",
        "FC01 读取数量 2001（超过单次上限 2000），应回异常码 0x03")

    # ---- 应用层：写保护 / 非法值 / 字节数不符 ----
    add("write_protected_register", "write_protected", "application",
        build_write_single_register(slave, 15, 1), "exception:2",
        "写保护寄存器 15（模拟出厂校准区），应回异常码 0x02")
    add("write_single_coil_bad_value", "illegal_value", "application",
        append_crc(_raw_body(slave, 5, b"\x00\x00\x12\x34")), "exception:3",
        "FC05 写线圈值不是 0xFF00/0x0000，应回异常码 0x03")
    add("write_multiple_registers_count_mismatch", "length_mismatch", "application",
        append_crc(_raw_body(slave, 16, b"\x00\x00\x00\x02\x02\x00\x01")), "exception:3",
        "FC16 声明 2 个寄存器（应 4 字节）但字节数字段为 2，应回异常码 0x03")
    add("write_multiple_registers_protected", "write_protected", "application",
        append_crc(_raw_body(slave, 16, b"\x00\x0F\x00\x01\x02\x00\x01")), "exception:2",
        "FC16 批量写包含写保护寄存器 15，应回异常码 0x02")

    # ---- 移植策略变异：bitflip / overflow / sequence_violation / random ----
    bit_addr = bytearray(body)
    bit_addr[2] ^= 0x80  # 地址 0x0000 → 0x8000
    add("bitflip_address", "bitflip", "protocol", append_crc(bytes(bit_addr)), "exception:2",
        "BITFLIP 策略：地址高位翻转 → 0x8000 越界，应回异常码 0x02")
    bit_qty = bytearray(body)
    bit_qty[4] ^= 0x01  # 数量 0x0004 → 0x0104 = 260
    add("bitflip_quantity", "bitflip", "protocol", append_crc(bytes(bit_qty)), "exception:3",
        "BITFLIP 策略：数量高位翻转 → 260 超上限，应回异常码 0x03")
    add("overflow_all_ff", "overflow", "protocol",
        append_crc(bytes((body[0], body[1])) + b"\xFF" * (len(body) - 2)), "exception:3",
        "OVERFLOW 策略：地址与数量全置 0xFF（数量 65535 超上限），应回异常码 0x03")
    seq_body = mutate_body(body, "sequence_violation")
    add("sequence_violation_slave_ff", "sequence_violation", "protocol", append_crc(seq_body), "no_response",
        "SEQUENCE_VIOLATION 策略：从站地址置 0xFF（非本机），应无响应")
    rand_body = mutate_body(body, "random", rng, rate=1.0)
    add("random_mutation", "random", "application", append_crc(rand_body), "any",
        "RANDOM 策略：随机改负载并重算 CRC，从站可回正常响应或异常码，但不能崩溃")

    # ---- 从站地址 ----
    add("wrong_slave_id", "wrong_slave", "protocol",
        build_read_request(247, 3, 0, 4), "no_response",
        "发给从站 247（本从站为 1），应无响应")
    add("broadcast_read", "broadcast", "protocol",
        build_read_request(0, 3, 0, 4), "no_response",
        "广播地址 0 读请求，从站不应回复")

    # ---- 超时层：从站静默 ----
    add("timeout_silent_slave", "timeout", "timeout", base, "timeout",
        "从站静默不回包，主站超时重试后抛 NoResponseError")

    return cases


def outcome_from_raw(raw: bytes) -> dict[str, Any]:
    """把原始响应字节归类成 outcome 字典。"""
    if not raw:
        return {"kind": "no_response", "code": None, "code_name": "", "crc_ok": None}
    info = parse_frame(raw)
    if info["is_exception"]:
        return {
            "kind": "exception",
            "code": info["exception_code"],
            "code_name": EXCEPTION_NAMES.get(info["exception_code"], "UNKNOWN"),
            "crc_ok": info["crc_ok"],
        }
    if info["crc_ok"]:
        return {"kind": "response", "code": None, "code_name": "", "crc_ok": True}
    return {"kind": "bad_crc_response", "code": None, "code_name": "", "crc_ok": False}


def outcome_label(outcome: dict[str, Any]) -> str:
    kind = outcome.get("kind")
    if kind == "no_response":
        return "无响应"
    if kind == "exception":
        return f"异常码 0x{outcome.get('code', 0):02X} {outcome.get('code_name', '')}".strip()
    if kind == "response":
        return "正常响应"
    if kind == "bad_crc_response":
        return "响应 CRC 错"
    return str(kind)


def judge_outcome(expect: str, outcome: dict[str, Any]) -> bool:
    """按 expect 判定实际 outcome 是否符合预期。"""
    if expect == "any":
        return True
    if expect in ("no_response", "timeout"):
        return outcome.get("kind") == "no_response"
    if expect.startswith("exception:"):
        want = int(expect.split(":", 1)[1])
        return outcome.get("kind") == "exception" and outcome.get("code") == want
    return False


def run_case(client: Any, case: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
    """用客户端原始收发接口执行一条异常用例并判定。"""
    t0 = time.perf_counter()
    raw = client.send_raw(case["frame"], timeout=timeout)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    outcome = outcome_from_raw(raw)
    result = {
        "name": case["name"],
        "category": case["category"],
        "layer": case["layer"],
        "frame_hex": case["frame_hex"],
        "expect": case["expect"],
        "expect_label": case.get("expect_label", case["expect"]),
        "description": case["description"],
        "response_hex": raw.hex("-").upper() if raw else "",
        "outcome": outcome,
        "outcome_label": outcome_label(outcome),
        "matched": judge_outcome(case["expect"], outcome),
        "elapsed_ms": elapsed_ms,
    }
    return result


def run_cases(client: Any, cases: Sequence[dict[str, Any]], timeout: float | None = None) -> list[dict[str, Any]]:
    return [run_case(client, case, timeout=timeout) for case in cases]