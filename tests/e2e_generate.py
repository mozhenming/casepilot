"""端到端：调模型生成 -> 执行 -> 报告。用于验收，不参与线上逻辑。"""
import json
import pathlib
import sys
import time

import httpx

BASE = "http://127.0.0.1:8600"
OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "e2e"
OUT.mkdir(parents=True, exist_ok=True)


def post(path, body, timeout=420):
    with httpx.Client(trust_env=False, timeout=timeout) as c:
        r = c.post(BASE + path, json=body)
    if r.status_code >= 400:
        raise RuntimeError(f"{path} -> {r.status_code}: {r.text[:300]}")
    return r.json()


def main():
    stamp = time.strftime("%H%M%S")
    summary = {}

    # 1. 接口：生成
    t = time.time()
    api = post("/api/generate", {
        "kind": "api",
        "target": "POST /api/demo/login JSON {username, password} 成功 200 返回 data.token；失败 401\n"
                  "POST /api/demo/orders 需要 Authorization: Bearer <token>，JSON {product_id:int, qty:int(1-99)}，"
                  "库存不足 409，商品不存在 404\nGET /api/demo/products?q=&size=(1-50)",
        "intent": "覆盖登录鉴权、token 传递、参数边界、库存与 404 分支",
        "count": 6,
        "test_data": "username=demo\npassword=demo123\nproduct_id=1",
        "base_url": BASE,
    })
    (OUT / f"api-cases-{stamp}.json").write_text(json.dumps(api, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[api] 生成 {len(api['cases'])} 条，{time.time()-t:.1f}s，警告 {api['warnings']}")

    run = post("/api/run", {"kind": "api", "cases": api["cases"], "base_url": BASE})
    print(f"[api] 执行 {run['run']['passed']}/{run['run']['total']}，报告 {run['report_url']}")
    for r in run["run"]["results"]:
        print("   ", r["case"]["id"], "PASS" if r["passed"] else "FAIL", r.get("status_code"),
              (r.get("attribution") or {}).get("label"))
    summary["api"] = {"cases": len(api["cases"]), "passed": run["run"]["passed"], "total": run["run"]["total"],
                      "report": run["report_url"]}

    # 2. 界面：生成 + 执行
    t = time.time()
    ui = post("/api/generate", {
        "kind": "ui",
        "target": "/demo/shop",
        "intent": "登录成功进商品页、密码错误提示、空购物车结算提示、搜索商品",
        "count": 4,
        "refs": "密码错误提示：用户名或密码错误；下单成功提示包含「下单成功」",
        "test_data": "username=demo\npassword=demo123\nwrong_password=111111\nkeyword=键盘",
    })
    (OUT / f"ui-cases-{stamp}.json").write_text(json.dumps(ui, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[ui] 生成 {len(ui['cases'])} 条，{time.time()-t:.1f}s，警告 {ui['warnings']}")

    urun = post("/api/run", {"kind": "ui", "cases": ui["cases"], "base_url": BASE}, timeout=420)
    print(f"[ui] 执行 {urun['run']['passed']}/{urun['run']['total']}，自愈 {urun['run'].get('heals')}，报告 {urun['report_url']}")
    for r in urun["run"]["results"]:
        print("   ", r["case"]["id"], "PASS" if r["passed"] else "FAIL", r.get("error", "")[:80])
    summary["ui"] = {"cases": len(ui["cases"]), "passed": urun["run"]["passed"], "total": urun["run"]["total"],
                     "heals": urun["run"].get("heals"), "report": urun["report_url"]}

    # 3. Agent 探索
    t = time.time()
    agent = post("/api/ui/agent", {
        "url": "/demo/shop",
        "goal": "用 demo/demo123 登录，确认页面出现「欢迎，demo」",
        "max_steps": 6,
    }, timeout=420)
    print(f"[agent] passed={agent['passed']} 用了 {agent['steps_used']} 步 {time.time()-t:.1f}s：{agent['summary'][:80]}")
    summary["agent"] = {"passed": agent["passed"], "steps": agent["steps_used"], "summary": agent["summary"]}

    # 4. 导出可用性
    for fmt in ("xlsx", "md", "pytest", "playwright"):
        with httpx.Client(trust_env=False, timeout=60) as c:
            r = c.post(BASE + "/api/export", json={"format": fmt, "cases": api["cases"] + ui["cases"]})
        print(f"[export] {fmt} -> {r.status_code} {len(r.content)} bytes")

    st = httpx.get(BASE + "/api/stats", timeout=20, trust_env=False).json()
    print("[stats]", st["runs"], "runs, avg", st["avg_rate"])
    summary["stats"] = st
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("E2E FAILED:", e)
        sys.exit(1)



