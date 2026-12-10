"""界面执行引擎：Playwright 真跑浏览器 + 每步截图 + 定位失败自愈。

设计取舍（评审要能讲清楚）：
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


_LOGIN_TARGET_WORDS = ("密码", "password", "pass", "用户名", "账号", "account", "user", "login")


def _step_text(s: dict) -> str:
    return (str(s.get("target") or "") + " " + str(s.get("selector") or "")).lower()


def _is_login_step(s: dict) -> bool:
    act = s.get("action")
    txt = _step_text(s)
    if act == "click" and any(w in txt for w in ("登录", "login", "sign in", "signin")):
        return True
    if act == "fill" and any(w in txt for w in ("密码", "password")):
        return True
    if act == "fill" and any(w in txt for w in ("用户名", "账号", "手机号", "user", "account")):
        return True
    return False


def _login_key(case: dict, base_url: str) -> str:
    user = pwd = ""
    for s in case.get("ui_steps") or []:
        txt = _step_text(s)
        if s.get("action") != "fill":
            continue
        if any(w in txt for w in ("密码", "password")):
            pwd = str(s.get("value", ""))
        elif any(w in txt for w in ("用户名", "账号", "手机号", "user", "account")):
            user = str(s.get("value", ""))
    return f"{base_url}|{user}|{pwd}" if (user or pwd) else ""


def _can_skip_login(case: dict) -> bool:
    """只有「登录只是前置」的用例才跳过登录；纯登录用例（断言登录成功/错误提示）必须完整跑。"""
    steps = case.get("ui_steps") or []
    if not any(_is_login_step(s) for s in steps):
        return False
    expects = [str(s.get("value", "")) for s in steps if str(s.get("action", "")).startswith("expect")]
    return any(not any(w in v for w in ("登录", "欢迎", "退出", "注册", "密码", "账号")) for v in expects)


def _restore_state(ctx, state: dict) -> bool:
    try:
        cookies = state.get("cookies") or []
        if cookies:
            ctx.add_cookies(cookies)
        for origin in state.get("origins") or []:
            items = origin.get("localStorage") or []
            if not items:
                continue
            pg = ctx.new_page()
            try:
                pg.goto(origin.get("origin", ""), wait_until="domcontentloaded", timeout=8000)
                pg.evaluate("(items) => { for (const it of items) localStorage.setItem(it.name, it.value); }", items)
            finally:
                pg.close()
        return True
    except Exception:
        return False


def _state_has_credentials(state: dict) -> bool:
    """登录态是否真的落在 cookie / localStorage 里。

    像 CasePilot 自带的 demo 商城是纯前端内存变量（刷新即掉线），跳过一次登录后
    下一条用例 goto 一刷新就退回登录页，再去点「结算」必然找不到元素。所以只有
    登录态能跨页面存活（有 cookie 或非空 localStorage）时才允许跳过登录。
    """
    if state.get("cookies"):
        return True
    for origin in state.get("origins") or []:
        if origin.get("localStorage"):
            return True
    return False


def run_suite(cases: list, base_url: str, run_id: str | None = None, headless: bool | None = None) -> dict:
    run_id = run_id or time.strftime("ui-%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    results = []
    auth_states: dict[str, dict] = {}
    reused = 0
    t0 = time.time()
    with sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport=config.VIEWPORT, locale="zh-CN",
                                  user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) CasePilot/2.0")
        for idx, case in enumerate(cases, 1):
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.on("dialog", lambda d: d.accept())
            run_case_obj = case
            key = _login_key(case, base_url)
            if config.AUTH_REUSE and key and key in auth_states and _can_skip_login(case):
                # 同一个 context 内 cookie/localStorage 本来就是共享的，直接跳过登录步骤即可，
                # 不再重复 restore（那会多付一次页面加载，把省下的时间吃回去）。
                steps = [s for s in case.get("ui_steps") or [] if not _is_login_step(s)]
                run_case_obj = {**case, "ui_steps": steps, "login_reused": True}
                reused += 1
            try:
                res = run_case(page, run_case_obj, base_url, run_id, idx)
                res["case"] = case  # 报告里仍展示原始用例
                if config.AUTH_REUSE and key and res.get("passed") and not case.get("login_reused"):
                    try:
                        state = ctx.storage_state()
                        if _state_has_credentials(state):
                            auth_states[key] = state
                    except Exception:
                        pass
                results.append(res)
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
        "login_reused": reused,
        "results": results,
    }

