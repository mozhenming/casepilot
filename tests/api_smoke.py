"""接口引擎冒烟：鉴权链路 + 变量传递 + 多用例断言 + 边界值。"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import api_runner  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
CASES = [
    {
        "id": "API-001", "kind": "api", "title": "正确账号登录返回 token", "priority": "P0",
        "category": "功能", "design_method": "等价类划分", "preconditions": "demo 账号存在",
        "manual_steps": ["提交 demo/demo123", "检查 token"],
        "expected_text": "200 且返回 data.token",
        "request": {"method": "POST", "path": "/api/demo/login", "body": {"username": "demo", "password": "demo123"}},
        "extract": {"token": "$.data.token"},
        "assertions": [
            {"type": "status", "op": "eq", "value": 200},
            {"type": "jsonpath", "path": "$.data.token", "op": "exists"},
            {"type": "latency", "op": "lt", "value": 800},
        ],
    },
    {
        "id": "API-002", "kind": "api", "title": "密码错误返回 401", "priority": "P0",
        "category": "异常", "design_method": "错误推测", "preconditions": "无",
        "manual_steps": ["提交错误密码"], "expected_text": "401",
        "request": {"method": "POST", "path": "/api/demo/login", "body": {"username": "demo", "password": "bad"}},
        "assertions": [{"type": "status", "op": "eq", "value": 401}],
    },
    {
        "id": "API-003", "kind": "api", "title": "size=0 超出下界返回 400", "priority": "P1",
        "category": "边界", "design_method": "边界值分析", "preconditions": "无",
        "manual_steps": ["请求 products size=0"], "expected_text": "400",
        "request": {"method": "GET", "path": "/api/demo/products", "query": {"size": 0}},
        "assertions": [{"type": "status", "op": "eq", "value": 400}],
    },
    {
        "id": "API-004", "kind": "api", "title": "未带 token 下单返回 401", "priority": "P0",
        "category": "安全", "design_method": "安全校验", "preconditions": "无 token",
        "manual_steps": ["不带 Authorization 下单"], "expected_text": "401",
        "request": {"method": "POST", "path": "/api/demo/orders", "body": {"product_id": 1, "qty": 1}},
        "assertions": [{"type": "status", "op": "eq", "value": 401}],
    },
    {
        "id": "API-005", "kind": "api", "title": "带 token 下单成功且金额正确", "priority": "P0",
        "category": "功能", "design_method": "场景法", "preconditions": "已登录",
        "manual_steps": ["登录拿到 token", "下单 product_id=1 qty=2", "校验金额"],
        "expected_text": "200 且 amount=798",
        "request": {"method": "POST", "path": "/api/demo/orders",
                    "headers": {"Authorization": "Bearer {{token}}", "Content-Type": "application/json"},
                    "body": {"product_id": 1, "qty": 2}},
        "assertions": [
            {"type": "status", "op": "eq", "value": 200},
            {"type": "jsonpath", "path": "$.data.amount", "op": "eq", "value": 798},
            {"type": "schema", "fields": ["$.data.order_id", "$.data.product"]},
        ],
    },
    {
        "id": "API-006", "kind": "api", "title": "qty=100 超出上界返回 400", "priority": "P1",
        "category": "边界", "design_method": "边界值分析", "preconditions": "已登录",
        "manual_steps": ["下单 qty=100"], "expected_text": "400",
        "request": {"method": "POST", "path": "/api/demo/orders",
                    "headers": {"Authorization": "Bearer {{token}}"},
                    "body": {"product_id": 1, "qty": 100}},
        "assertions": [{"type": "status", "op": "eq", "value": 400}],
    },
]

if __name__ == "__main__":
    run = api_runner.run_suite(CASES, {"base_url": BASE})
    print(f"通过 {run['passed']}/{run['total']} · {run['pass_rate']}% · {run['duration_ms']}ms")
    for r in run["results"]:
        tag = "PASS" if r["passed"] else "FAIL"
        print(" ", r["case"]["id"], tag, r.get("status_code"), r["latency_ms"], "ms", r.get("error", ""))
        for a in r.get("assertions", []):
            if not a["ok"]:
                print("     ✗", a["desc"], "期望", a["expected"], "实际", a["actual"])
    sys.exit(0 if run["passed"] == run["total"] else 1)

