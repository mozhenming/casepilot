"""串口报文自动分析：日志 / hex → 字段解析、CRC 校验、异常归类、Markdown 报告。

开源移植说明（真实来源，非原创声明）：
- 仓库：sourceperl/modbus-serial-monitor（MIT）
  https://github.com/sourceperl/modbus-serial-monitor
  commit：c340b76067da1d2b77acba7c26ee3ea860a547ab
  移植内容：
  1) scripts/modbus-scan-serial 的 frame2crc() CRC-16 计算与错误分类
     （SHORT_FRAME / BAD_CRC / EXCEPT_FRAME / NO）→ analyze_frame()
  2) scripts/modbus-scan-serial 的帧间隔静默时间
     (1/baudrate)*11*3.5*1.3 → silent_interval_seconds()
  3) scripts/modbus-scan-serial 的 CSV 输出格式
     DATE=..;ERR=NO;FRAME=..;SLAVE=..; → to_csv_line() / parse_log_line()
  4) scripts/conv-data-gui 的 LONG / SINGLE / DOUBLE 寄存器解码思路
     → registers_to_int32() / registers_to_float32() / registers_to_double()
  改写点：从「命令行循环读串口」改为可导入的日志分析器：支持 CSV、纯 hex、
  带时间戳与 TX/RX 方向的 trace 行；新增统计汇总与 Markdown 报告。
- 许可证与完整说明见仓库根目录 THIRD_PARTY_NOTICES.md 与 third_party/licenses/。
"""
from __future__ import annotations

import argparse
import re
import struct
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from app.modbus_rtu import EXCEPTION_NAMES, FUNCTION_NAMES, parse_frame

ERROR_LABELS = ("NO", "SHORT_FRAME", "BAD_CRC", "EXCEPT_FRAME", "LENGTH_MISMATCH")


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------
def silent_interval_seconds(baudrate: int, bits_per_char: int = 11, margin: float = 1.3) -> float:
    """Modbus RTU 帧间静默时间：3.5 个字符时间 × 1.3 余量（移植自 modbus-scan-serial）。"""
    if baudrate <= 0:
        raise ValueError("baudrate 必须大于 0")
    return (1.0 / baudrate) * bits_per_char * 3.5 * margin


def parse_hex_frame(text: str) -> bytes:
    """把 hex 文本转成 bytes：支持 `01-03-...`、`01 03 ...`、`0103...`、`0x01 0x03`。"""
    cleaned = text.strip()
    cleaned = cleaned.replace("0x", "").replace("0X", "")
    cleaned = re.sub(r"[\s\-_:,]+", "", cleaned)
    if not cleaned:
        raise ValueError("空 hex 文本")
    if len(cleaned) % 2 != 0:
        raise ValueError(f"hex 长度必须是偶数：{text!r}")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError(f"非法 hex 文本：{text!r}") from exc


def analyze_frame(raw: bytes) -> dict[str, Any]:
    """解析一帧 RTU 报文并按 sourceperl/modbus-serial-monitor 的口径给出 err 标签。"""
    info = parse_frame(raw)
    if info["error"] == "SHORT_FRAME":
        info["err"] = "SHORT_FRAME"
    elif not info["crc_ok"]:
        info["err"] = "BAD_CRC"
    elif info["is_exception"]:
        info["err"] = "EXCEPT_FRAME"
    elif info["error"]:
        info["err"] = info["error"]
    else:
        info["err"] = "NO"
    info["slave_hex"] = f"0x{raw[0]:02X}" if raw else ""
    return info


def to_csv_line(frame: dict[str, Any], date: str | None = None) -> str:
    """按 modbus-serial-monitor 的 CSV 行格式输出：DATE=..;ERR=..;FRAME=..;SLAVE=..;"""
    if "err" not in frame:
        frame = analyze_frame(bytes.fromhex(frame["raw_hex"].replace("-", "")))
    ts = date or datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
    slave = frame.get("slave")
    return (
        f"DATE={ts};ERR={frame.get('err', 'NO')};FRAME={frame.get('raw_hex', '')};"
        f"SLAVE={slave if slave is not None else 0};"
    )


