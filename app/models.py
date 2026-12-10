"""统一用例模型（v2 的核心变化）。

一条用例同时承载两种读者：
  · 人：preconditions / manual_steps / expected_text（能直接进 Excel、给评审看）
  · 机器：request / assertions / ui_steps（能被执行引擎直接跑，不靠正则猜）
v1 把两者混在自然语言 steps 里，执行层只能用正则抠 URL —— 这里是根治点。
"""
from __future__ import annotations

from typing import Any

PRIORITIES = ("P0", "P1", "P2")
DESIGN_METHODS = ("等价类划分", "边界值分析", "场景法", "错误推测", "因果图", "状态迁移", "契约校验", "安全校验")

ASSERT_TYPES = {
    "status", "jsonpath", "header", "body_contains", "body_regex", "latency", "schema", "json_equals",
}
UI_ACTIONS = {"goto", "fill", "click", "press", "select", "hover", "expect_text", "expect_url",
              "expect_visible", "wait", "scroll", "screenshot"}


def _as_list(v: Any) -> list:
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    return [v]


def norm_assertion(raw: Any) -> dict | None:
    if isinstance(raw, str):
        raw = {"type": "status", "value": raw}
    if not isinstance(raw, dict):
        return None
    t = str(raw.get("type", "")).strip().lower()
    alias = {"status_code": "status", "code": "status", "json": "jsonpath", "json_field": "jsonpath",
             "contains": "body_contains", "text": "body_contains", "regex": "body_regex",
             "response_time": "latency", "time": "latency"}
    t = alias.get(t, t)
    if t not in ASSERT_TYPES:
        return None
    a = {"type": t}
    for k in ("path", "name", "op", "value", "fields"):
        if k in raw and raw[k] not in (None, ""):
            a[k] = raw[k]
    # 断言分层：模型给的 level/why 必须保留（B2）；缺省由执行侧 infer_level 兜底并标记来源
    lv = _to_num(raw.get("level"))
    if isinstance(lv, int) and 1 <= lv <= 5:
        a["level"] = lv
        a["level_source"] = "model"
    why = str(raw.get("why") or "").strip()
    if why:
        a["why"] = why[:60]
    if t == "status":
        a.setdefault("op", "eq")
        a["value"] = _to_num(a.get("value", 200))
    elif t == "latency":
        a.setdefault("op", "lt")
        a["value"] = _to_num(a.get("value", 800))
    elif t == "jsonpath":
        a.setdefault("op", "exists" if "value" not in a else "eq")
    elif t == "header":
        a.setdefault("op", "exists" if "value" not in a else "contains")
    elif t == "schema":
        a["fields"] = _as_list(a.get("fields"))
    else:
        a.setdefault("op", "contains" if t in ("body_contains", "body_regex") else "eq")
    return a


def _to_num(v: Any) -> Any:
    try:
        f = float(str(v).split()[0])
        return int(f) if f.is_integer() else f
    except Exception:
        return v


def norm_request(raw: Any, fallback_url: str = "") -> dict:
    raw = raw if isinstance(raw, dict) else {}
    method = str(raw.get("method", "GET")).upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        method = "GET"
    path = str(raw.get("path") or raw.get("url") or fallback_url or "/")
    req = {
        "method": method,
        "path": path,
        "headers": raw.get("headers") if isinstance(raw.get("headers"), dict) else {},
        "query": raw.get("query") if isinstance(raw.get("query"), dict) else {},
        "body": raw.get("body"),
        "form": raw.get("form") if isinstance(raw.get("form"), dict) else {},
    }
    if isinstance(req["body"], str):
        try:
            import json as _json
            req["body"] = _json.loads(req["body"])
        except Exception:
            pass
    return req


def norm_ui_step(raw: Any) -> dict | None:
    if isinstance(raw, str):
        return {"action": "expect_text", "target": "页面", "value": raw}
    if not isinstance(raw, dict):
        return None
    action = str(raw.get("action", "")).strip().lower()
    alias = {"type": "fill", "input": "fill", "navigate": "goto", "open": "goto", "assert_text": "expect_text",
             "assert": "expect_text", "check_text": "expect_text", "assert_url": "expect_url",
             "expect": "expect_text", "wait_for": "wait", "select_option": "select"}
    action = alias.get(action, action)
    if action not in UI_ACTIONS:
        return None
    step = {"action": action, "target": str(raw.get("target") or raw.get("selector") or "").strip()}
    for k in ("value", "selector", "url", "timeout"):
        if raw.get(k) not in (None, ""):
            step[k] = raw[k]
    if action in ("click", "fill", "press", "select", "hover", "expect_visible") and not step["target"] and not step.get("selector"):
        return None
    return step


