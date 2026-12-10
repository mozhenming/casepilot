"""生成交付用截图：流量导入 → 分层断言 → 执行报告 → 四个视图。

不依赖模型额度：用例来自真实请求固化的 HAR。
跑法：python scripts/make_screenshots.py [base]        产物在 data/screenshots/deliver-*.png
"""
from __future__ import annotations

import json
import pathlib
import sys

import httpx
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
DEMO = "http://127.0.0.1:8600"
OUT = ROOT / "data" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def build_har() -> pathlib.Path:
    """抓真实请求/响应，拼成浏览器同款 HAR（只留接口，不要静态资源）。"""
    entries = []
    with httpx.Client(timeout=20, trust_env=False) as c:
        r1 = c.post(DEMO + "/api/demo/login", json={"username": "demo", "password": "demo123"})
        r2 = c.get(DEMO + "/api/demo/products")
        for method, url, body, resp, reqh in (
            ("POST", DEMO + "/api/demo/login", {"username": "demo", "password": "demo123"}, r1,
             [{"name": "Content-Type", "value": "application/json"},
              {"name": "Authorization", "value": "Bearer demo-token-123"}]),
            ("GET", DEMO + "/api/demo/products", None, r2,
             [{"name": "Content-Type", "value": "application/json"}]),
        ):
            entries.append({
                "request": {"method": method, "url": url, "headers": reqh,
                            "postData": {"text": json.dumps(body)} if body else {}},
                "response": {"status": resp.status_code,
                             "content": {"mimeType": "application/json", "text": resp.text}},
            })
    har = {"log": {"version": "1.2", "entries": entries}}
    p = ROOT / "data" / "demo-trace.har"
    p.write_text(json.dumps(har, ensure_ascii=False), encoding="utf-8")
    return p


def launch(p):
    for ch in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(headless=True, channel=ch) if ch else p.chromium.launch(headless=True)
        except Exception:
            continue
    raise RuntimeError("没有可用浏览器")


def main() -> int:
    har = build_har()
    print("HAR:", har.name, har.stat().st_size, "bytes")
    with sync_playwright() as p:
        b = launch(p)
        ctx = b.new_context(viewport={"width": 1512, "height": 950}, locale="zh-CN")
        page = ctx.new_page()
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "deliver-1-workbench.png"))
        print("1 首屏工作台")

        page.set_input_files("#api-har", str(har))
        page.wait_for_timeout(1500)
        cases_panel = page.locator("#api-cases-panel")
        cases_panel.scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        cases_panel.screenshot(path=str(OUT / "deliver-2-cases.png"))
        print("2 流量固化的用例表")

        page.click("#api-run-btn")
        page.wait_for_timeout(6000)
        panel = page.locator("#api-result-panel")
        panel.scroll_into_view_if_needed()
        try:
            page.evaluate("""() => {
              const d = document.querySelector('#api-result-panel details.case-row');
              if (d) d.open = true;
            }""")
        except Exception:
            pass
        page.wait_for_timeout(500)
        panel.screenshot(path=str(OUT / "deliver-3-result.png"))
        print("3 执行结果（含分层断言）")

        report = page.locator("a.btn.primary[href^='/reports/']").first.get_attribute("href")
        page.goto(BASE + report, wait_until="domcontentloaded")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "deliver-4-report.png"))
        print("4 HTML 报告", report)

        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.click('button[data-view="agent"]')
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "deliver-5-agent.png"))
        page.click('button[data-view="history"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "deliver-6-history.png"))
        print("5/6 代理面板与执行历史")
        print("page errors:", errs or "none")
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

