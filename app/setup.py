"""前置条件落地（setup 注入）。

模型很会写「前置条件：已登录」，但不会自己把登录步骤写进 ui_steps —— 于是用例到执行阶段
点「结算」时页面上根本没有这个按钮，看起来像产品坏了。这里把文字前置条件翻译成可执行步骤。
"""
from __future__ import annotations

LOGIN_HINT = ("已登录", "登录后", "已进入", "登录状态", "已登录进入")


def _has_login_step(steps: list[dict]) -> bool:
    for s in steps:
        target = str(s.get("target", ""))
        if s.get("action") == "click" and "登录" in target and "退出" not in target:
            return True
        if s.get("action") == "fill" and "密码" in target:
            return True
    return False


def needs_login(case: dict) -> bool:
    pre = str(case.get("preconditions", ""))
    if not any(w in pre for w in LOGIN_HINT):
        return False
    if _has_login_step(case.get("ui_steps") or []):
        return False
    # 本身就是「登录失败」类用例，不要注入成功登录
    title = str(case.get("title", ""))
    return "密码错误" not in title


def inject_ui_login(case: dict, data: dict, base_url: str) -> bool:
    if not needs_login(case):
        return False
    user = data.get("username") or "demo"
    pwd = data.get("password") or "demo123"
    login_steps = [
        {"action": "fill", "target": "用户名输入框", "value": user},
        {"action": "fill", "target": "密码输入框", "value": pwd},
        {"action": "click", "target": "登录按钮"},
    ]
    steps = list(case.get("ui_steps") or [])
    if steps and steps[0].get("action") == "goto":
        case["ui_steps"] = [steps[0]] + login_steps + steps[1:]
    else:
        case["ui_steps"] = [{"action": "goto", "url": base_url}] + login_steps + steps
    steps_txt = case.setdefault("manual_steps", [])
    steps_txt.insert(0, f"前置：使用 {user} 登录系统")
    return True


def inject_api_token(case: dict, data: dict) -> bool:
    """测试数据里直接给了 token 时，替换掉未解析的 {{token}}。"""
    token = data.get("token") or data.get("valid_token")
    if not token or token.startswith("（"):
        return False
    hit = False
    for k, v in (case.get("request", {}).get("headers") or {}).items():
        if "{{token}}" in str(v):
            case["request"]["headers"][k] = str(v).replace("{{token}}", token)
            hit = True
    return hit
