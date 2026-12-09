"""UI 引擎冒烟：不经过 LLM，用手写用例验证「语义定位 -> 浏览器执行 -> 截图」链路。"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import ui_runner  # noqa: E402

CASES = [
    {
        "id": "UI-001", "kind": "ui", "title": "正确账号登录后进入商品页", "priority": "P0",
        "design_method": "场景法", "preconditions": "未登录", "expected_text": "出现欢迎语与商品列表",
        "manual_steps": ["打开商店首页", "输入用户名 demo", "输入密码 demo123", "点击登录", "确认出现欢迎"],
        "ui_steps": [
            {"action": "goto", "url": "/demo/shop"},
            {"action": "fill", "target": "用户名输入框", "value": "demo"},
            {"action": "fill", "target": "密码输入框", "value": "demo123"},
            {"action": "click", "target": "登录按钮"},
            {"action": "expect_text", "target": "页面", "value": "欢迎，demo"},
        ],
    },
    {
        "id": "UI-002", "kind": "ui", "title": "密码错误给出提示", "priority": "P0",
        "design_method": "错误推测", "preconditions": "未登录", "expected_text": "提示用户名或密码错误",
        "manual_steps": ["输入错误密码", "点击登录", "确认错误提示"],
        "ui_steps": [
            {"action": "goto", "url": "/demo/shop"},
            {"action": "fill", "target": "用户名输入框", "value": "demo"},
            {"action": "fill", "target": "密码输入框", "value": "wrong"},
            {"action": "click", "target": "登录按钮"},
            {"action": "expect_text", "target": "页面", "value": "用户名或密码错误"},
        ],
    },
    {
        "id": "UI-003", "kind": "ui", "title": "空购物车结算提示", "priority": "P1",
        "design_method": "边界值分析", "preconditions": "已登录且购物车为空", "expected_text": "提示购物车为空",
        "manual_steps": ["登录", "直接点结算", "确认提示"],
        "ui_steps": [
            {"action": "goto", "url": "/demo/shop"},
            {"action": "fill", "target": "用户名", "value": "demo"},
            {"action": "fill", "target": "密码", "value": "demo123"},
            {"action": "click", "target": "登录"},
            {"action": "click", "target": "结算"},
            {"action": "expect_text", "target": "页面", "value": "购物车为空"},
        ],
    },
]

if __name__ == "__main__":
    BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
    run = ui_runner.run_suite(CASES, BASE)
    print(f"通过 {run['passed']}/{run['total']} · 自愈 {run['heals']} 次 · {run['duration_ms']}ms")
    for r in run["results"]:
        print(" ", r["case"]["id"], "PASS" if r["passed"] else "FAIL", r.get("error", ""))
    sys.exit(0 if run["passed"] == run["total"] else 1)

