# Excel 导出（亮点①）：用例集 → .xlsx
import io, json
from openpyxl import Workbook


def to_xlsx(cases: list, api_info: str = "") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "测试用例"
    ws.append(["用例ID", "标题", "类别", "优先级", "前置条件/接口", "操作步骤", "期望结果", "断言", "设计思路"])
    for i, c in enumerate(cases, 1):
        a = c.get("assertion", {}) or {}
        ws.append([
            c.get("id", f"TC{i:03d}"), c.get("title", ""), c.get("category", ""),
            c.get("priority", ""), api_info, c.get("steps", ""), c.get("expected", ""),
            f"{a.get('type', '')}: {a.get('expected', '')}", c.get("rationale", ""),
        ])
    # 列宽
    for col, w in zip("ABCDEFGHI", [8, 26, 12, 8, 24, 36, 30, 18, 34]):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
