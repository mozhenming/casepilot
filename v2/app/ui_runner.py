"""界面执行引擎：Playwright 真跑浏览器 + 每步截图 + 定位失败自愈。

设计取舍（面试要能讲清楚）：
- 不把选择器写死在用例里：用例写「语义目标」，运行时解析成 DOM，页面小改版不至于整套挂掉
- 解析失败先本地启发式，再让模型在「可交互元素快照」里挑（成本低、可解释），不是让模型猜坐标
- 每步截图落盘，报告里是时间轴 + 截图，失败能一眼看到当时页面长什么样
"""
from __future__ import annotations

import re
import time
import uuid

from playwright.sync_api import sync_playwright

from . import config, ui_resolver
from .attribution import classify_ui_failure


def launch(p):
    """优先用本机 Edge/Chrome，免下载内核；都失败再退 chromium。"""
    last = None
    for ch in config.BROWSER_CHANNELS:
        try:
            kw = {"headless": config.HEADLESS, "args": ["--disable-blink-features=AutomationControlled"]}
            if ch:
                kw["channel"] = ch
            b = p.chromium.launch(**kw)
            b._cp_channel = ch or "chromium"  # type: ignore[attr-defined]
            return b
        except Exception as e:
            last = e
    raise RuntimeError(f"浏览器启动失败：{last}")


def _shot(page, run_id: str, name: str) -> str:
    d = config.SHOT_DIR / run_id
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{name}.jpg"
    try:
        page.screenshot(path=str(path), type="jpeg", quality=72, full_page=False)
        return str(path)
    except Exception:
        return ""


def _abs(base: str, url: str) -> str:
    if not url:
        return base
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return base.rstrip("/") + "/" + url.lstrip("/")


def _norm_text(s: str) -> str:
    """比对页面文案时忽略空格与中英文标点差异（模型常把「，」写成「,」）。"""
    s = str(s or "").lower()
    for a, b in (("，", ","), ("。", "."), ("：", ":"), ("！", "!"), ("？", "?"), ("（", "("), ("）", ")"), ("、", ",")):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)


def run_case(page, case: dict, base_url: str, run_id: str, idx: int) -> dict:
    steps, timeline = case.get("ui_steps") or [], []
    passed, heals, err = True, 0, ""
    started = time.time()
    for i, step in enumerate(steps, 1):
        action, target = step.get("action"), step.get("target", "")
        value = step.get("value", "")
        entry = {"i": i, "action": action, "target": target, "value": str(value)[:60], "ok": True,
                 "note": "", "ms": 0, "shot": ""}
        t0 = time.time()
        try:
            if action == "goto":
                page.goto(_abs(base_url, step.get("url") or value or "/"), wait_until="domcontentloaded", timeout=20000)
                entry["note"] = page.url
            elif action == "wait":
                if isinstance(value, (int, float)) or str(value).isdigit():
                    page.wait_for_timeout(int(float(value)))
                else:
                    page.wait_for_selector(str(value), timeout=8000)
            elif action == "screenshot":
                entry["note"] = "手动留档"
            elif action in ("expect_text", "expect_url"):
                if action == "expect_text":
                    body = page.locator("body").inner_text(timeout=5000)
                    if _norm_text(value) not in _norm_text(body):
                        raise AssertionError(f"页面没有出现「{value}」")
                else:
                    if str(value) not in page.url:
                        raise AssertionError(f"当前 URL 不含「{value}」，实际 {page.url}")
            else:
                loc, how, conf = ui_resolver.resolve(page, target, step.get("selector"))
                if how in ("ai", "heuristic-weak"):
                    heals += 1
                    entry["note"] = f"自愈定位({how} {conf})"
                if loc is None and action == "expect_visible":
                    try:  # 兜底：断言「某段文案可见」时，直接按可见文字找
                        cand = page.get_by_text(target, exact=False).first
                        if cand.count() > 0:
                            loc, how = cand, "text"
                    except Exception:
                        pass
                if loc is None:
                    raise RuntimeError(f"页面上找不到元素：{target or step.get('selector')}")
                if action == "fill":
                    loc.fill(str(value), timeout=8000)
                elif action == "click":
                    loc.click(timeout=8000)
                elif action == "press":
                    loc.press(str(value), timeout=8000)
                elif action == "select":
                    loc.select_option(str(value), timeout=8000)
                elif action == "hover":
                    loc.hover(timeout=8000)
                elif action == "expect_visible":
                    if not loc.is_visible():
                        raise AssertionError(f"元素不可见：{target}")
                elif action == "scroll":
                    page.mouse.wheel(0, int(float(value) or 600))
                else:
                    raise RuntimeError(f"未知动作 {action}")
            page.wait_for_timeout(180)  # 给前端渲染留一拍，截图更准
            entry["ok"] = True
        except Exception as e:
            passed = False
            entry["ok"] = False
            entry["note"] = f"{type(e).__name__}: {str(e).splitlines()[0][:140]}"
            err = entry["note"]
        entry["ms"] = int((time.time() - t0) * 1000)
        entry["shot"] = _shot(page, run_id, f"c{idx}_s{i}")
        timeline.append(entry)
        if not entry["ok"]:
            break
    return {
        "case": case,
        "passed": passed,
        "timeline": timeline,
        "heals": heals,
        "duration_ms": int((time.time() - started) * 1000),
        "error": err,
        "final_url": page.url,
        "attribution": classify_ui_failure(case, {"passed": passed, "error": err,
                                                  "timeline": timeline, "final_url": page.url}),
    }


def run_suite(cases: list, base_url: str, run_id: str | None = None, headless: bool | None = None) -> dict:
    run_id = run_id or time.strftime("ui-%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    results = []
    t0 = time.time()
    with sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport=config.VIEWPORT, locale="zh-CN",
                                  user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) CasePilot/2.0")
        for idx, case in enumerate(cases, 1):
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.on("dialog", lambda d: d.accept())
            try:
                results.append(run_case(page, case, base_url, run_id, idx))
            except Exception as e:
                results.append({"case": case, "passed": False, "timeline": [], "error": f"{type(e).__name__}: {e}",
                                "attribution": {"label": "环境问题", "confidence": 0.6, "reason": str(e)[:120]}})
            finally:
                page.close()
        try:
            ctx.close()
            browser.close()
        except Exception:
            pass
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    return {
        "kind": "ui",
        "run_id": run_id,
        "base_url": base_url,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0.0,
        "duration_ms": int((time.time() - t0) * 1000),
        "heals": sum(r.get("heals", 0) for r in results),
        "results": results,
    }

