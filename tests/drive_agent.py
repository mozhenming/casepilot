"""用真实浏览器验证「浏览器代理」面板：启动会话 → 时间线出帧 → 停止 → 截图。

跑法：python tests/drive_agent.py   （需 8601 或 8600 服务在跑）
产物：data/screenshots/agent-panel.png、agent-stopped.png、drive_agent.log
"""
from __future__ import annotations

import pathlib
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8601"
OUT = ROOT / "data" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "drive_agent.log"


def log(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


def launch(p):
    for ch in ("msedge", "chrome", None):
        try:
            if ch:
                return p.chromium.launch(headless=True, channel=ch)
            return p.chromium.launch(headless=True)
        except Exception:
            continue
    raise RuntimeError("没有浏览器")


def main() -> int:
    LOG.write_text("", encoding="utf-8")
    with sync_playwright() as p:
        b = launch(p)
        page = b.new_context(viewport={"width": 1512, "height": 950}, locale="zh-CN").new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(BASE + "/", wait_until="domcontentloaded")
        log("opened index")

        page.click('button[data-view="agent"]')
        log("switched to agent view")
        page.fill("#agent-url", "/demo/shop")
        page.fill("#agent-max-steps", "4")
        page.click("#agent-btn")
        log("clicked start")

        ok = False
        for _ in range(40):
            page.wait_for_timeout(1000)
            n = page.locator("#agent-timeline .tl").count()
            if n >= 2:
                ok = True
                break
        log(f"timeline frames: {page.locator('#agent-timeline .tl').count()}")
        page.screenshot(path=str(OUT / "agent-panel.png"), full_page=True)

        page.click("#agent-stop-btn")
        log("clicked stop")
        page.wait_for_timeout(6000)
        badge = page.locator("#agent-mode-badge").inner_text()
        log(f"badge after stop: {badge}")
        page.screenshot(path=str(OUT / "agent-stopped.png"), full_page=True)
        log(f"page errors: {errors or 'none'}")
        b.close()
        log("DONE" if ok else "NO-FRAMES")
        return 0 if ok and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
