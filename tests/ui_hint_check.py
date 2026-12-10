"""A1/A2b 前端提示条的浏览器自测：截图 + 断言显隐。

跑法：python tests/ui_hint_check.py [http://127.0.0.1:8600]
"""
from __future__ import annotations

import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
SHOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "shots"
SHOT.mkdir(parents=True, exist_ok=True)
ok = True


def check(name: str, cond: bool, extra: str = "") -> None:
    global ok
    ok = ok and cond
    print(("  ✓ " if cond else "  ✗ ") + name + (f"  [{extra}]" if extra and not cond else ""))


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN").new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE, wait_until="domcontentloaded")
    pg.wait_for_selector("#api-target", timeout=10000)

    # 1) 登录类描述 + 空测试数据 → 黄条出现
    pg.fill("#api-target", "POST /auth/login JSON {username,password}，失败 401")
    pg.fill("#api-data", "")
    pg.dispatch_event("#api-data", "input")
    pg.dispatch_event("#api-target", "input")
    vis = pg.is_visible("#api-data-warn")
    check("清空测试数据 → 黄条出现", vis)
    pg.screenshot(path=str(SHOT / "a1-data-warn.png"), full_page=False)

    # 2) 填上账号密码 → 黄条消失
    pg.fill("#api-data", "username=demo\npassword=demo123")
    pg.dispatch_event("#api-data", "input")
    check("填回 username/password → 黄条消失", not pg.is_visible("#api-data-warn"))

    # 3) ≥3 条接口路径 → 拆模块提示出现
    pg.fill("#api-target", "POST /auth/login\nGET /products\nPOST /orders")
    pg.dispatch_event("#api-target", "input")
    check("3 条接口路径 → 拆模块提示出现", pg.is_visible("#api-split-hint"))
    pg.screenshot(path=str(SHOT / "a2-split-hint.png"), full_page=False)

    # 4) 单接口短描述 → 不提示
    pg.fill("#api-target", "GET /health 返回 200")
    pg.dispatch_event("#api-target", "input")
    check("单接口短描述 → 不提示", not pg.is_visible("#api-split-hint"))

    check("无 JS 运行错误", not errs, "；".join(errs[:3]))
    b.close()

print("结果：", "全部通过" if ok else "有失败")
sys.exit(0 if ok else 1)
