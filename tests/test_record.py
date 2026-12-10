"""录制模式的端到端验证：开 headed 会话 → 用 CDP 连上去真点几下 → 停止 → 检查录到的动作。

依赖：服务端启动时设了 CP_DEBUG_PORT=9333（只有测试才开）。
跑法：python tests/test_record.py [base]
"""
from __future__ import annotations

import sys
import time

import httpx
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
PORT = 9333


def main() -> int:
    with httpx.Client(timeout=60, trust_env=False) as c:
        c.post(f"{BASE}/api/agent/start", json={
            "url": "/demo/shop", "mode": "record", "max_seconds": 45}).raise_for_status()
        sid = c.get(f"{BASE}/api/agent/sessions").json()["sessions"][0]["session_id"]
        print("录制会话：", sid)

    # 等 headed 浏览器把调试端口开起来
    cd = None
    with sync_playwright() as p:
        for _ in range(20):
            try:
                cd = p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
                break
            except Exception:
                time.sleep(1)
        if cd is None:
            print("连不上调试端口，录制模式没把浏览器拉起来")
            return 1
        ctx = cd.contexts[0]
        page = ctx.pages[0]
        page.wait_for_timeout(1200)
        page.fill("input[name=username]", "demo") if page.locator("input[name=username]").count() \
            else page.locator("input").first.fill("demo")
        page.wait_for_timeout(500)
        page.locator("input[type=password]").first.fill("demo123")
        page.wait_for_timeout(500)
        page.get_by_role("button", name="登录").click()
        page.wait_for_timeout(2500)
        cd.close()

    with httpx.Client(timeout=60, trust_env=False) as c:
        st = c.post(f"{BASE}/api/agent/stop", json={"session_id": sid}).json()
        time.sleep(2)
        state = c.get(f"{BASE}/api/agent/session/{sid}").json()
        acts = [(t["action"], t["target"], t.get("value", "")) for t in state["trace"]]
        print(f"状态={state['status']} 录制动作 {len(acts)} 条")
        for a in acts:
            print("  ", a)
        code = c.post(f"{BASE}/api/agent/export_script", json={"session_id": sid}).text
        assert "fill(page" in code or "click(page" in code, "导出脚本里没有录到的动作"
        print("导出脚本包含录制的 fill/click：是")
        assert len(acts) >= 2, "没录到动作"
        print("录制模式端到端通过")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())


