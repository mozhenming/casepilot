"""接口执行引擎：httpx 真发请求、多断言判定、变量传递、并发执行。

相对 v1 的修复：
- 支持 headers / query / form / JSON body（v1 的 runner 完全不发 headers，带鉴权的接口一条都测不了）
- 支持 {{变量}} 与 extract 提取，用例之间能串成业务流程（登录 -> 拿 token -> 下单）
- 断言从 3 种扩展到 8 种（status/jsonpath/header/body/regex/latency/schema/整体相等）
- 无依赖用例自动并发（4 并发），有依赖链自动串行
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .attribution import classify_failure

MISSING = object()
_VAR = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")


# ---------------------------------------------------------------- jsonpath
def jsonpath_get(data, path: str):
    """极简 JSONPath：$.a.b[0].c / a.b / $[0].x。取不到返回 MISSING。"""
    if path in (None, "", "$"):
        return data
    p = str(path).strip()
    if p.startswith("$"):
        p = p[1:]
    tokens, buf, i = [], "", 0
    while i < len(p):
        ch = p[i]
        if ch == ".":
            if buf:
                tokens.append(buf)
                buf = ""
        elif ch == "[":
            if buf:
                tokens.append(buf)
                buf = ""
            j = p.find("]", i)
            if j < 0:
                return MISSING
            idx = p[i + 1:j].strip().strip('"').strip("'")
            tokens.append(int(idx) if idx.lstrip("-").isdigit() else idx)
            i = j
        else:
            buf += ch
        i += 1
    if buf:
        tokens.append(buf)
    cur = data
    for t in tokens:
        if isinstance(t, int):
            if isinstance(cur, list) and -len(cur) <= t < len(cur):
                cur = cur[t]
            else:
                return MISSING
        else:
            if isinstance(cur, dict) and t in cur:
                cur = cur[t]
            else:
                return MISSING
    return cur


# ---------------------------------------------------------------- 变量替换
def substitute(value, ctx: dict):
    if isinstance(value, str):
        whole = _VAR.fullmatch(value.strip())
        if whole and whole.group(1) in ctx:
            return ctx[whole.group(1)]
        return _VAR.sub(lambda m: str(ctx.get(m.group(1), m.group(0))), value)
    if isinstance(value, dict):
        return {k: substitute(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, ctx) for v in value]
    return value


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def _cmp(actual, op: str, expected=None) -> bool:
    op = (op or "eq").lower()
    if op == "exists":
        return actual is not MISSING and actual is not None and actual != ""
    if op == "not_exists":
        return actual is MISSING or actual is None or actual == ""
    if actual is MISSING:
        return False
    if op in ("eq", "ne"):
        a_num, e_num = _num(actual), _num(expected)
        if isinstance(actual, (int, float)) or isinstance(expected, (int, float)):
            same = (a_num is not None and e_num is not None and a_num == e_num) or str(actual) == str(expected)
        elif isinstance(actual, bool):
            same = str(actual).lower() == str(expected).lower()
        else:
            same = str(actual) == str(expected)
        return same if op == "eq" else not same
    sa, se = str(actual), str(expected)
    if op == "contains":
        return se in sa
    if op == "not_contains":
        return se not in sa
    if op == "regex":
        try:
            return re.search(se, sa) is not None
        except re.error:
            return False
    if op in ("gt", "lt", "gte", "lte", "len_eq", "len_gte", "len_lte"):
        a_num, e_num = _num(actual), _num(expected)
        if op.startswith("len_"):
            a_num, e_num = len(actual) if hasattr(actual, "__len__") else -1, _num(expected)
        if a_num is None or e_num is None:
            return False
        return {"gt": a_num > e_num, "lt": a_num < e_num, "gte": a_num >= e_num,
                "lte": a_num <= e_num, "len_eq": a_num == e_num, "len_gte": a_num >= e_num,
                "len_lte": a_num <= e_num}[op]
    return False


# ---------------------------------------------------------------- 单条断言
def eval_assertion(resp: httpx.Response, a: dict, latency_ms: int, ctx: dict) -> dict:
    t = a.get("type")
    op = a.get("op", "eq")
    expected = a.get("value")
    actual = MISSING
    detail_path = ""
    try:
        if t == "status":
            actual = resp.status_code
            desc = f"状态码 {op} {expected}"
        elif t == "latency":
            actual = latency_ms
            desc = f"响应时间 {op} {expected}ms"
        elif t == "jsonpath":
            detail_path = a.get("path", "$")
            try:
                body = resp.json()
            except Exception:
                body = {}
            actual = jsonpath_get(body, detail_path)
            desc = f"JSONPath {detail_path} {op} {expected if expected is not None else ''}".strip()
        elif t == "header":
            name = str(a.get("name", "")).lower()
            actual = resp.headers.get(name, MISSING)
            desc = f"响应头 {name} {op} {expected if expected is not None else ''}".strip()
        elif t in ("body_contains", "body_regex"):
            actual = resp.text[:400]
            desc = f"响应体{'正则匹配' if t == 'body_regex' else '包含'} {expected}"
            op = "regex" if t == "body_regex" else "contains"
        elif t == "schema":
            try:
                body = resp.json()
            except Exception:
                body = {}
            fields = a.get("fields") or []
            missing = [f for f in fields if jsonpath_get(body, f) is MISSING]
            actual = "缺少字段: " + ", ".join(missing) if missing else "字段齐全"
            desc = f"契约校验 {len(fields)} 个必需字段"
            return {"ok": not missing, "type": t, "desc": desc, "actual": actual,
                    "path": "", "expected": ", ".join(fields)}
        elif t == "json_equals":
            try:
                actual = resp.json()
            except Exception:
                actual = MISSING
            desc = "响应体整体相等"
        else:
            return {"ok": False, "type": str(t), "desc": "未知断言类型", "actual": "", "path": "", "expected": ""}
    except Exception as e:  # 断言自身异常也算失败，但不崩整套
        return {"ok": False, "type": str(t), "desc": f"断言执行异常: {e}", "actual": "", "path": "", "expected": str(expected)}

    if t == "json_equals":
        ok = isinstance(actual, dict) and all(jsonpath_get(actual, k) == v for k, v in (expected or {}).items())
        actual_show = json.dumps(actual, ensure_ascii=False)[:200] if actual is not MISSING else "响应不是 JSON"
    else:
        ok = _cmp(actual, op, expected)
        actual_show = "未取到" if actual is MISSING else str(actual)[:200]
    return {"ok": ok, "type": t, "desc": desc, "actual": actual_show, "path": detail_path,
            "expected": "" if expected is None else str(expected)}


# ---------------------------------------------------------------- 执行
def run_case(case: dict, env: dict) -> dict:
    ctx = dict(env)
    req = case.get("request") or {}
    base = str(ctx.get("base_url") or "").rstrip("/")
    path = substitute(str(req.get("path", "/")), ctx)
    url = path if path.startswith("http") else base + ("/" + path.lstrip("/") if path else "")
    method = str(req.get("method", "GET")).upper()
    headers = {k: str(v) for k, v in substitute(req.get("headers") or {}, ctx).items() if v not in (None, "")}
    query = {k: v for k, v in substitute(req.get("query") or {}, ctx).items() if v not in (None, "")}
    body = substitute(req.get("body"), ctx)
    form = substitute(req.get("form") or {}, ctx)
    timeout = float(case.get("timeout") or env.get("timeout") or 15)

    started = time.time()
    result = {
        "case": case, "passed": False, "latency_ms": 0, "status_code": None,
        "assertions": [], "error": "", "attribution": None,
    }
    try:
        with httpx.Client(trust_env=False, timeout=timeout, follow_redirects=True) as c:
            kw = {"headers": headers, "params": query}
            if form:
                kw["data"] = form
            elif body not in (None, {}, ""):
                kw["json"] = body
            resp = c.request(method, url, **kw)
        latency = int((time.time() - started) * 1000)
        result["latency_ms"] = latency
        result["status_code"] = resp.status_code
        result["response_head"] = resp.text[:600]
        checks = [eval_assertion(resp, a, latency, ctx) for a in case.get("assertions") or []]
        result["assertions"] = checks
        result["passed"] = bool(checks) and all(x["ok"] for x in checks)
        # 变量提取（即使断言失败也提取，便于定位）
        for k, path_expr in (case.get("extract") or {}).items():
            try:
                val = jsonpath_get(resp.json(), str(path_expr))
                if val is not MISSING and val is not None:
                    ctx[k] = val
                    result.setdefault("extracted", {})[k] = str(val)[:60]
            except Exception:
                pass
    except httpx.TimeoutException:
        result["error"] = f"请求超时（{timeout}s）"
        result["latency_ms"] = int((time.time() - started) * 1000)
    except httpx.ConnectError as e:
        result["error"] = f"连接失败：{e}"
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"

    result["suggest"] = "" if result["passed"] else ""
    result["attribution"] = classify_failure(case, result)
    result["request_preview"] = f"{method} {url}"
    return result


def run_suite(cases: list, env: dict | None = None, parallel: int = 4) -> dict:
    env = dict(env or {})
    t0 = time.time()
    needs_order = any(c.get("extract") for c in cases) or any(
        "{{" in json.dumps(c.get("request") or {}, ensure_ascii=False) for c in cases)
    # 串行时把 extract 结果回灌到 env，形成用例链
    if needs_order:
        ctx = dict(env)
        results = []
        for c in cases:
            r = run_case(c, ctx)
            ctx.update({k: v for k, v in (r.get("extracted") or {}).items()})
            results.append(r)
    else:
        with ThreadPoolExecutor(max_workers=max(1, min(parallel, len(cases) or 1))) as ex:
            results = list(ex.map(lambda c: run_case(c, env), cases))

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    durations = [r["latency_ms"] for r in results if r["latency_ms"]]
    return {
        "kind": "api",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0.0,
        "duration_ms": int((time.time() - t0) * 1000),
        "avg_latency_ms": int(sum(durations) / len(durations)) if durations else 0,
        "results": results,
    }
