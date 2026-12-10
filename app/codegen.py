"""可执行脚本导出：pytest（接口）与 Playwright（界面）。

用途：让「AI 生成的用例」能落进真实工程——评审过了就直接进 CI，而不是只存在网页里。
"""
from __future__ import annotations

import json
import re


def _slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", str(s).lower())


PY_HELPERS = '''"""CasePilot 导出的 pytest 用例集（pytest -q this_file.py）
依赖：pip install requests
"""
import json
import re
import time

import requests

BASE_URL = "http://127.0.0.1:8600"   # ← 按被测环境修改
TIMEOUT = 15
CTX = {}          # 用例间变量：如登录接口提取的 token


def _dig(data, path):
    """支持 $.a.b[0].c 的极简取值。"""
    p = path[1:] if path.startswith("$") else path
    cur = data
    for seg in [s for s in p.replace("[", ".").replace("]", "").split(".") if s]:
        if isinstance(cur, list):
            cur = cur[int(seg)]
        elif isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return None
    return cur


def _sub(v):
    if isinstance(v, str):
        for k, val in CTX.items():
            v = v.replace("{{" + k + "}}", str(val))
        return v
    if isinstance(v, dict):
        return {k: _sub(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_sub(x) for x in v]
    return v
'''


def _assert_lines(a: dict) -> list[str]:
    t, op, val, path, name = a.get("type"), a.get("op", "eq"), a.get("value"), a.get("path", "$"), a.get("name")
    if t == "status":
        return [f"    assert r.status_code == {int(val)}"]
    if t == "latency":
        return [f"    assert latency < {val}"]
    if t == "jsonpath":
        base = '    _v = _dig(r.json(), ' + json.dumps(path, ensure_ascii=False) + ")"
        if op == "exists":
            return [base, "    assert _v is not None"]
        if op == "contains":
            return [base, "    assert " + json.dumps(str(val), ensure_ascii=False) + " in str(_v)"]
        if op in ("gt", "lt", "gte", "lte"):
            sym = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<="}[op]
            return [base, f"    assert _v {sym} {val}"]
        return [base, "    assert _v == " + json.dumps(val, ensure_ascii=False)]
    if t == "header":
        if op == "exists":
            return [f'    assert r.headers.get("{name}") is not None']
        return ['    assert ' + json.dumps(str(val), ensure_ascii=False) + f' in str(r.headers.get("{name}", ""))']
    if t == "body_contains":
        return ["    assert " + json.dumps(str(val), ensure_ascii=False) + " in r.text"]
    if t == "body_regex":
        return ["    assert re.search(" + json.dumps(str(val), ensure_ascii=False) + ", r.text)"]
    if t == "schema":
        lines = ["    _b = r.json()"]
        for f in a.get("fields") or []:
            lines.append('    assert _dig(_b, ' + json.dumps(f, ensure_ascii=False) + f') is not None, "缺少字段 {f}"')
        return lines
    return [f"    # 未识别断言：{t}"]


def to_pytest(cases: list) -> str:
    out = [PY_HELPERS]
    for case in cases:
        if case.get("kind") != "api":
            continue
        req = case.get("request") or {}
        out.append("")
        out.append("")
        out.append(f"def test_{_slug(case['id'])}():")
        out.append('    "' + f"{case['id']} {case['title']}｜{case.get('design_method', '')}" + '"')
        if case.get("preconditions"):
            out.append(f"    # 前置：{case['preconditions']}")
        out.append("    t0 = time.time()")
        call = "    r = requests." + str(req.get("method", "GET")).lower() + "(BASE_URL + " + json.dumps(req.get("path", "/"), ensure_ascii=False) + ","
        out.append(call)
        if req.get("headers"):
            out.append("        headers=_sub(" + json.dumps(req["headers"], ensure_ascii=False) + "),")
        if req.get("query"):
            out.append("        params=_sub(" + json.dumps(req["query"], ensure_ascii=False) + "),")
        if req.get("body") not in (None, {}, ""):
            out.append("        json=_sub(" + json.dumps(req["body"], ensure_ascii=False) + "),")
        if req.get("form"):
            out.append("        data=_sub(" + json.dumps(req["form"], ensure_ascii=False) + "),")
        out.append("        timeout=TIMEOUT)")
        out.append("    latency = (time.time() - t0) * 1000")
        for a in case.get("assertions") or []:
            out += _assert_lines(a)
        for k, p in (case.get("extract") or {}).items():
            out.append("    _x = _dig(r.json(), " + json.dumps(p, ensure_ascii=False) + ")")
            out.append("    if _x is not None:")
            out.append(f'        CTX["{k}"] = _x')
        out.append(f'    print("{case["id"]}", r.status_code, round(latency))')
    return "\n".join(out) + "\n"


def to_playwright(cases: list, base_url: str = "http://127.0.0.1:8600") -> str:
    head = f'''"""CasePilot 导出的 Playwright 脚本骨架（python this_file.py）
依赖：pip install playwright && playwright install chromium
说明：选择器是 AI 按语义生成的首选写法，首次运行请对照页面微调；
      CasePilot 运行时用的是「语义定位 + 模型兜底」，比这里的静态选择器更抗改版。
"""
from playwright.sync_api import sync_playwright

BASE_URL = "{base_url}"


def run_all(page):
'''
    body: list[str] = []
    for case in cases:
        if case.get("kind") != "ui":
            continue
        fn = _slug(case["id"])
        body.append(f"    # ---- {case['id']} {case['title']} ----")
        body.append(f"    def {fn}():")
        for s in case.get("ui_steps") or []:
            act, target, value = s.get("action"), s.get("target", ""), s.get("value", "")
            if act == "goto":
                body.append(f'        page.goto(BASE_URL + "{s.get("url") or "/"}")')
            elif act == "fill":
                body.append("        page.get_by_label(" + json.dumps(target, ensure_ascii=False) + ").fill(" + json.dumps(str(value), ensure_ascii=False) + ")")
            elif act == "click":
                body.append("        page.get_by_role(\"button\", name=" + json.dumps(target, ensure_ascii=False) + ").click()")
            elif act == "press":
                body.append('        page.keyboard.press(' + json.dumps(str(value), ensure_ascii=False) + ")")
            elif act == "expect_text":
                body.append("        assert " + json.dumps(str(value), ensure_ascii=False) + ' in page.inner_text("body")')
            elif act == "expect_url":
                body.append("        assert " + json.dumps(str(value), ensure_ascii=False) + " in page.url")
            elif act == "expect_visible":
                body.append("        assert page.get_by_text(" + json.dumps(target, ensure_ascii=False) + ").is_visible()")
            elif act == "wait":
                body.append(f"        page.wait_for_timeout({int(float(value or 500))})")
            else:
                body.append(f"        # TODO 未映射动作：{act} {target} {value}")
        body.append("")
        body.append(f"    {fn}()")
        body.append("")
    if not body:
        body.append("    pass")
    tail = '''

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_context().new_page()
        try:
            run_all(page)
            print("全部界面用例执行完成")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
'''
    return head + "\n".join(body) + tail

