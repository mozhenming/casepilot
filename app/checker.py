"""生成后自检：在用例进入执行前，先做一轮确定性校验。

这是 v1「用例自检（覆盖率打分）」的正经替代：
v1 的分数是 100-25n 拍脑袋，标签也由模型自己打；
这里检查的是**能不能跑、会不会跑错**——缺断言、变量没传、控件在页面上不存在、断言文案是编的。
"""
from __future__ import annotations

import json
import re

from . import ui_resolver

_VAR = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")


def _issue(level: str, case: dict, msg: str) -> dict:
    return {"level": level, "case_id": case.get("id", ""), "title": case.get("title", "")[:30], "message": msg}


def check_api(cases: list, test_data: dict | None = None) -> list[dict]:
    issues: list[dict] = []
    provided = set((test_data or {}).keys())
    known = set(provided)
    titles = {}
    for c in cases:
        req = c.get("request") or {}
        if not req.get("path"):
            issues.append(_issue("error", c, "缺少请求路径，无法执行"))
        if not c.get("assertions"):
            issues.append(_issue("error", c, "没有断言，执行结果没有意义"))
        for a in c.get("assertions") or []:
            if a.get("type") == "jsonpath" and not str(a.get("path", "")).startswith("$"):
                issues.append(_issue("warn", c, f"JSONPath 写法不规范：{a.get('path')}"))
        raw = json.dumps(req, ensure_ascii=False)
        for var in _VAR.findall(raw):
            if var not in known and var not in (c.get("extract") or {}):
                issues.append(_issue("warn", c, f"引用了未提供的变量 {{{{{var}}}}}，执行时会原样发出"))
        for k in (c.get("extract") or {}):
            known.add(k)
        t = str(c.get("title", "")).strip()
        if t in titles:
            issues.append(_issue("warn", c, f"与 {titles[t]} 标题重复"))
        titles[t] = c.get("id")
    return issues


def _norm_text(s: str) -> str:
    s = str(s or "").lower()
    s = s.replace("，", ",").replace("。", ".").replace("：", ":").replace("！", "!").replace("？", "?")
    s = s.replace("（", "(").replace("）", ")").replace("、", ",")
    return re.sub(r"\s+", "", s)


def check_ui(cases: list, snapshot: list | None = None, page_text: str = "") -> list[dict]:
    issues: list[dict] = []
    body = _norm_text(page_text)
    for c in cases:
        steps = c.get("ui_steps") or []
        if not any(s.get("action", "").startswith("expect") for s in steps):
            issues.append(_issue("error", c, "没有断言的用例只能叫「点击脚本」，建议补 expect_*"))
        if not any(s.get("action") == "goto" or str(s.get("url", "")).startswith("/") for s in steps):
            issues.append(_issue("info", c, "没有 goto 步骤，将默认从 base_url 开始"))
        for s in steps:
            act, target, value = s.get("action"), str(s.get("target", "")), str(s.get("value", ""))
            if act == "expect_text":
                if not value:
                    issues.append(_issue("error", c, "expect_text 缺少断言文案"))
                elif body and _norm_text(value) not in body:
                    issues.append(_issue("warn", c, f"断言文案「{value}」没在页面文案里出现，可能是编的（执行会失败）"))
            elif act in ("click", "fill", "select", "hover", "expect_visible") and snapshot:
                best = max((ui_resolver.score(target, el) for el in snapshot), default=0)
                if best < 0.6:
                    issues.append(_issue("warn", c, f"控件「{target}」在页面快照里找不到（置信度 {best:.2f}）"))
    return issues


def summarize(issues: list[dict]) -> dict:
    return {
        "errors": sum(1 for i in issues if i["level"] == "error"),
        "warnings": sum(1 for i in issues if i["level"] == "warn"),
        "infos": sum(1 for i in issues if i["level"] == "info"),
    }
