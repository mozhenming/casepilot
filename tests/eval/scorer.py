"""scorer：结构分（确定性规则）+ 要点分（Llm-as-judge）。

改进了 v1 的判分方式：
- 结构分不再是「100-25n」这种伪度量，而是 4 个可核对的布尔项；
- judge 走简答式 prompt + 宽松正则（全角/半角冒号、中文数字），单次失败重试一次。
"""
from __future__ import annotations

import json
import re

from app import llm

STRUCT_ITEMS = ("有设计思路", "用例数>=5", "断言具体", "rationale完整")


def struct_check(data: dict) -> dict:
    cases = data.get("cases") or []
    asserts_ok = 0
    rationale_ok = 0
    for c in cases:
        a = c.get("assertions") or []
        if a and any(x.get("type") == "status" for x in a):
            asserts_ok += 1
        if str(c.get("rationale") or "").strip():
            rationale_ok += 1
    items = {
        "有设计思路": bool(str(data.get("design_notes") or "").strip()),
        "用例数>=5": len(cases) >= 5,
        "断言具体": bool(cases) and asserts_ok >= max(1, int(len(cases) * 0.8)),
        "rationale完整": bool(cases) and rationale_ok >= max(1, int(len(cases) * 0.8)),
    }
    return {"items": items, "score": sum(1 for v in items.values() if v), "max": len(STRUCT_ITEMS)}


_CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4}


def _parse_score(txt: str) -> int:
    m = re.search(r"得分\s*[:：]\s*([0-4一二三四零两])", txt or "")
    if not m:
        m = re.search(r"([0-4])\s*/\s*4", txt or "")
    if not m:
        return -1
    v = m.group(1)
    return _CN.get(v, -1) if not v.isdigit() else int(v)


def judge(cases: list, points: list[str]) -> dict:
    """返回 {score, attempts, ok}；解析失败返回 score=-1。"""
    brief = [{"title": c.get("title"), "category": c.get("category"),
              "assertions": c.get("assertions"), "expected": c.get("expected_text")} for c in cases[:12]]
    prompt = (f"判断这组测试用例是否覆盖以下 4 个质量要点：{points}。\n"
              f"逐项只答「命中」或「未命中」，最后一行输出『得分:N』（N=命中数 0-4，用阿拉伯数字）。\n"
              f"用例：{json.dumps(brief, ensure_ascii=False)[:1800]}")
    last = ""
    for attempt in range(2):
        try:
            txt, _meta = llm.chat("你是严格的测试用例评审员，只输出结论。", prompt,
                                  max_tokens=600, json_mode=False, temperature=0)
            last = txt if isinstance(txt, str) else str(txt)
        except llm.LLMError as e:
            last = f"judge 调用失败：{e}"
            continue
        score = _parse_score(last)
        if score >= 0:
            return {"score": score, "attempts": attempt + 1, "ok": True}
    return {"score": -1, "attempts": 2, "ok": False, "raw": last[:300]}
