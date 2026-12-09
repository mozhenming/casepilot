"""测试数据绑定：把用户提供的真实数据注入到模型生成的用例里。

为什么需要单独一层：模型经常「知道要用 demo 账号，但写成 testuser/Passw0rd!」，
这类用例跑起来全 401，看起来像产品坏了，其实是数据没落地。
这里用确定性的键名匹配做兜底；负向用例（错误密码/无效账号）不注入，保留模型设计的非法值。
"""
from __future__ import annotations

NEGATIVE = ("错误", "无效", "不合法", "非法", "不存在", "缺失", "为空", "空字符串", "越界", "超长", "未授权", "已经存在")

SYNONYMS = {
    "username": ("username", "user_name", "user", "account", "accountname", "loginname", "login"),
    "password": ("password", "pwd", "passwd", "pass"),
    "product_id": ("product_id", "productid", "pid", "goods_id", "item_id"),
    "keyword": ("keyword", "q", "search", "query"),
}


def parse_kv(text: str) -> dict:
    data = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if v and not v.startswith("（"):
            data[k] = v
    return data


def _is_negative(case: dict) -> bool:
    hay = " ".join(str(case.get(k, "")) for k in ("title", "expected_text", "preconditions"))
    hay += " ".join(str(s) for s in case.get("manual_steps") or [])
    return any(w in hay for w in NEGATIVE)


def _cast(old, new: str):
    if isinstance(old, bool):
        return old
    if isinstance(old, int):
        try:
            return int(new)
        except ValueError:
            return old
    return new


def bind_api_case(case: dict, data: dict) -> int:
    if not data or _is_negative(case):
        return 0
    hits = 0
    req = case.get("request") or {}
    for bucket in ("body", "query", "form"):
        obj = req.get(bucket)
        if not isinstance(obj, dict):
            continue
        for key in list(obj.keys()):
            for canonical, names in SYNONYMS.items():
                if canonical not in data:
                    continue
                if str(key).lower() in names and str(obj[key]) != str(data[canonical]):
                    obj[key] = _cast(obj[key], data[canonical])
                    hits += 1
                    break
    return hits


def bind_ui_case(case: dict, data: dict) -> int:
    if not data or _is_negative(case):
        return 0
    hits = 0
    for step in case.get("ui_steps") or []:
        if step.get("action") != "fill":
            continue
        target = str(step.get("target", ""))
        if any(w in target for w in ("用户名", "账号", "用户")):
            if "username" in data and step.get("value") != data["username"]:
                step["value"] = data["username"]
                hits += 1
        elif "密码" in target:
            if "password" in data and step.get("value") != data["password"]:
                step["value"] = data["password"]
                hits += 1
        elif any(w in target for w in ("搜索", "关键词")):
            if "keyword" in data and step.get("value") != data["keyword"]:
                step["value"] = data["keyword"]
                hits += 1
    return hits
