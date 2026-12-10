"""探索式 Agent：给一句自然语言目标，让模型自己看页面、自己决定下一步。

和「编译式」的区别（也是给评审人讲的点）：
- 编译式：模型一次性产出可回放的步骤（快、稳、能进 CI），适合回归
- 探索式：模型边看边点（慢、贵、但零脚本），适合「没有用例、先摸一遍」的场景
两者共用同一套快照/执行原语，只是决策频率不同。
"""
from __future__ import annotations

import time
import uuid

from playwright.sync_api import sync_playwright

from . import config, llm, prompts, ui_resolver
from .ui_runner import _abs, _norm_text, _shot, launch


def run_goal(url: str, goal: str, max_steps: int = 8, base_url: str = "") -> dict:
    run_id = time.strftime("agent-%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    target_url = _abs(base_url or url, url)
    trace: list[dict] = []
    verdict = {"passed": None, "summary": ""}
    started = time.time()
    with sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport=config.VIEWPORT, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.on("dialog", lambda d: d.accept())
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            shot = _shot(page, run_id, "agent_0")
            trace.append({"step": 0, "action": "goto", "target": target_url, "ok": True, "note": "打开页面",
                          "shot": shot, "ms": 0})
            for step in range(1, max_steps + 1):
                snap = ui_resolver.snapshot(page)
                try:
                    data, meta = llm.chat(prompts.AGENT_SYSTEM, prompts.agent_user(goal, snap, trace, step),
                                          max_tokens=400, temperature=0.1)
                except Exception as e:
                    trace.append({"step": step, "action": "llm_error", "target": "", "ok": False,
                                  "note": str(e)[:120], "shot": "", "ms": 0})
                    break
                action = str(data.get("action", "")).strip().lower()
                thought = str(data.get("thought", ""))[:160]
                target_id = data.get("target_id")
                value = data.get("value", "")
                entry = {"step": step, "action": action, "target": "", "value": str(value)[:60],
                         "ok": True, "note": thought, "shot": "", "ms": 0}
                t0 = time.time()
                try:
                    if action == "finish":
                        verdict = {"passed": bool(data.get("passed")), "summary": str(data.get("summary", ""))[:300]}
                        entry["note"] = f"结论：{verdict['summary']}"
                        entry["shot"] = _shot(page, run_id, f"agent_{step}")
                        trace.append(entry)
                        break
                    if action == "goto":
                        page.goto(_abs(base_url or url, str(value)), wait_until="domcontentloaded", timeout=15000)
                    else:
                        el = next((e for e in snap if e["id"] == target_id), None)
                        if action == "expect_text":
                            body = page.locator("body").inner_text(timeout=4000)
                            if _norm_text(value) not in _norm_text(body):
                                raise AssertionError(f"页面没有「{value}」")
                        elif el is None and action != "press":
                            raise RuntimeError(f"模型给了不存在的元素 id={target_id}")
                        else:
                            loc = page.locator(f'[data-cp-id="{target_id}"]').first
                            if action == "click":
                                loc.click(timeout=6000)
                            elif action == "fill":
                                loc.fill(str(value), timeout=6000)
                            elif action == "press":
                                if el is not None:
                                    loc.press(str(value), timeout=6000)
                                else:
                                    page.keyboard.press(str(value))
                        entry["target"] = (el or {}).get("name", "") or (f"id={target_id}" if target_id is not None else "")
                    page.wait_for_timeout(220)
                except Exception as e:
                    entry["ok"] = False
                    entry["note"] = f"{thought} | 执行失败: {str(e).splitlines()[0][:100]}"
                entry["ms"] = int((time.time() - t0) * 1000)
                entry["shot"] = _shot(page, run_id, f"agent_{step}")
                trace.append(entry)
            else:
                verdict = {"passed": False, "summary": f"达到步数上限 {max_steps}，目标未确认达成"}
        finally:
            try:
                page.screenshot(path=str(config.SHOT_DIR / run_id / "agent_final.jpg"), type="jpeg", quality=72)
            except Exception:
                pass
            try:
                ctx.close()
                browser.close()
            except Exception:
                pass
    return {
        "run_id": run_id,
        "goal": goal,
        "url": target_url,
        "passed": verdict["passed"],
        "summary": verdict["summary"],
        "steps_used": len([t for t in trace if t["action"] != "goto"]),
        "duration_ms": int((time.time() - started) * 1000),
        "trace": trace,
    }
