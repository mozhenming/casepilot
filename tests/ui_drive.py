"""用真实浏览器驱动前端跑一遍完整流程（同时验证前端 JS 没坏）。

注意：后台任务会吞 stdout，所以本脚本把每一步状态写进 data/screenshots/drive.log，
判成功看产物文件，不要只看控制台。
"""
import pathlib
import sys

from playwright.sync_api import sync_playwright

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "drive.log"

TARGET = ("POST /api/demo/login\nJSON 参数：username(string，必填)，password(string，必填)\n"
          "成功：200 + {code:0,data:{token,username}}\n失败：400 参数缺失 / 401 用户名或密码错误\n\n"
          "GET /api/demo/products?q=&page=&size=（size 1-50）")


def log(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def main() -> None:
    LOG.write_text("", encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_context(viewport={"width": 1440, "height": 1080}, locale="zh-CN").new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto("http://127.0.0.1:8600/", wait_until="networkidle")
        log("opened index")

        pg.fill("#api-target", TARGET)
        pg.fill("#api-count", "4")
        pg.click("#api-gen-btn")
        log("clicked generate")
        pg.wait_for_selector("#api-case-actions", state="visible", timeout=420000)
        pg.wait_for_timeout(600)
        log("cases ready: " + pg.inner_text("#api-case-count"))
        pg.screenshot(path=str(OUT / "ui-api-cases.png"), full_page=True)

        pg.click("#api-run-btn")
        pg.wait_for_selector("#api-result a.btn", timeout=180000)
        pg.wait_for_timeout(1400)
        pg.screenshot(path=str(OUT / "ui-api-result.png"), full_page=True)
        log("report: " + (pg.get_attribute("#api-result a.btn", "href") or ""))

        pg.click('.nav button[data-view="history"]')
        pg.wait_for_timeout(1200)
        pg.screenshot(path=str(OUT / "ui-history.png"), full_page=True)
        log("history shot ok")
        if errs:
            log("JS ERRORS: " + " | ".join(errs[:5]))
        b.close()
    log("DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"DRIVE FAILED: {type(e).__name__}: {e}")
        sys.exit(1)
