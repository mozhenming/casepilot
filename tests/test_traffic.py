"""流量转用例 + 断言分层的端到端自测（对运行中的服务发请求）。

跑法：python tests/test_traffic.py [http://127.0.0.1:8600]
"""
from __future__ import annotations

import json
import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
DEMO = "http://127.0.0.1:8600"

SAMPLES = [
    {"method": "POST", "url": DEMO + "/api/demo/login", "status": 200,
     "headers": {"Content-Type": "application/json", "Authorization": "Bearer abc123"},
     "request_body": json.dumps({"username": "demo", "password": "demo123"}),
     "body": json.dumps({"code": 0, "data": {"token": "t-123", "user": {"name": "demo"}}})},
    {"method": "GET", "url": DEMO + "/api/demo/products", "status": 200, "headers": {},
     "body": json.dumps({"total": 3, "page": 1, "items": [
         {"id": 1, "name": "机械键盘 K87", "price": 399, "stock": 100},
         {"id": 2, "name": "人体工学椅", "price": 1299, "stock": 3},
         {"id": 3, "name": "4K 显示器", "price": 1899, "stock": 0}]})},
    {"method": "GET", "url": DEMO + "/static/app.css", "status": 200, "headers": {}, "body": ""},
]


def main() -> int:
    with httpx.Client(timeout=60, trust_env=False) as c:
        r = c.post(f"{BASE}/api/import_traffic", json=SAMPLES)
        r.raise_for_status()
        out = r.json()
        print(f"导入：{out['count']} 条用例，跳过 {out['skipped']} 条静态资源")
        for case in out["cases"]:
            auth = case["request"]["headers"].get("Authorization")
            lv = sorted({a.get("level") for a in case["assertions"]})
            print(f"  {case['id']} {case['title']} 断言层 {lv} auth={auth}")
        assert out["count"] == 2, "静态资源没被跳过"
        assert all(a == "{{auth}}" for c2 in out["cases"] for k, a in c2["request"]["headers"].items()
                   if k.lower() == "authorization"), "敏感头没脱敏"

        run = c.post(f"{BASE}/api/run", json={"kind": "api", "cases": out["cases"], "base_url": DEMO}).json()["run"]
        print(f"执行：{run['passed']}/{run['total']} 通过，断言分层 {run['levels']}，L4+ 用例 {run['deep_cases']}")
        for res in run["results"]:
            deep = max((a.get("level", 0) for a in res.get("assertions", [])), default=0)
            print(f"  {res['case']['id']} {'通过' if res['passed'] else '失败'} 最深 L{deep} 状态码 {res.get('status_code')}")
        assert run["total"] == 2
        assert run["passed"] == 2, "真实流量固化的用例应该全通过"
        assert run["levels"]["L1"] >= 2 and run["levels"]["L3"] >= 2, "分层计数不对"
        assert run["levels"]["L4"] >= 1 and run["levels"]["L5"] >= 1, "L4/L5 没生成"
        print("流量导入 + 分层断言 全部通过")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