# ---------------------------------------------------------------------------
# 日志行解析：兼容 sourceperl CSV / 本仓库 raw trace / 纯 hex 行
# ---------------------------------------------------------------------------
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?|\d{2}:\d{2}:\d{2}(?:\.\d+)?")
_DIR_RE = re.compile(r"\b(TX|RX)\b", re.IGNORECASE)
_HEX_SEP_RE = re.compile(r"(?:0[xX])?[0-9A-Fa-f]{2}(?:[\s\-_:,]+(?:0[xX])?[0-9A-Fa-f]{2})+")
_HEX_PLAIN_RE = re.compile(r"\b[0-9A-Fa-f]{8,}\b")


def parse_log_line(line: str) -> dict[str, Any] | None:
    """解析单行日志，返回 {ts, direction, raw(hex), source}；无法解析返回 None。"""
    text = line.strip()
    if not text:
        return None
    ts_match = _TS_RE.search(text)
    ts = ts_match.group(0) if ts_match else None
    dir_match = _DIR_RE.search(text)
    direction = dir_match.group(1).upper() if dir_match else None

    # 1) sourceperl CSV：DATE=..;ERR=..;FRAME=01-03-..;SLAVE=1;
    if "FRAME=" in text:
        fields = {}
        for part in text.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key.strip().upper()] = value.strip()
        frame_text = fields.get("FRAME", "")
        if not frame_text:
            return None
        raw_hex = parse_hex_frame(frame_text).hex("-").upper()
        return {"ts": fields.get("DATE") or ts, "direction": direction, "raw": raw_hex, "source": "csv"}

    # 2) 本仓库 trace 行：2026-.. | TX | 01-03-... | attempt=1
    if "|" in text:
        parts = [p.strip() for p in text.split("|")]
        for part in parts:
            if re.fullmatch(r"(?:0[xX])?[0-9A-Fa-f]{2}(?:[\s\-]+(?:0[xX])?[0-9A-Fa-f]{2})*", part):
                try:
                    raw_hex = parse_hex_frame(part).hex("-").upper()
                except ValueError:
                    continue
                return {"ts": ts, "direction": direction, "raw": raw_hex, "source": "trace"}
        return None  # trace 行没有 hex（如超时无响应），不要再去时间戳里捞片段

    # 3) 普通 hex 文本行（允许前面带时间戳 / 方向标记；先把时间戳去掉避免误匹配）
    search_text = _TS_RE.sub(" ", text)
    match = _HEX_SEP_RE.search(search_text)
    if match:
        candidate = match.group(0)
        if len(parse_hex_frame(candidate)) >= 2:
            return {"ts": ts, "direction": direction, "raw": parse_hex_frame(candidate).hex("-").upper(), "source": "hex"}
    plain = None
    for token in _HEX_PLAIN_RE.findall(search_text):
        if len(token) % 2 == 0:
            plain = token
            break
    if plain:
        raw_hex = parse_hex_frame(plain).hex("-").upper()
        return {"ts": ts, "direction": direction, "raw": raw_hex, "source": "hex"}
    return None


def analyze_log(text: str) -> dict[str, Any]:
    """解析整段日志文本，返回逐帧结果 + 统计汇总。"""
    frames: list[dict[str, Any]] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        parsed = parse_log_line(line)
        if not parsed:
            continue
        try:
            raw = bytes.fromhex(parsed["raw"].replace("-", ""))
        except ValueError:
            continue
        info = analyze_frame(raw)
        info.update(
            {
                "line_no": idx,
                "ts": parsed.get("ts"),
                "direction": parsed.get("direction") or "UNKNOWN",
                "source": parsed.get("source"),
            }
        )
        frames.append(info)
    return {"frames": frames, "summary": summarize(frames)}