def norm_api_case(raw: dict, idx: int, base_url: str = "") -> dict:
    req = norm_request(raw.get("request"), fallback_url=base_url)
    asserts = [a for a in (norm_assertion(x) for x in _as_list(raw.get("assertions"))) if a]
    if not asserts:
        asserts = [{"type": "status", "op": "eq", "value": 200}]
    steps = _as_list(raw.get("manual_steps")) or [f"{req['method']} {req['path']}"]
    case = {
        "id": str(raw.get("id") or f"API-{idx:03d}"),
        "kind": "api",
        "title": str(raw.get("title") or f"用例 {idx}").strip()[:120],
        "priority": str(raw.get("priority") or "P1").upper()[:2],
        "category": str(raw.get("category") or "功能").strip()[:20],
        "design_method": str(raw.get("design_method") or raw.get("category") or "场景法").strip()[:20],
        "preconditions": str(raw.get("preconditions") or "").strip(),
        "manual_steps": [str(s).strip() for s in steps if str(s).strip()],
        "expected_text": str(raw.get("expected_text") or raw.get("expected") or "").strip(),
        "request": req,
        "extract": raw.get("extract") if isinstance(raw.get("extract"), dict) else {},
        "assertions": asserts,
        "rationale": str(raw.get("rationale") or "").strip(),
    }
    if case["priority"] not in PRIORITIES:
        case["priority"] = "P1"
    return case


def norm_ui_case(raw: dict, idx: int, base_url: str = "") -> dict:
    ui_steps = [s for s in (norm_ui_step(x) for x in _as_list(raw.get("ui_steps"))) if s]
    if not ui_steps:
        ui_steps = [{"action": "goto", "url": base_url or "/"}]
    steps = _as_list(raw.get("manual_steps")) or [f"{i+1}. {s['action']} {s.get('target') or s.get('url') or ''}" for i, s in enumerate(ui_steps)]
    case = {
        "id": str(raw.get("id") or f"UI-{idx:03d}"),
        "kind": "ui",
        "title": str(raw.get("title") or f"界面用例 {idx}").strip()[:120],
        "priority": str(raw.get("priority") or "P1").upper()[:2],
        "category": str(raw.get("category") or "功能").strip()[:20],
        "design_method": str(raw.get("design_method") or "场景法").strip()[:20],
        "preconditions": str(raw.get("preconditions") or "").strip(),
        "manual_steps": [str(s).strip() for s in steps if str(s).strip()],
        "expected_text": str(raw.get("expected_text") or raw.get("expected") or "").strip(),
        "ui_steps": ui_steps,
        "rationale": str(raw.get("rationale") or "").strip(),
    }
    if case["priority"] not in PRIORITIES:
        case["priority"] = "P1"
    return case


def normalize_cases(raw_cases: Any, kind: str, base_url: str = "") -> tuple[list[dict], list[str]]:
    """把模型输出规整成可执行用例；非法条目跳过并给出警告，而不是整批失败。"""
    warnings: list[str] = []
    if isinstance(raw_cases, dict):
        raw_cases = raw_cases.get("cases") or raw_cases.get("ui_cases") or raw_cases.get("api_cases") or []
    if not isinstance(raw_cases, list):
        return [], ["模型没有返回 cases 数组"]
    out: list[dict] = []
    for i, raw in enumerate(raw_cases, 1):
        if not isinstance(raw, dict):
            warnings.append(f"第 {i} 条不是对象，已跳过")
            continue
        case = norm_ui_case(raw, i, base_url) if kind == "ui" else norm_api_case(raw, i, base_url)
        if not case["title"]:
            warnings.append(f"第 {i} 条缺标题，已跳过")
            continue
        case["id"] = f"{'UI' if kind == 'ui' else 'API'}-{len(out)+1:03d}"
        out.append(case)
    if not out:
        warnings.append("模型返回的用例全部无法解析")
    return out, warnings
