"""Modbus RTU 协议测试演示（无硬件：虚拟串口回环 + 虚拟从站）。

跑法（仓库根目录）：
    python scripts/modbus_rtu_demo.py

产物（runs/modbus_rtu/）：
    raw_trace.json / raw_trace.txt        原始收发 hex 日志（含统计）
    fuzz_cases.json / fuzz_results.json   异常用例与执行结果
    demo_result.json                      功能/异常/超时用例结果
    串口报文分析报告.md                    日志自动解析 + 异常归类报告
    ModbusRTU协议测试报告.md               总报告（含来源仓库/许可证/commit）
退出码：0 全部通过；1 有失败项。
"""
from __future__ import annotations

import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import modbus_rtu as mrtu  # noqa: E402
from app import protocol_fuzz as pf  # noqa: E402
from app import serial_analyzer as sa  # noqa: E402
from app.modbus_sim import VirtualModbusSlave, VirtualSerialPair  # noqa: E402

OUT = ROOT / "runs" / "modbus_rtu"

SOURCES = [
    {
        "repo": "pyhys/minimalmodbus",
        "url": "https://github.com/pyhys/minimalmodbus",
        "license": "Apache-2.0",
        "commit": "785262db5f582f5262ddbe67afa9a192208558fc",
        "used_for": "CRC16 / 请求构造 / 响应校验 / 异常类型（app/modbus_rtu.py）",
    },
    {
        "repo": "sourceperl/modbus-serial-monitor",
        "url": "https://github.com/sourceperl/modbus-serial-monitor",
        "license": "MIT",
        "commit": "c340b76067da1d2b77acba7c26ee3ea860a547ab",
        "used_for": "帧 CRC / 错误分类 / 静默间隔 / CSV 行 / 寄存器解码（app/serial_analyzer.py）",
    },
    {
        "repo": "ridpath/ics-scada-fuzzer",
        "url": "https://github.com/ridpath/ics-scada-fuzzer",
        "license": "MIT",
        "commit": "09c328fb773a5e5f12e9f6e489a31913cea7f255",
        "used_for": "变异策略 / 非法功能码字典 / 功能码矩阵（app/protocol_fuzz.py）",
    },
]


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    return "\n".join(lines)