def summarize(frames: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """统计：总数 / 正常 / 错误分类 / 功能码 / 从站 / 异常码 / 方向。"""
    frames = list(frames)
    error_counts = {label: 0 for label in ERROR_LABELS if label != "NO"}
    function_counts: dict[str, int] = {}
    slave_counts: dict[str, int] = {}
    exception_codes: dict[str, int] = {}
    direction_counts: dict[str, int] = {}
    ok = 0
    for info in frames:
        err = info.get("err", "NO")
        if err == "NO":
            ok += 1
        else:
            error_counts[err] = error_counts.get(err, 0) + 1
        fc = info.get("function")
        if fc is not None:
            key = f"0x{fc:02X} {FUNCTION_NAMES.get(fc, 'UNKNOWN')}"
            function_counts[key] = function_counts.get(key, 0) + 1
        slave = info.get("slave")
        if slave is not None:
            slave_counts[str(slave)] = slave_counts.get(str(slave), 0) + 1
        if info.get("is_exception"):
            code = info.get("exception_code")
            name = EXCEPTION_NAMES.get(code, "UNKNOWN") if code is not None else "UNKNOWN"
            key = f"0x{code:02X} {name}" if code is not None else "UNKNOWN"
            exception_codes[key] = exception_codes.get(key, 0) + 1
        direction = info.get("direction") or "UNKNOWN"
        direction_counts[direction] = direction_counts.get(direction, 0) + 1
    total = len(frames)
    errors = total - ok
    return {
        "total": total,
        "ok": ok,
        "errors": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "error_counts": error_counts,
        "exception_frames": sum(1 for f in frames if f.get("is_exception")),
        "exception_codes": exception_codes,
        "function_counts": function_counts,
        "slave_counts": slave_counts,
        "direction_counts": direction_counts,
    }


# ---------------------------------------------------------------------------
# 寄存器值解码（移植自 modbus-serial-monitor/scripts/conv-data-gui）
# ---------------------------------------------------------------------------
def _regs_bytes(registers: Iterable[int]) -> bytes:
    out = bytearray()
    for value in registers:
        out.extend(int(value).to_bytes(2, "big"))
    return bytes(out)


def registers_to_int32(registers: Iterable[int]) -> int:
    data = _regs_bytes(registers)
    if len(data) != 4:
        raise ValueError(f"LONG 需要 2 个寄存器（4 字节），收到 {len(data)} 字节")
    return struct.unpack("!i", data)[0]


def registers_to_uint32(registers: Iterable[int]) -> int:
    data = _regs_bytes(registers)
    if len(data) != 4:
        raise ValueError(f"UINT32 需要 2 个寄存器（4 字节），收到 {len(data)} 字节")
    return struct.unpack("!I", data)[0]


def registers_to_float32(registers: Iterable[int]) -> float:
    data = _regs_bytes(registers)
    if len(data) != 4:
        raise ValueError(f"SINGLE 需要 2 个寄存器（4 字节），收到 {len(data)} 字节")
    return struct.unpack("!f", data)[0]


def registers_to_double(registers: Iterable[int]) -> float:
    data = _regs_bytes(registers)
    if len(data) != 8:
        raise ValueError(f"DOUBLE 需要 4 个寄存器（8 字节），收到 {len(data)} 字节")
    return struct.unpack("!d", data)[0]


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------
def _field_summary(info: dict[str, Any]) -> str:
    if info.get("is_exception"):
        code = info.get("exception_code")
        name = info.get("exception_name") or EXCEPTION_NAMES.get(code, "UNKNOWN")
        return f"异常码 0x{code:02X} {name}" if code is not None else "异常响应"
    fields = info.get("fields") or {}
    parts: list[str] = []
    if "address" in fields:
        parts.append(f"addr={fields['address']}")
    if "quantity" in fields:
        parts.append(f"qty={fields['quantity']}")
    if "registers" in fields:
        regs = fields["registers"]
        parts.append(f"regs={regs[:8]}{'…' if len(regs) > 8 else ''}")
    if "bits" in fields:
        bits = fields["bits"]
        parts.append(f"bits={bits[:8]}{'…' if len(bits) > 8 else ''}")
    if "coil_value" in fields and fields["coil_value"] is not None:
        parts.append(f"coil={fields['coil_value']}")
    if "value" in fields:
        parts.append(f"value={fields['value']}")
    if "exception_code" in fields and not info.get("is_exception"):
        parts.append(f"payload[0]=0x{fields['exception_code']:02X}")
    if not parts and "payload_hex" in fields:
        parts.append(f"payload={fields['payload_hex']}")
    return " ".join(parts) if parts else "—"


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    return "\n".join(out)


def render_markdown(result: dict[str, Any], title: str = "串口报文自动分析报告") -> str:
    """把 analyze_log 的结果渲染成 Markdown 报告。"""
    summary = result.get("summary", {})
    frames = result.get("frames", [])
    lines = [f"# {title}", ""]
    lines.append(f"> 生成时间：{datetime.now().isoformat(timespec='seconds')}；口径：CRC16/MODBUS，"
                 f"错误分类沿用 sourceperl/modbus-serial-monitor（NO / SHORT_FRAME / BAD_CRC / EXCEPT_FRAME）。")
    lines += ["", "## 1. 概览", ""]
    lines.append(
        _md_table(
            ["总帧数", "正常帧", "错误帧", "异常响应帧", "错误率"],
            [[summary.get("total", 0), summary.get("ok", 0), summary.get("errors", 0),
              summary.get("exception_frames", 0), f"{summary.get('error_rate', 0) * 100:.1f}%"]],
        )
    )
    lines += ["", "## 2. 错误分类统计", ""]
    error_rows = [[k, v] for k, v in sorted((summary.get("error_counts") or {}).items()) if v]
    lines.append(_md_table(["错误分类", "帧数"], error_rows) if error_rows else "无错误帧。")

    lines += ["", "## 3. 功能码分布", ""]
    fc_rows = [[k, v] for k, v in sorted((summary.get("function_counts") or {}).items())]
    lines.append(_md_table(["功能码", "帧数"], fc_rows) if fc_rows else "无数据。")

    lines += ["", "## 4. 异常码分布", ""]
    ex_rows = [[k, v] for k, v in sorted((summary.get("exception_codes") or {}).items())]
    lines.append(_md_table(["异常码", "帧数"], ex_rows) if ex_rows else "无异常响应帧。")

    lines += ["", "## 5. 帧明细", ""]
    detail_rows = []
    for idx, info in enumerate(frames, start=1):
        detail_rows.append(
            [
                idx,
                info.get("line_no", ""),
                info.get("direction", ""),
                info.get("raw_hex", ""),
                info.get("slave", ""),
                f"0x{info['function']:02X}" if info.get("function") is not None else "",
                info.get("function_name", ""),
                info.get("frame_type", ""),
                info.get("err", ""),
                _field_summary(info),
            ]
        )
    detail_headers = ["#", "行号", "方向", "原始帧(hex)", "从站", "功能码", "功能名", "帧类型", "判定", "字段摘要"]
    if detail_rows:
        lines.append(_md_table(detail_headers, detail_rows))
    else:
        lines.append("日志中没有可解析的帧。")

    anomalies = [f for f in frames if f.get("err") != "NO"]
    lines += ["", "## 6. 异常帧列表", ""]
    if anomalies:
        for info in anomalies:
            lines.append(
                f"- 行 {info.get('line_no')} [{info.get('err')}] `{info.get('raw_hex')}`"
                f"（从站 {info.get('slave')}，功能码 {info.get('function_name') or '未知'}，{_field_summary(info)}）"
            )
    else:
        lines.append("无异常帧。")
    lines.append("")
    return "\n".join(lines)


def analyze_file(path: str | Path) -> dict[str, Any]:
    return analyze_log(Path(path).read_text(encoding="utf-8", errors="ignore"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="串口报文自动分析（Modbus RTU 日志 / hex）")
    parser.add_argument("logfile", nargs="?", help="日志文件路径（CSV / trace / 纯 hex 行）")
    parser.add_argument("-e", "--hex", help="直接分析一帧 hex，例如 01-03-00-00-00-04-44-09")
    parser.add_argument("-o", "--out", help="Markdown 报告输出路径")
    args = parser.parse_args(argv)
    if args.hex:
        info = analyze_frame(parse_hex_frame(args.hex))
        print(f"ERR={info['err']} SLAVE={info['slave']} FUNC={info['function_name']} {_field_summary(info)}")
        return 0 if info["err"] == "NO" else 1
    if not args.logfile:
        parser.print_help()
        return 2
    result = analyze_file(args.logfile)
    report = render_markdown(result)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"报告已写入 {out}")
    else:
        print(report)
    summary = result["summary"]
    print(
        f"共 {summary['total']} 帧，正常 {summary['ok']}，错误 {summary['errors']}，"
        f"异常响应 {summary['exception_frames']}，错误率 {summary['error_rate'] * 100:.1f}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())