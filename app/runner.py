# 用例执行引擎：requests 批量执行 + 断言判定（现成轮子，非 AI）
import json, re, time
import requests


def parse_steps(steps: str):
    """从 steps 文本里解析 请求方法/URL/参数（容错式）。"""
    m = re.search(r"(GET|POST|PUT|DELETE|PATCH)\s+(\S+)", steps, re.I)
    method = m.group(1).upper() if m else "GET"
    url = m.group(2) if m else ""
    body = {}
    bm = re.search(r"\{.*\}", steps, re.S)
    if bm:
        try:
            body = json.loads(bm.group(0))
        except json.JSONDecodeError:
            pass
    return method, url, body


def run_case(case: dict, base_url: str = "") -> dict:
    """执行单条用例，返回 {passed, actual, latency_ms, error}。"""
    method, url, body = parse_steps(case.get("steps", ""))
    if not url:
        return {"passed": False, "actual": "用例未包含可解析的 URL", "latency_ms": 0, "error": "no_url"}
    if url.startswith("/"):
        url = base_url.rstrip("/") + url
    t0 = time.time()
    try:
        resp = requests.request(method, url, json=body if body else None, timeout=15)
    except Exception as e:
        return {"passed": False, "actual": f"请求异常: {e}", "latency_ms": 0, "error": "request_failed"}
    dt = int((time.time() - t0) * 1000)
    a = case.get("assertion", {}) or {}
    atype, expected = a.get("type", ""), str(a.get("expected", ""))
    passed, actual = False, ""
    try:
        if atype == "status":
            actual = str(resp.status_code)
            passed = resp.status_code == int(expected)
        elif atype == "body_contains":
            actual = resp.text[:200]
            passed = expected in resp.text
        elif atype == "json_field":
            data = resp.json()
            key = expected.split("=")[0].strip()
            val = expected.split("=")[1].strip() if "=" in expected else ""
            actual = str(data.get(key, ""))
            passed = (actual == val) if val else (key in data)
        else:
            actual = resp.text[:200]
            passed = resp.status_code < 400
    except Exception as e:
        actual = f"断言异常: {e}"
    return {"passed": passed, "actual": actual, "latency_ms": dt, "error": ""}


def run_suite(cases: list, base_url: str = "") -> dict:
    """批量执行，返回含通过率的报告。"""
    results = []
    for c in cases:
        r = run_case(c, base_url)
        results.append({**c, **r})
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    return {
        "total": total, "passed": passed, "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0,
        "results": results,
    }
