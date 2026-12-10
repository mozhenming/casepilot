"""B3 基准：3 条「登录只是前置」的界面用例，对比登录态复用开关的总耗时。

跑法：python tests/bench_login_reuse.py [http://127.0.0.1:8700]
输出：关/开两组总耗时与降幅（真实测量，不修饰）。
"""
from __future__ import annotations

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import config, ui_runner  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8700"


def case(title: str, final_click: str, final_selector: str, expect: str) -> dict:
    return {
        "id": title, "title": title,
        "ui_steps": [
            {"action": "goto", "url": "/"},
            {"action": "click", "target": "登录 / 注册", "selector": "#auth-btn"},
            {"action": "fill", "target": "用户名", "selector": "#f-user", "value": "demo"},
            {"action": "fill", "target": "密码", "selector": "#f-pass", "value": "demo123"},
            {"action": "click", "target": "登录", "selector": "#auth-submit"},
            {"action": "wait", "value": 600},
            {"action": "click", "target": final_click, "selector": final_selector},
            {"action": "wait", "value": 600},
            {"action": "expect_text", "target": "页面", "value": expect},
        ],
    }


CASES = [
    case("登录后查看购物车", "购物车", "#cart-btn", "购物车"),
    case("登录后查看订单", "我的订单", "#orders-btn", "我的订单"),
    case("登录后查看购物车详情", "购物车", "#cart-btn", "购物车"),
]


def login_ms(results: list) -> int:
    """统计时间线里「登录相关步骤」的耗时（用来解释总耗时降幅为什么小于登录块降幅）。"""
    total = 0
    for r in results:
        for s in r.get("timeline") or []:
            tgt = str(s.get("target") or "")
            if s.get("action") in ("fill", "click") and any(w in tgt for w in ("登录", "用户名", "密码")):
                total += int(s.get("ms") or 0)
    return total


def run_off() -> tuple[float, int, int, int]:
    """基线：每条用例一个全新 context（完全没有登录态复用），每条都真跑登录。"""
    from playwright.sync_api import sync_playwright
    t0 = time.time()
    passed = 0
    results: list[dict] = []
    with sync_playwright() as p:
        browser = ui_runner.launch(p)
        for i, c in enumerate(CASES, 1):
            ctx = browser.new_context(viewport=config.VIEWPORT, locale="zh-CN")
            page = ctx.new_page()
            page.set_default_timeout(10000)
            try:
                res = ui_runner.run_case(page, c, BASE, "bench-off", i)
                results.append(res)
                if res.get("passed"):
                    passed += 1
            finally:
                page.close()
                ctx.close()
        browser.close()
    return int((time.time() - t0) * 1000), 0, passed, login_ms(results)


def run_on() -> tuple[float, int, int, int]:
    """优化：同一 context + 登录态复用（跳过登录步骤）。"""
    config.AUTH_REUSE = True
    t0 = time.time()
    out = ui_runner.run_suite(CASES, BASE, headless=True)
    ms = int((time.time() - t0) * 1000)
    passed = sum(1 for r in out["results"] if r["passed"])
    return ms, out.get("login_reused", 0), passed, login_ms(out["results"])


def main() -> int:
    config.AUTH_REUSE = False
    off_ms, _, off_ok, off_login = run_off()
    on_ms, reused, on_ok, on_login = run_on()
    print(f"复用关：{off_ms}ms（{off_ok}/{len(CASES)} 通过），登录相关步骤 {off_login}ms")
    print(f"复用开：{on_ms}ms（{on_ok}/{len(CASES)} 通过，跳过登录 {reused} 条），登录相关步骤 {on_login}ms")
    cut = (off_ms - on_ms) / off_ms * 100 if off_ms else 0
    login_cut = (off_login - on_login) / off_login * 100 if off_login else 0
    print(f"总耗时降幅：{cut:.1f}%；登录块降幅：{login_cut:.1f}%")
    return 0 if on_ok == len(CASES) and off_ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
