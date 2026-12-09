# 用例自检（亮点⑥）：覆盖率检查 + 补漏建议
from collections import Counter

COVER_DIMS = ["等价类-有效", "等价类-无效", "边界值", "异常", "安全"]


def check_suite(cases: list) -> dict:
    """检查用例集的覆盖完备性，返回 {score, coverage, issues, suggestions}。"""
    cats = Counter(c.get("category", "") for c in cases)
    issues, suggestions = [], []

    # 1) 类别覆盖
    missing = [d for d in COVER_DIMS if cats.get(d, 0) == 0]
    if missing:
        issues.append(f"缺类别覆盖：{', '.join(missing)}")
        suggestions.append(f"补充 {', '.join(missing)} 场景各 1-2 条")

    # 2) 优先级分布
    prios = Counter(c.get("priority", "") for c in cases)
    if prios.get("P0", 0) == 0:
        issues.append("无 P0 用例（核心主流程缺失风险）")
        suggestions.append("给主流程加 P0 用例")

    # 3) 断言有效性
    weak = [c.get("title", "") for c in cases if not (c.get("assertion") or {}).get("type")]
    if weak:
        issues.append(f"{len(weak)} 条用例断言缺失或不具体")
        suggestions.append("给断言缺失的用例补 status/body 断言")

    # 4) 边界深度（边界值占比）
    n = len(cases)
    boundary_rate = cats.get("边界值", 0) / n if n else 0
    if boundary_rate < 0.15:
        issues.append(f"边界值占比偏低（{boundary_rate:.0%}）")
        suggestions.append("对数值/长度参数补 min-1/min/max/max+1 边界用例")

    score = max(0, 100 - 25 * len(issues))
    return {
        "score": score,
        "coverage": {d: cats.get(d, 0) for d in COVER_DIMS},
        "issues": issues or ["覆盖完备，未发现问题"],
        "suggestions": suggestions or ["无需补充"],
    }
