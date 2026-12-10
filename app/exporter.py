"""一份用例，四种产物：
1) Excel（给评审/评审人看的手工用例表）
2) Markdown（贴进飞书文档/README）
3) pytest（接口自动化脚本，见 codegen.py）
4) Playwright（界面自动化脚本骨架，见 codegen.py）

v1 只有 Excel 一种导出，且列是「步骤/断言/设计思路」的技术视角；这里的 Excel 是
测试团队真正在用的手工用例格式（前置条件、测试步骤、预期结果分离）。
"""
from __future__ import annotations

import io
import json

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADERS = ["用例编号", "所属模块", "用例标题", "优先级", "设计方法", "前置条件", "测试步骤", "预期结果", "测试数据/断言", "设计理由"]
WIDTHS = [11, 12, 30, 7, 12, 26, 46, 30, 34, 40]
PRIO_FILL = {"P0": "FEE2E2", "P1": "FEF3C7", "P2": "E0F2FE"}


def _module(case: dict) -> str:
    req = case.get("request") or {}
    path = str(req.get("path") or "")
    seg = [s for s in path.split("?")[0].split("/") if s and not s.startswith("{")]
    return "/" + seg[0] if seg else ("界面" if case.get("kind") == "ui" else "接口")


def _data_cell(case: dict) -> str:
    if case.get("kind") == "ui":
        return " → ".join(f"{s['action']}:{s.get('target') or s.get('url') or ''}" for s in case.get("ui_steps") or [])[:300]
    parts = []
    req = case.get("request") or {}
    if req.get("query"):
        parts.append("query=" + json.dumps(req["query"], ensure_ascii=False))
    if req.get("body") not in (None, {}, ""):
        parts.append("body=" + json.dumps(req["body"], ensure_ascii=False)[:160])
    asserts = "；".join(
        f"{a.get('type')}({a.get('path') or a.get('name') or ''}) {a.get('op', '')} {a.get('value', a.get('fields', ''))}".strip()
        for a in case.get("assertions") or [])
    if asserts:
        parts.append("断言：" + asserts)
    return "\n".join(parts)[:400]


def to_xlsx(cases: list, title: str = "CasePilot 测试用例") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "测试用例"
    thin = Side(style="thin", color="D5DBE3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))
    tcell = ws.cell(row=1, column=1, value=title)
    tcell.font = Font(size=14, bold=True, color="1E293B")
    tcell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 30

    for c, h in enumerate(HEADERS, 1):
        cell = ws.cell(row=2, column=c, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor="1E3A8A")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[get_column_letter(c)].width = WIDTHS[c - 1]
    ws.row_dimensions[2].height = 24

    for r, case in enumerate(cases, 3):
        steps = case.get("manual_steps") or []
        row = [
            case.get("id", ""), _module(case), case.get("title", ""), case.get("priority", ""),
            case.get("design_method", ""), case.get("preconditions", "") or "无",
            "\n".join(steps), case.get("expected_text", ""), _data_cell(case), case.get("rationale", ""),
        ]
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=c, value=str(v))
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = border
            cell.font = Font(size=10)
        pcell = ws.cell(row=r, column=4)
        pcell.fill = PatternFill("solid", fgColor=PRIO_FILL.get(case.get("priority", ""), "FFFFFF"))
        pcell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[r].height = max(30, 15 * max(len(steps), 1))
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(HEADERS))}{2 + len(cases)}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_markdown(cases: list, title: str = "CasePilot 测试用例") -> str:
    lines = [f"# {title}", "", f"> 共 {len(cases)} 条 · 由 CasePilot 生成，含人工可读步骤与可执行断言", ""]
    for case in cases:
        lines.append(f"## {case['id']} {case['title']}")
        lines.append("")
        lines.append(f"- 优先级：**{case.get('priority')}** ｜ 分类：{case.get('category')} ｜ 设计方法：{case.get('design_method')}")
        if case.get("preconditions"):
            lines.append(f"- 前置条件：{case['preconditions']}")
        lines.append("")
        lines.append("**步骤**")
        lines += [str(s) for s in case.get("manual_steps") or []]
        lines.append("")
        lines.append(f"**预期**：{case.get('expected_text', '')}")
        if case.get("kind") == "api":
            req = case.get("request") or {}
            lines.append("")
            lines.append(f"**请求**：`{req.get('method')} {req.get('path')}`")
            if req.get("body") not in (None, {}, ""):
                lines.append("")
                lines.append("```json")
                lines.append(json.dumps(req["body"], ensure_ascii=False, indent=2)[:600])
                lines.append("```")
            lines.append("")
            lines.append("**断言**：" + "；".join(
                f"{a.get('type')} {a.get('path', '')} {a.get('op', '')} {a.get('value', a.get('fields', ''))}".strip()
                for a in case.get("assertions") or []))
        else:
            lines.append("")
            lines.append("**UI 步骤**：" + " → ".join(
                f"{s['action']}({s.get('target') or s.get('url') or ''}"
                f"{'=' + str(s['value']) if s.get('value') not in (None, '') else ''})"
                for s in case.get("ui_steps") or []))
        if case.get("rationale"):
            lines += ["", f"> 设计理由：{case['rationale']}"]
        lines.append("")
    return "\n".join(lines)
