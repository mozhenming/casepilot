"""用真实浏览器驱动前端跑一遍完整流程（同时验证前端 JS 没坏）。"""
import pathlib
import sys
from playwright.sync_api import sync_playwright

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_context(viewport={"width": 1440, "height": 1100}, locale="zh-CN").new_page()
        pg.goto("http://127.0.0.1:8600/", wait_until="networkidle")
        pg.click("text=填入示例")
        pg.wait_for_timeout(300)
        pg.click("#api-gen-btn")
        pg.wait_for_selector("#api-case-actions", state="visible", timeout=400000)
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(OUT / "ui-api-cases.png"), full_page=True)
        print("cases:", pg.inner_text("#api-case-count"))
        pg.click("#api-run-btn")
        pg.wait_for_selector("#api-result a.btn", timeout=120000)
        pg.wait_for_timeout(800)
        pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(OUT / "ui-api-result.png"), full_page=True)
        print("report:", pg.get_attribute("#api-result a.btn", "href"))
        b.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("DRIVE FAILED:", e)
        sys.exit(1)

