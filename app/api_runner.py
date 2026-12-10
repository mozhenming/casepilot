"""接口执行引擎：httpx 真发请求、多断言判定、变量传递、并发执行。

相对 v1 的修复：
- 支持 headers / query / form / JSON body（v1 的 runner 完全不发 headers，带鉴权的接口一条都测不了）
- 支持 {{变量}} 与 extract 提取，用例之间能串成业务流程（登录 -> 拿 token -> 下单）
- 断言从 3 种扩展到 8 种（status/jsonpath/header/body/regex/latency/schema/整体相等）
- 无依赖用例自动并发（4 并发），有依赖链自动串行
"""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .attribution import classify_failure

log = logging.getLogger("casepilot")
MISSING = object()
_VAR = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")

# 断言分层（对齐 Tide 的 L1-L5）：不是给用例打分，是告诉人「这条用例验到了多深」
LEVEL_NAMES = {1: "状态码", 2: "字段存在", 3: "类型", 4: "取值约束", 5: "业务语义"}
_RANGE_OPS = {"gt", "lt", "gte", "lte", "len_eq", "len_gte", "len_lte", "regex", "range"}
_TYPE_MAP = {"number": (int, float), "int": (int,), "bool": (bool,), "string": (str,),
             "array": (list,), "object": (dict,), "null": (type(None),)}


def infer_level(a: dict) -> int:
    """判断一条断言属于哪一层；用例自己写了 level 就听它的。"""
    try:
        own = int(a.get("level") or 0)
    except Exception:
        own = 0
    if 1 <= own <= 5:
        return own
    t = str(a.get("type") or "")
    op = str(a.get("op") or "eq").lower()
    if t == "status":
        return 1
    if t == "latency":
        return 4
    if t in ("types", "schema"):
        return 3
    if t == "json_equals":
        return 5
    if op in ("exists", "not_exists"):
        return 2
    if op in _RANGE_OPS:
        return 4
    return 4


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
        elif t == "types":
            try:
                body = resp.json()
            except Exception:
                body = {}
            spec = a.get("fields") or {}
            bad = []
            for path_expr, want in spec.items():
                val = jsonpath_get(body, path_expr)
                if val is MISSING:
                    bad.append(f"{path_expr} 缺失")
                    continue
                want_py = _TYPE_MAP.get(str(want).lower())
                if want_py and not isinstance(val, want_py):
                    bad.append(f"{path_expr} 期望 {want}，实际 {type(val).__name__}")
            actual = "; ".join(bad) if bad else f"{len(spec)} 个字段类型正确"
            desc = f"类型校验 {len(spec)} 个字段"
            return {"ok": not bad, "type": t, "desc": desc, "actual": actual, "path": "",
                    "expected": json.dumps(spec, ensure_ascii=False)[:160]}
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
    chk = {"ok": ok, "type": t, "desc": desc, "actual": actual_show, "path": detail_path,
           "expected": "" if expected is None else str(expected)}
    # 断言自己写错了（拿 gt/lt 比字符串）要和"产品确实不达标"分开，避免误伤归因
    if not ok and op in ("gt", "lt", "gte", "lte") and isinstance(actual, str) and _num(actual) is None:
        chk["invalid"] = True
        chk["invalid_reason"] = f"断言类型不匹配：{detail_path or '该字段'} 是字符串，却用 {op} 和数字比"
    return chk


def _sh_quote(s) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


def build_curl(method: str, url: str, headers: dict, query: dict, body, form: dict) -> str:
    """把一次请求还原成可直接粘到终端的 curl（失败用例的最小复现件）。"""
    final = url
    if query:
        from urllib.parse import urlencode
        final += ("&" if "?" in final else "?") + urlencode(query, doseq=True)
    parts = [f"curl -sS -X {method}", _sh_quote(final)]
    for k, v in headers.items():
        parts.append(f"-H {_sh_quote(f'{k}: {v}')}")
    if form:
        for k, v in form.items():
            parts.append(f"--data-urlencode {_sh_quote(f'{k}={v}')}")
    elif body not in (None, "", {}):
        raw = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        parts.append(f"--data-raw {_sh_quote(raw)}")
    return " ".join(parts)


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
    curl = build_curl(method, url, headers, query, body, form)

    started = time.time()
    result = {
        "case": case, "passed": False, "latency_ms": 0, "status_code": None,
        "assertions": [], "error": "", "attribution": None, "curl": curl,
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
        checks = []
        for a in case.get("assertions") or []:
            chk = eval_assertion(resp, a, latency, ctx)
            lv = infer_level(a)
            chk["level"] = lv
            chk["level_name"] = LEVEL_NAMES.get(lv, "")
            chk["level_source"] = a.get("level_source") or ("model" if a.get("level") else "inferred")
            checks.append(chk)
        result["assertions"] = checks
        result["max_level"] = max((c["level"] for c in checks), default=0)
        result["passed"] = bool(checks) and all(x["ok"] for x in checks)
        bad_assert = [c["invalid_reason"] for c in checks if c.get("invalid")]
        if bad_assert and not result["passed"]:
            result["assert_type_mismatch"] = "；".join(bad_assert)
        # 变量提取（即使断言失败也提取，便于定位）
        for k, path_expr in (case.get("extract") or {}).items():
            try:
                val = jsonpath_get(resp.json(), str(path_expr))
                if val is not MISSING and val is not None:
                    ctx[k] = val
                    result.setdefault("extracted", {})[k] = str(val)[:60]
            except Exception as e:
                # 辅助功能不打断主断言，但要留痕：多半是响应不是 JSON 或路径写错
                log.debug("extract 失败 case=%s key=%s path=%s: %s",
                          case.get("id"), k, path_expr, type(e).__name__)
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
    levels = {f"L{i}": 0 for i in range(1, 6)}
    for r in results:
        for c in r.get("assertions") or []:
            key = f"L{c.get('level') or 1}"
            levels[key] = levels.get(key, 0) + 1
    deep = sum(1 for r in results if (r.get("max_level") or 0) >= 4)
    return {
        "kind": "api",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0.0,
        "duration_ms": int((time.time() - t0) * 1000),
        "avg_latency_ms": int(sum(durations) / len(durations)) if durations else 0,
        "levels": levels,
        "deep_cases": deep,
        "results": results,
    }