def _run_functional() -> list[dict[str, Any]]:
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.05, retries=1)
    results: list[dict[str, Any]] = []

    def check(name: str, layer: str, expected: str, fn: Callable[[], Any]) -> None:
        try:
            actual = fn()
            ok = actual is True
            actual_text = "符合预期" if ok else str(actual)
        except Exception as exc:  # noqa: BLE001
            ok = False
            actual_text = f"异常：{type(exc).__name__}: {exc}"
        results.append({"name": name, "layer": layer, "expected": expected, "actual": actual_text, "ok": ok})

    try:
        check("FC03 读保持寄存器 0..3", "正常读写", "返回 [100, 200, 300, 400]",
              lambda: client.read_holding_registers(0, 4) == [100, 200, 300, 400])
        check("FC04 读输入寄存器 0..1", "正常读写", "返回 [1000, 1001]",
              lambda: client.read_input_registers(0, 2) == [1000, 1001])
        check("FC01 读线圈 0..3", "正常读写", "返回 [True, False, True, False]",
              lambda: client.read_coils(0, 4) == [True, False, True, False])
        check("FC02 读离散输入 0..3", "正常读写", "返回 [True, False, False, True]",
              lambda: client.read_discrete_inputs(0, 4) == [True, False, False, True])

        def write_single_register() -> bool:
            client.write_single_register(2, 999)
            return client.read_holding_registers(2, 1) == [999] and slave.holding[2] == 999

        check("FC06 写单寄存器 2=999 并读回", "正常读写", "写入成功且读回 999、从站内存已更新", write_single_register)

        def write_multi_register() -> bool:
            client.write_multiple_registers(4, [1111, 2222, 3333])
            return client.read_holding_registers(4, 3) == [1111, 2222, 3333]

        check("FC16 写多寄存器 4..6", "正常读写", "写入 [1111, 2222, 3333] 并读回一致", write_multi_register)

        def write_single_coil() -> bool:
            client.write_single_coil(1, True)
            return client.read_coils(1, 1) == [True]

        check("FC05 写单线圈 1=ON 并读回", "正常读写", "线圈 1 变为 True", write_single_coil)

        def write_multi_coils() -> bool:
            client.write_multiple_coils(4, [True, True, False, True])
            return client.read_coils(4, 4) == [True, True, False, True]

        check("FC15 写多线圈 4..7", "正常读写", "写入 [True, True, False, True] 并读回一致", write_multi_coils)
        check("边界：FC03 一次读 125 个寄存器（上限）", "边界值", "返回 125 个值且首尾正确",
              lambda: (lambda r: len(r) == 125 and r[0] == 100 and r[3] == 400)(client.read_holding_registers(0, 125)))
        check("边界：FC01 一次读 2000 个线圈（上限）", "边界值", "返回 2000 个位且边界位正确",
              lambda: (lambda b: len(b) == 2000 and b[0] is True and b[6] is False and b[7] is True)(client.read_coils(0, 2000)))

        def illegal_address() -> Any:
            try:
                client.read_holding_registers(0xFFFF, 1)
                return False
            except mrtu.SlaveReportedException as exc:
                return exc.exceptioncode == 2 and exc.functioncode == 3

        check("异常：读 0xFFFF 越界地址返回 0x02", "协议异常", "抛 SlaveReportedException，异常码 0x02",
              illegal_address)

        def protected_register() -> Any:
            try:
                client.write_single_register(15, 1)
                return False
            except mrtu.SlaveReportedException as exc:
                return exc.exceptioncode == 2 and slave.holding[15] == 1600

        check("异常：写保护寄存器 15 返回 0x02", "协议异常", "抛 SlaveReportedException，异常码 0x02，值未被改写",
              protected_register)

        # 原始异常帧：FC03 数量 0 → 异常码 0x03
        raw = client.send_raw(mrtu.append_crc(bytes([1, 3, 0, 0, 0, 0])))
        info = mrtu.parse_frame(raw)
        results.append({
            "name": "异常：FC03 数量 0 返回 0x03",
            "layer": "协议异常",
            "expected": "异常响应，异常码 0x03",
            "actual": f"异常码 0x{info['exception_code']:02X} {info['exception_name']}" if info["is_exception"] else info["raw_hex"],
            "ok": bool(info["is_exception"] and info["exception_code"] == 3),
        })
    finally:
        stats = dict(client.stats)
        raw_log = list(client.raw_log)
        client.close()
        slave.stop()
        pair.close()

    # 超时重试用例：静默从站
    tpair = VirtualSerialPair()
    tsilent = VirtualModbusSlave(tpair.slave, slave_id=1, silent=True).start()
    tclient = mrtu.ModbusRTUClient(tpair.master, slave=1, timeout=0.03, retries=1)
    t0 = time.perf_counter()
    timeout_ok = False
    timeout_actual = ""
    try:
        try:
            tclient.read_holding_registers(0, 1)
            timeout_actual = "未超时（意外收到响应）"
        except mrtu.NoResponseError as exc:
            timeout_ok = (tclient.stats["requests"] == 2 and tclient.stats["retries"] == 1
                          and tclient.stats["timeouts"] == 2)
            timeout_actual = (f"抛 NoResponseError：{exc}；stats requests={tclient.stats['requests']} "
                              f"retries={tclient.stats['retries']} timeouts={tclient.stats['timeouts']}")
    finally:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        tclient.close()
        tsilent.stop()
        tpair.close()
    results.append({
        "name": "超时：静默从站超时重试（retries=1）",
        "layer": "超时重连",
        "expected": "抛 NoResponseError，请求 2 次（1 次重试），超时计数 2",
        "actual": timeout_actual,
        "ok": timeout_ok,
    })
    return results, stats, raw_log, {"elapsed_ms": elapsed_ms}


