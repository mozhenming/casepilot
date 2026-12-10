"""流量转用例（Keploy 思路）：把真实响应当场固化成断言，用例天然不会瞎编。

输入三种：
1. 浏览器/Charles 导出的 HAR（最省事，DevTools 里 Network → 右键 Save all as HAR）
2. 抓包得到的简单列表 [{"method","url","status","headers","body"}]
3. CasePilot 自己demo 的两个接口（内置样例，便于演示）

输出：标准 CasePilot 用例（含 L1 状态码 + L2 字段存在 + L3 类型），可直接执行/导出。
安全：Authorization / Cookie / token 类请求头值一律替换成 {{auth}} 变量，不把密钥写进用例文件。
"""
from __future__ import annotations

import base64
import json
import re
from urllib.parse import parse_qsl, urlparse

SENSITIVE = re.compile(r"(authorization|cookie|token|api[-_]?key|secret)", re.I)
NOISE_PATH = re.compile(r"\.(js|css|png|jpe?g|gif|svg|ico|woff2?|ttf|map)$", re.I)
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}


def _redact(headers: dict) -> dict:
    out, used = {}, False
    for k, v in (headers or {}).items():
        if SENSITIVE.search(str(k)):
            out[k] = "{{auth}}"
            used = True
        else:
            out[k] = v
    return out


def _fields_spec(body):
    """从真实响应里挑出 L2 存在 / L3 类型 / L4 值范围 / L5 业务一致性四层断言。"""
    exists, types, ranges, business = [], {}, [], []
    if isinstance(body, dict):
        for k, v in list(body.items())[:8]:
            path = f"$.{k}"
            exists.append(path)
            t = ("array" if isinstance(v, list) else "object" if isinstance(v, dict)
                 else "bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float))
                 else "string" if isinstance(v, str) else "null")
            types[path] = t
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                ranges.append({"type": "jsonpath", "path": path, "op": "gte", "value": 0, "level": 4})
            # L5：总数与列表长度本来就该一致，这是流量里读出来的业务约束
            if isinstance(v, list) and v:
                for k2, v2 in body.items():
                    if isinstance(v2, int) and not isinstance(v2, bool) and v2 == len(v):
                        business.append({"type": "jsonpath", "path": path, "op": "len_eq",
                                         "value": v2, "level": 5})
    elif isinstance(body, list) and body and isinstance(body[0], dict):
        for k, v in list(body[0].items())[:6]:
            path = f"$[0].{k}"
            exists.append(path)
            types[path] = ("array" if isinstance(v, list) else "object" if isinstance(v, dict)
                           else "bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float))
                           else "string")
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                ranges.append({"type": "jsonpath", "path": path, "op": "gte", "value": 0, "level": 4})
    return exists, types, ranges, business


def _one(entry: dict, idx: int, base: str) -> dict | None:
    method = str(entry.get("method", "GET")).upper()
    url = str(entry.get("url") or "")
    if method not in METHODS or not url:
        return None
    path = urlparse(url).path or "/"
    if NOISE_PATH.search(path):
        return None
    q = urlparse(url).query
    status = int(entry.get("status") or 0)
    body = entry.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            body = None
    assertions = [{"type": "status", "op": "eq", "value": status, "level": 1}]
    exists, types, ranges, business = _fields_spec(body)
    if exists:
        assertions.append({"type": "jsonpath", "path": "$", "op": "exists", "level": 2})
        for f in exists:
            assertions.append({"type": "jsonpath", "path": f, "op": "exists", "level": 2})
    if types:
        assertions.append({"type": "types", "fields": types, "level": 3})
    assertions.extend(ranges)
    assertions.extend(business)
    query = dict(parse_qsl(q, keep_blank_values=True))   # 解码百分号，避免重放时二次编码
    headers = _redact(entry.get("headers") or {})
    ctype = next((str(v).lower() for k, v in headers.items() if str(k).lower() == "content-type"), "")
    if "multipart/form-data" in ctype:
        # 带文件的表单没法按文本重放（文件内容不在 HAR 里），宁可跳过也不留一条必假的用例
        return None
    req_body = entry.get("request_body")
    if isinstance(req_body, str):
        try:
            req_body = json.loads(req_body)
        except Exception:
            pass
    form = entry.get("form")
    if form is None and isinstance(req_body, str) and "x-www-form-urlencoded" in ctype:
        form = dict(parse_qsl(req_body, keep_blank_values=True)) or None
        if form:
            req_body = None      # 已经搬进 form，别再当 JSON body 发
    request = {"method": method, "path": path, "headers": headers, "query": query}
    if form:
        request["form"] = form
    elif req_body not in (None, "", {}):
        request["body"] = req_body
    return {
        "id": f"TR-{idx:02d}",
        "title": f"{method} {path} → {status}",
        "priority": "P1" if status < 400 else "P0",
        "design_method": "流量录制",
        "source": "traffic",
        "request": request,
        "assertions": assertions,
        "variables": ["auth"] if any(v == "{{auth}}" for v in headers.values()) else [],
    }


def from_har(har: dict | str, base: str = "") -> dict:
    if isinstance(har, str):
        har = json.loads(har)
    entries = (((har or {}).get("log") or {}).get("entries")) or []
    cases, skipped, dup = [], 0, set()
    for e in entries:
        req = e.get("request") or {}
        resp = e.get("response") or {}
        content = (resp.get("content") or {})
        text = content.get("text") or ""
        if text and content.get("encoding") == "base64":
            # Chrome 对部分响应会存 base64，不解码就等于没有 body（L2/L3 断言会全丢）
            try:
                text = base64.b64decode(text).decode("utf-8", "ignore")
            except Exception:
                text = ""
        post = req.get("postData") or {}
        form = {p.get("name"): p.get("value") for p in (post.get("params") or []) if p.get("name")} or None
        key = (req.get("method"), req.get("url"))
        if key in dup:
            continue
        item = _one({"method": req.get("method"), "url": req.get("url"),
                     "status": resp.get("status"),
                     "headers": {h.get("name"): h.get("value") for h in (req.get("headers") or [])},
                     "request_body": post.get("text"),
                     "form": form,
                     "body": text}, len(cases) + 1, base)
        if item:
            dup.add(key)
            cases.append(item)
        else:
            skipped += 1
    return {"cases": cases, "count": len(cases), "skipped": skipped,
            "note": "已跳过静态资源、非 http 请求与带文件的表单；敏感请求头已替换为 {{auth}}"}


def from_list(items: list, base: str = "") -> dict:
    cases, skipped = [], 0
    for e in items or []:
        item = _one(e, len(cases) + 1, base)
        if item:
            cases.append(item)
        else:
            skipped += 1
    return {"cases": cases, "count": len(cases), "skipped": skipped, "note": "敏感请求头已替换为 {{auth}}"}