def _run_fuzz() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    cases = pf.generate_abnormal_cases()
    pair = VirtualSerialPair()
    slave = VirtualModbusSlave(pair.slave, slave_id=1).start()
    client = mrtu.ModbusRTUClient(pair.master, slave=1, timeout=0.04, retries=0)
    results: list[dict[str, Any]] = []
    try:
        for case in cases:
            if case["expect"] == "timeout":
                continue  # 单独的静默从站用例在下面跑
            results.append(pf.run_case(client, case))
        # 确认异常帧打完，从站还能正常服务
        alive = client.read_holding_registers(0, 2) == [100, 200]
        counters = dict(slave.counters)
        fuzz_log = list(client.raw_log)
        fuzz_stats = dict(client.stats)
    finally:
        client.close()
        slave.stop()
        pair.close()

    pair2 = VirtualSerialPair()
    silent = VirtualModbusSlave(pair2.slave, slave_id=1, silent=True).start()
    client2 = mrtu.ModbusRTUClient(pair2.master, slave=1, timeout=0.03, retries=0)
    try:
        timeout_case = next(c for c in cases if c["expect"] == "timeout")
        timeout_result = pf.run_case(client2, timeout_case)
        results.append(timeout_result)
        fuzz_log += list(client2.raw_log)
        for k, v in client2.stats.items():
            fuzz_stats[k] = fuzz_stats.get(k, 0) + v
    finally:
        client2.close()
        silent.stop()
        pair2.close()

    results[0]["slave_alive_after_fuzz"] = alive
    results[0]["slave_counters"] = counters
    return cases, results, fuzz_log, fuzz_stats


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    started = datetime.now()
    functional, stats, raw_log, timeout_meta = _run_functional()
    cases, fuzz_results, fuzz_log, fuzz_stats = _run_fuzz()

    # 合并功能阶段 + 异常用例阶段的原始收发，按时间排序；统计分别保留
    combined_log = sorted(raw_log + fuzz_log, key=lambda e: e["ts"])
    combined_stats = {k: stats.get(k, 0) + fuzz_stats.get(k, 0) for k in sorted(set(stats) | set(fuzz_stats))}
    trace_txt = OUT / "raw_trace.txt"
    trace_txt.write_text(
        "\n".join(f"{e['ts']} | {e['direction']} | {e['hex']} | attempt={e['attempt']}" for e in combined_log) + "\n",
        encoding="utf-8",
    )
    trace_json = OUT / "raw_trace.json"
    trace_json.write_text(
        json.dumps({"stats": {"functional": stats, "fuzz": fuzz_stats, "combined": combined_stats},
                    "log": combined_log}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (OUT / "fuzz_cases.json").write_text(
        json.dumps([{k: v for k, v in c.items() if k != "frame"} for c in cases], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (OUT / "fuzz_results.json").write_text(json.dumps(fuzz_results, ensure_ascii=False, indent=2), encoding="utf-8")

    analysis = sa.analyze_log(trace_txt.read_text(encoding="utf-8"))
    analyzer_md = sa.render_markdown(analysis, title="Modbus RTU 串口报文自动分析报告（虚拟串口回环）")
    analyzer_path = OUT / "串口报文分析报告.md"
    analyzer_path.write_text(analyzer_md, encoding="utf-8")

    func_passed = sum(1 for r in functional if r["ok"])
    fuzz_matched = sum(1 for r in fuzz_results if r["matched"])
    summary = analysis["summary"]
    slave_counters = fuzz_results[0].get("slave_counters", {})
    slave_alive = bool(fuzz_results[0].get("slave_alive_after_fuzz"))

    result = {
        "generated_at": started.isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sources": SOURCES,
        "functional": functional,
        "functional_passed": func_passed,
        "functional_total": len(functional),
        "fuzz_total": len(fuzz_results),
        "fuzz_matched": fuzz_matched,
        "slave_alive_after_fuzz": slave_alive,
        "slave_counters": slave_counters,
        "analyzer_summary": summary,
        "client_stats": {"functional": stats, "fuzz": fuzz_stats, "combined": combined_stats},
        "timeout_meta": timeout_meta,
    }
    (OUT / "demo_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------- 总报告 ----------------
    lines = [
        "# CasePilot 嵌入式协议测试报告：Modbus RTU 执行器 / 串口报文分析 / 异常用例",
        "",
        f"> 生成时间：{started.isoformat(timespec='seconds')}｜运行环境：Python {platform.python_version()}，"
        "虚拟串口回环（VirtualSerialPair）+ 虚拟从站（VirtualModbusSlave），**无硬件**。",
        "",
        "## 1. 开源移植来源（GitHub）",
        "",
        _md_table(
            ["仓库", "许可证", "commit", "移植到 CasePilot 的内容"],
            [[f"[{s['repo']}]({s['url']})（记录于 {started.date()}）", s["license"], s["commit"][:12], s["used_for"]] for s in SOURCES],
        ),
        "",
        "## 2. 功能 / 边界 / 异常 / 超时用例",
        "",
        f"**{func_passed}/{len(functional)} 通过**。",
        "",
        _md_table(
            ["用例", "层级", "预期", "实际", "结果"],
            [[r["name"], r["layer"], r["expected"], r["actual"], "PASS" if r["ok"] else "FAIL"] for r in functional],
        ),
        "",
        "## 3. 异常帧用例（protocol_fuzz）",
        "",
        f"共生成 **{len(fuzz_results)}** 条，符合预期 **{fuzz_matched}/{len(fuzz_results)}**；"
        f"异常帧打完后从站仍能正常响应：**{'是' if slave_alive else '否'}**。",
        "",
        "### 3.1 分层覆盖",
        "",
    ]
    layer_counts: dict[str, dict[str, int]] = {}
    for r in fuzz_results:
        slot = layer_counts.setdefault(r["layer"], {"total": 0, "matched": 0})
        slot["total"] += 1
        slot["matched"] += 1 if r["matched"] else 0
    lines.append(_md_table(["层级", "用例数", "符合预期"], [[k, v["total"], v["matched"]] for k, v in layer_counts.items()]))
    lines += ["", "### 3.2 逐条结果", ""]
    lines.append(_md_table(
        ["用例", "层级", "预期", "实际结果", "耗时(ms)", "结果"],
        [[r["name"], r["layer"], r["expect_label"], r["outcome_label"], r["elapsed_ms"], "PASS" if r["matched"] else "FAIL"]
         for r in fuzz_results],
    ))
    lines += [
        "",
        "### 3.3 虚拟从站计数",
        "",
        _md_table(["计数项", "数值"], [[k, v] for k, v in slave_counters.items()]),
        "",
        "## 4. 串口报文自动分析（raw_trace.txt）",
        "",
        f"解析帧总数 **{summary['total']}**，正常 {summary['ok']}，错误 {summary['errors']}，"
        f"异常响应帧 {summary['exception_frames']}，错误率 {summary['error_rate'] * 100:.1f}%。",
        "",
        _md_table(["错误分类", "帧数"], [[k, v] for k, v in summary["error_counts"].items() if v] or [["无", 0]]),
        "",
        "功能码分布：" + "；".join(f"{k} × {v}" for k, v in summary["function_counts"].items()),
        "",
        "异常码分布：" + ("；".join(f"{k} × {v}" for k, v in summary["exception_codes"].items()) or "无"),
        "",
        "## 5. 原始收发与统计",
        "",
        _md_table(
            ["requests", "retries", "timeouts", "crc_errors", "exception_responses", "tx_bytes", "rx_bytes"],
            [[combined_stats["requests"], combined_stats.get("retries", 0), combined_stats.get("timeouts", 0),
              combined_stats.get("crc_errors", 0), combined_stats.get("exception_responses", 0),
              combined_stats["tx_bytes"], combined_stats["rx_bytes"]]],
        ),
        "",
        "分段统计（供核对）：",
        "",
        _md_table(
            ["阶段", "requests", "retries", "timeouts", "tx_bytes", "rx_bytes"],
            [["功能/边界/异常/超时用例", stats["requests"], stats.get("retries", 0), stats.get("timeouts", 0),
              stats["tx_bytes"], stats["rx_bytes"]],
             ["异常帧用例", fuzz_stats["requests"], fuzz_stats.get("retries", 0), fuzz_stats.get("timeouts", 0),
              fuzz_stats["tx_bytes"], fuzz_stats["rx_bytes"]]],
        ),
        "",
        f"超时用例耗时：{timeout_meta['elapsed_ms']} ms。",
        "",
        "## 6. 产物",
        "",
        "- `runs/modbus_rtu/raw_trace.txt` / `raw_trace.json`：原始收发 hex 日志（TX/RX/attempt）",
        "- `runs/modbus_rtu/fuzz_cases.json` / `fuzz_results.json`：异常用例与判定",
        "- `runs/modbus_rtu/demo_result.json`：功能 / 异常 / 超时用例结果与统计",
        "- `runs/modbus_rtu/串口报文分析报告.md`：日志自动解析报告",
        "- `runs/modbus_rtu/ModbusRTU协议测试报告.md`：本报告",
        "",
    ]
    report_path = OUT / "ModbusRTU协议测试报告.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    print("=== Modbus RTU 无硬件回环测试 ===")
    print(f"功能/边界/异常/超时用例: {func_passed}/{len(functional)} 通过")
    print(f"异常帧用例: {fuzz_matched}/{len(fuzz_results)} 符合预期（含超时静默用例）")
    print(f"从站计数: {slave_counters}")
    print(f"从站异常帧后仍存活: {slave_alive}")
    print(f"串口日志分析: 共 {summary['total']} 帧，正常 {summary['ok']}，错误 {summary['errors']}，"
          f"异常响应 {summary['exception_frames']}，错误率 {summary['error_rate'] * 100:.1f}%")
    print(f"客户端统计: {combined_stats}")
    print(f"报告: {report_path}")
    print(f"分析: {analyzer_path}")

    all_ok = func_passed == len(functional) and fuzz_matched == len(fuzz_results) and slave_alive
    print("ALL OK" if all_ok else "SOME FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())