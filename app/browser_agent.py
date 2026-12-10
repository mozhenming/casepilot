"""浏览器代理：会话式（start/stream/pause/resume/stop），两种模式。

goal   ：自然语言目标 → 每步「元素快照(+可选视觉描述) → 模型规划动作 → 执行 → 截图+理由」
record ：headed 真浏览器交用户手操，页面内注入监听器录制 click/fill/press，结束导出动作流

工程约束（踩过的坑）：
- Playwright 同步 API 只能在自己的线程里用 → 每个会话一个 worker 线程，路由只读写会话状态；
- SSE 只读会话缓冲，不碰 Playwright 对象；
- 每步截图压到宽 800 / JPEG q65 再 base64，避免面板带宽爆掉；
- 预算三限（步数/时长/估算 token）任一触顶就停，并说明停在哪里。
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import pathlib
import re
import threading
import time
import uuid

from playwright.sync_api import sync_playwright

from . import config, llm, prompts, safety, store, ui_resolver, vision
from .ui_runner import _abs, _norm_text, launch

log = logging.getLogger("casepilot")

SESSIONS: dict[str, "Session"] = {}

MAX_TOKENS_DEFAULT = int(60_000)


class Session:
    def __init__(self, *, url: str, goal: str, mode: str, readonly: bool,
                 allow_external: bool, max_steps: int, max_seconds: int, max_tokens: int):
        self.id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.url = url
        self.goal = goal
        self.mode = mode
        self.readonly = readonly
        self.allow_external = allow_external
        self.max_steps = max(1, min(max_steps, 40))
        self.max_seconds = max(10, min(max_seconds, 900))
        self.max_tokens = max(2000, min(max_tokens, 400_000))
        self.status = "idle"          # idle|running|paused|done|blocked|stopped|error|budget_exceeded
        self.events: list[dict] = []
        self.trace: list[dict] = []
        self.verdict = {"passed": None, "summary": ""}
        self.error = ""
        self.started_at = time.time()
        self.used_tokens = 0
        self.steps_used = 0
        self.vision_via = "dom"
        self._paused_sec = 0.0
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.dir = config.SHOT_DIR / self.id
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---------- 事件 ----------
    def elapsed(self) -> float:
        """已用时长：扣掉暂停时长——用户暂停看现场不该烧掉时长预算。"""
        return time.time() - self.started_at - self._paused_sec

    def emit(self, **kw) -> dict:
        ev = {"step": self.steps_used, "ts": round(self.elapsed(), 1),
              "status": self.status, "budget": self.budget(), **kw}
        with self._lock:
            self.events.append(ev)
        self.persist()
        return ev

    def budget(self) -> dict:
        return {"steps": [self.steps_used, self.max_steps],
                "seconds": [int(self.elapsed()), self.max_seconds],
                "tokens": [self.used_tokens, self.max_tokens]}

    def over_budget(self) -> str:
        if self.steps_used >= self.max_steps:
            return f"达到步数上限 {self.max_steps}"
        if self.elapsed() >= self.max_seconds:
            return f"达到时长上限 {self.max_seconds}s"
        if self.used_tokens >= self.max_tokens:
            return f"达到 token 预算 {self.max_tokens}"
        return ""

    def snapshot_state(self) -> dict:
        return {"session_id": self.id, "status": self.status, "url": self.url, "goal": self.goal,
                "mode": self.mode, "readonly": self.readonly, "steps_used": self.steps_used,
                "duration_ms": int(self.elapsed() * 1000), "budget": self.budget(),
                "verdict": self.verdict, "error": self.error, "vision_via": self.vision_via,
                "started_at": self.started_at, "archived": False, "trace": self.trace}

    def persist(self) -> None:
        """会话落库：服务重启后历史仍在（B4）。失败不影响主流程。"""
        try:
            store.save_agent_session(self.snapshot_state())
        except Exception:
            log.debug("会话落库失败（忽略）", exc_info=True)

    def wait_if_paused(self) -> None:
        if not self._resume.is_set():
            self.status = "paused"
            self.emit(action="pause", note="已暂停（暂停时长不计入预算）")
            t0 = time.time()
            self._resume.wait(timeout=self.max_seconds + 5)
            self._paused_sec += time.time() - t0
            if not self._stop.is_set():
                self.status = "running"
                self.emit(action="resume", note="继续")


def _shot(page, s: Session, name: str) -> tuple[str, str]:
    """保存原图 + 返回压缩后的 base64 缩略图（给面板用）。"""
    path = s.dir / f"{name}.jpg"
    try:
        page.screenshot(path=str(path), type="jpeg", quality=68, full_page=False)
        thumb = page.screenshot(type="jpeg", quality=58, scale="css")
        b64 = base64.b64encode(thumb).decode()
        return str(path), b64
    except Exception:
        return "", ""


def _launch(headless: bool):
    p = sync_playwright().start()
    last = None
    debug_port = os.getenv("CP_DEBUG_PORT", "").strip()
    for ch in config.BROWSER_CHANNELS:
        try:
            args = ["--disable-blink-features=AutomationControlled"]
            if debug_port:
                # 只在显式设了 CP_DEBUG_PORT 时开调试端口（给自动化测试连上去点，平时不开）
                args.append(f"--remote-debugging-port={debug_port}")
            kw = {"headless": headless, "args": args}
            if ch:
                kw["channel"] = ch
            return p, p.chromium.launch(**kw)
        except Exception as e:
            last = e
    p.stop()
    raise RuntimeError(f"浏览器启动失败：{last}")


def start(url: str, goal: str = "", mode: str = "goal", readonly: bool | None = None,
          allow_external: bool = False, max_steps: int = 12, max_seconds: int = 180,
          max_tokens: int = MAX_TOKENS_DEFAULT, base_url: str = "") -> dict:
    raw = (url or "").strip()
    # 先判原始地址：带协议/盘符的一律按原样校验，绝不拼接成 http 前缀绕过白名单
    if "://" in raw or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", raw):
        safety.check_scheme(raw)
        target = raw
    else:
        target = _abs(base_url or config.DEFAULT_ENV["base_url"], raw)
    local = safety.check_target(target, allow_external=allow_external)
    ro = (not local) if readonly is None else bool(readonly)
    s = Session(url=target, goal=goal, mode=mode, readonly=ro, allow_external=allow_external,
                max_steps=max_steps, max_seconds=max_seconds, max_tokens=max_tokens)
    SESSIONS[s.id] = s
    fn = _run_record if mode == "record" else _run_goal
    s._thread = threading.Thread(target=fn, args=(s,), daemon=True, name=f"agent-{s.id}")
    s._thread.start()
    return {"session_id": s.id, "status": "running", "readonly": ro, "vision": vision.status()}


def get(sid: str) -> Session | None:
    return SESSIONS.get(sid)


def pause(sid: str) -> dict:
    s = SESSIONS[sid]
    s._resume.clear()
    return s.snapshot_state()


def resume(sid: str) -> dict:
    s = SESSIONS[sid]
    s._resume.set()
    return s.snapshot_state()


def stop(sid: str, force: bool = False) -> dict:
    s = SESSIONS[sid]
    s._stop.set()
    s._resume.set()
    s.status = "stopped"
    s.emit(action="stop", note="已停止" + ("（强制）" if force else ""))
    return s.snapshot_state()


def _guard(s: Session, action: str, url: str = "") -> None:
    """动作级安全检查：写动作 + 目标地址。"""
    safety.check_action(action, s.readonly)
    if url:
        safety.check_target(url, allow_external=s.allow_external)


def _run_goal(s: Session) -> None:
    s.status = "running"
    s.emit(action="start", note=f"目标：{s.goal}")
    p = b = ctx = page = None
    try:
        p, b = _launch(config.HEADLESS)
        ctx = b.new_context(viewport=config.VIEWPORT, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.on("dialog", lambda d: d.accept())
        page.goto(s.url, wait_until="domcontentloaded", timeout=20000)
        path, b64 = _shot(page, s, "step_0")
        s.trace.append({"step": 0, "action": "goto", "target": s.url, "reason": "打开目标页面",
                        "ok": True, "shot": path})
        s.emit(action="goto", target=s.url, reason="打开目标页面", ok=True, shot_b64=b64)

        while True:
            if s._stop.is_set():
                s.status = "stopped"
                break
            s.wait_if_paused()
            over = s.over_budget()
            if over:
                s.status = "budget_exceeded"
                s.error = over
                s.emit(action="budget", note=over, ok=False)
                break
            body = ""
            try:
                body = page.locator("body").inner_text(timeout=2500)
            except Exception as e:
                # 取不到文本（页面崩了/被弹窗遮住）时跳过验证码检测，但必须留痕：
                # 否则"该停没停"会被误判成安全边界失效
                log.warning("会话 %s 第 %s 步取页面文本失败，跳过验证码检测：%s",
                            s.id, s.steps_used + 1, type(e).__name__)
            hit = safety.detect_captcha(body)
            if hit:
                s.status = "blocked"
                s.error = f"页面出现验证码/风控关键词（{hit}），已自动停止"
                s.emit(action="blocked", note=s.error, ok=False)
                break

            snap = ui_resolver.snapshot(page)
            vctx = vision.context_for_agent(page, path)
            s.vision_via = vctx["via"]
            nxt = s.steps_used + 1
            try:
                data, meta = llm.chat(
                    prompts.AGENT_SYSTEM,
                    prompts.agent_user(s.goal, snap, s.trace[-6:], nxt, extra_context=vctx),
                    max_tokens=420, temperature=0.1)
                s.used_tokens += int(meta.get("prompt_tokens") or 0) + int(meta.get("completion_tokens") or 0)
            except Exception as e:
                s.status = "error"
                s.error = f"规划失败：{str(e)[:160]}"
                s.emit(action="llm_error", note=s.error, ok=False)
                break

            action = str(data.get("action", "")).strip().lower()
            value = str(data.get("value", "") or "")
            reason = str(data.get("reason") or data.get("thought") or "")[:160]
            target_id = data.get("target_id")
            el = next((e for e in snap if e["id"] == target_id), None)
            name = (el or {}).get("name", "") or (f"id={target_id}" if target_id is not None else "")
            t0 = time.time()
            ok, note = True, reason

            try:
                if action in ("done", "finish"):
                    s.verdict = {"passed": bool(data.get("passed")), "summary": str(data.get("summary", ""))[:300]}
                    path, b64 = _shot(page, s, f"step_{nxt}")
                    s.steps_used = nxt
                    s.trace.append({"step": nxt, "action": "done", "target": "", "reason": reason, "ok": True, "shot": path})
                    s.emit(action="done", target="", reason=reason, ok=True, shot_b64=b64,
                           note=s.verdict["summary"])
                    s.status = "done"
                    break
                if action == "goto":
                    _guard(s, "goto", _abs(s.url, value))
                    page.goto(_abs(s.url, value), wait_until="domcontentloaded", timeout=15000)
                elif action == "expect_text":
                    body2 = page.locator("body").inner_text(timeout=4000)
                    if _norm_text(value) not in _norm_text(body2):
                        raise AssertionError(f"页面没有「{value}」")
                elif action == "wait":
                    page.wait_for_timeout(min(int(float(value or 1) * 1000), 5000))
                elif action in ("scroll",):
                    _guard(s, "scroll")
                    page.mouse.wheel(0, 600)
                else:
                    _guard(s, action)
                    if el is None:
                        raise RuntimeError(f"模型给了不存在的元素 id={target_id}")
                    loc = page.locator(f'[data-cp-id="{target_id}"]').first
                    if action == "click":
                        loc.click(timeout=6000)
                    elif action == "fill":
                        loc.fill(value, timeout=6000)
                    elif action == "press":
                        loc.press(value or "Enter", timeout=6000)
                    elif action == "select":
                        loc.select_option(value, timeout=6000)
                    elif action == "hover":
                        loc.hover(timeout=6000)
                    else:
                        raise RuntimeError(f"不支持的动作：{action}")
                page.wait_for_timeout(220)
            except safety.SafetyError as e:
                ok, note = False, f"{reason}｜安全拦截：{e.message}"
                s.emit(action=action, target=name, reason=reason, ok=False, note=e.message)
                s.status = "blocked"
                s.error = e.message
                break
            except Exception as e:
                ok, note = False, f"{reason}｜执行失败：{str(e).splitlines()[0][:120]}"

            path, b64 = _shot(page, s, f"step_{nxt}")
            s.steps_used = nxt
            item = {"step": nxt, "action": action, "target": name, "value": value[:60],
                    "reason": reason, "ok": ok, "note": note, "shot": path,
                    "ms": int((time.time() - t0) * 1000)}
            s.trace.append(item)
            s.emit(action=action, target=name, reason=reason, ok=ok, note=note,
                   shot_b64=b64, ms=item["ms"])
            if not ok:
                s.status = "error"
                s.error = note[:200]
                break
        if s.status == "running":
            s.status = "done"
            s.verdict = s.verdict or {"passed": False, "summary": "循环结束但未给出结论"}
    except Exception as e:
        s.status = "error"
        s.error = f"{type(e).__name__}: {str(e)[:200]}"
        s.emit(action="error", note=s.error, ok=False)
    finally:
        s.emit(action="end", note=s.status)
        try:
            if ctx:
                ctx.close()
            if b:
                b.close()
            if p:
                p.stop()
        except Exception:
            pass


RECORDER_JS = """
window.__cpActs = [];
function sel(el){
  if(!el) return '';
  if(el.id) return '#'+el.id;
  const t = el.tagName.toLowerCase();
  const name = el.getAttribute('name');
  if(name) return t+'[name="'+name+'"]';
  const ph = el.getAttribute('placeholder');
  if(ph) return t+'[placeholder="'+ph+'"]';
  const txt = (el.innerText||'').trim().slice(0,12);
  return txt ? t+':has-text("'+txt+'")' : t;
}
document.addEventListener('click', e => {
  const el = e.target.closest('button,a,input,select,textarea,[role=button]');
  if(!el) return;
  window.__cpActs.push({action:'click', selector: sel(el), text:(el.innerText||'').trim().slice(0,30)});
}, true);
document.addEventListener('change', e => {
  const el = e.target;
  if(!el || !('value' in el)) return;
  window.__cpActs.push({action:'fill', selector: sel(el), value: String(el.value).slice(0,80)});
}, true);
"""


def _run_record(s: Session) -> None:
    """headed 交用户手操；用户点「停止」后把动作流冻结。"""
    s.status = "running"
    s.emit(action="start", note="录制模式：请在弹出的浏览器里操作，完成后点停止")
    p = b = ctx = page = None
    try:
        p, b = _launch(headless=False)
        ctx = b.new_context(viewport=config.VIEWPORT, locale="zh-CN")
        ctx.add_init_script(RECORDER_JS)
        page = ctx.new_page()
        page.goto(s.url, wait_until="domcontentloaded", timeout=20000)
        # 监听器由 add_init_script 注入（每次导航都在），这里只补一次兜底，避免重复记录
        page.evaluate("() => { if (!window.__cpActs) window.__cpActs = []; }")
        path, b64 = _shot(page, s, "step_0")
        s.trace.append({"step": 0, "action": "goto", "target": s.url, "reason": "打开页面", "ok": True, "shot": path})
        s.emit(action="goto", target=s.url, reason="打开页面", ok=True, shot_b64=b64)

        last_seen = 0
        while not s._stop.is_set() and time.time() - s.started_at < s.max_seconds:
            time.sleep(1.2)
            try:
                acts = page.evaluate("window.__cpActs || []")
            except Exception:
                break
            for a in acts[last_seen:]:
                s.steps_used += 1
                s.trace.append({"step": s.steps_used, "action": a.get("action", ""),
                                "target": a.get("selector", ""), "value": a.get("value", ""),
                                "reason": "用户手操录制", "ok": True, "shot": ""})
                s.emit(action=a.get("action", ""), target=a.get("selector", ""), reason="用户手操录制", ok=True)
            last_seen = len(acts)
            if len(acts) != last_seen:
                path, b64 = _shot(page, s, f"step_{s.steps_used}")
                s.emit(action="shot", note="页面快照", shot_b64=b64)
        s.status = "done"
        s.verdict = {"passed": None, "summary": f"录制 {s.steps_used} 个动作，可导出脚本"}
    except Exception as e:
        s.status = "error"
        s.error = f"{type(e).__name__}: {str(e)[:200]}"
        s.emit(action="error", note=s.error, ok=False)
    finally:
        s.emit(action="end", note=s.status)
        try:
            if ctx:
                ctx.close()
            if b:
                b.close()
            if p:
                p.stop()
        except Exception:
            pass


def stream_events(sid: str, start: int = 0):
    """SSE 生成器：只读缓冲，不碰 Playwright 对象。"""
    s = SESSIONS[sid]
    idx = start
    idle = 0
    while True:
        with s._lock:
            batch = s.events[idx:]
        if batch:
            idx += len(batch)
            idle = 0
            for ev in batch:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        else:
            idle += 1
            if s.status in ("done", "error", "stopped", "blocked", "budget_exceeded") and idle > 2:
                yield f"data: {json.dumps({'status': s.status, 'final': True, 'verdict': s.verdict}, ensure_ascii=False)}\n\n"
                break
            if idle % 10 == 0:
                yield ": keep-alive\n\n"
        time.sleep(0.4)


HELPER = '''

def _pick(cands):
    for loc in cands:
        try:
            if loc.count():
                return loc.first
        except Exception:
            continue
    return None


def _raw(page, name):
    """录制得到的选择器（#id / [name=x] / input...）直接当 CSS 用。"""
    if not name or not (name[0] in "#.[" or name.split(":")[0] in
                        ("input", "button", "a", "select", "textarea", "form", "div", "span")):
        return None
    try:
        loc = page.locator(name.split(":has-text")[0])
        return loc if loc.count() else None
    except Exception:
        return None


def fill(page, name, value):
    """语义填值：CSS 选择器 → label → placeholder → name 属性，逐级兜底。"""
    raw = _raw(page, name)
    loc = raw.first if raw is not None else _pick(
        [page.get_by_label(name), page.get_by_placeholder(name),
         page.locator(f'[name="{name}"]'), page.get_by_role("textbox", name=name)])
    if loc is None:
        raise AssertionError(f"找不到输入框：{name}")
    loc.fill(value)


def click(page, name):
    raw = _raw(page, name)
    loc = raw.first if raw is not None else _pick(
        [page.get_by_role("button", name=name), page.get_by_role("link", name=name),
         page.get_by_text(name)])
    if loc is None:
        raise AssertionError(f"找不到可点击元素：{name}")
    loc.click()


def press(page, name, key="Enter"):
    raw = _raw(page, name)
    loc = raw.first if raw is not None else _pick(
        [page.get_by_label(name), page.get_by_placeholder(name), page.get_by_role("textbox", name=name)])
    if loc is None:
        raise AssertionError(f"找不到输入框：{name}")
    loc.press(key)


def see(page, text):
    assert text in page.locator("body").inner_text(), f"页面缺少预期文案：{text}"


def launch(p, headless=False):
    """优先用系统装好的 Edge/Chrome，再退回 Playwright 自带内核。"""
    last = None
    for ch in ("msedge", "chrome", None):
        try:
            if ch:
                return p.chromium.launch(headless=headless, channel=ch)
            return p.chromium.launch(headless=headless)
        except Exception as e:
            last = e
    raise RuntimeError(f"没有可用浏览器，请先 playwright install chromium（{last}）")

'''


def export_script(sid: str, base_url: str = "") -> str:
    s = SESSIONS[sid]
    lines = [
        '"""CasePilot 导出的 Playwright 脚本（可直接独立运行）',
        "",
        "会话：" + s.id + "　模式：" + s.mode,
        "依赖：pip install playwright && playwright install chromium",
        "运行：python 本文件.py",
        '"""',
        "from playwright.sync_api import sync_playwright",
        HELPER,
        "",
        "def run():",
        "    with sync_playwright() as p:",
        "        b = launch(p)",
        "        page = b.new_context().new_page()",
        f"        page.goto({s.url!r})",
        "        page.wait_for_timeout(600)",
    ]
    for t in s.trace:
        a = t.get("action")
        tgt = (t.get("target") or "").strip()
        val = t.get("value") or ""
        reason = (t.get("reason") or "").replace('"', "'")[:60]
        lines.append(f"        # 第 {t.get('step')} 步：{reason}")
        if a == "goto" and tgt.startswith("http"):
            lines.append(f"        page.goto({tgt!r})")
        elif a == "click" and tgt:
            lines.append(f"        click(page, {tgt!r})")
        elif a == "fill" and tgt:
            lines.append(f"        fill(page, {tgt!r}, {val!r})")
        elif a == "press" and tgt:
            lines.append(f"        press(page, {tgt!r}, {(val or 'Enter')!r})")
        elif a == "expect_text":
            txt = val or tgt
            if txt:
                lines.append(f"        see(page, {txt!r})")
        elif a == "wait":
            secs = 1.0
            try:
                secs = min(float(val or 1), 5)
            except Exception:
                pass
            lines.append(f"        page.wait_for_timeout({int(secs * 1000)})")
        lines.append("        page.wait_for_timeout(400)")
    lines += ["        b.close()", "", "", "if __name__ == '__main__':", "    run()", ""]
    return "\n".join(lines)


def _replay(page, trace: list[dict]) -> int:
    """把会话里已成功的动作在新页面上重放一遍（抓取/复跑时要回到同一状态）。"""
    done = 0
    for t in trace:
        a, name, val = t.get("action"), (t.get("target") or "").strip(), t.get("value") or ""
        if a not in ("click", "fill", "press", "select") or not name:
            continue
        try:
            loc, how, conf = ui_resolver.resolve(page, name, allow_llm=True)
            if loc is None:
                continue
            if a == "fill":
                loc.fill(val, timeout=5000)
            elif a == "press":
                loc.press(val or "Enter", timeout=5000)
            else:
                loc.click(timeout=5000)
            page.wait_for_timeout(350)
            done += 1
        except Exception:
            continue
    return done


def scrape(sid: str, spec: str, limit: int = 20) -> dict:
    """把页面按 spec 抽成表格：先在干净浏览器里重放会话动作，再取文本让模型抽取。"""
    s = SESSIONS[sid]
    p = b = ctx = page = None
    replayed = 0
    try:
        p, b = _launch(True)
        ctx = b.new_context(viewport=config.VIEWPORT, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.goto(s.url, wait_until="domcontentloaded", timeout=20000)
        replayed = _replay(page, [t for t in s.trace if t.get("ok")])
        text = page.locator("body").inner_text(timeout=5000)[:6000]
    finally:
        try:
            if ctx:
                ctx.close()
            if b:
                b.close()
            if p:
                p.stop()
        except Exception:
            pass
    data, _meta = llm.chat(
        "你是数据抽取器，只输出 JSON，不要解释。",
        f"从下面页面文本里按需求抽取数据：{spec}\n最多 {limit} 行。"
        f'输出 {{"columns":["列1","列2"],"rows":[["值","值"]]}}；没有数据就输出空 rows。\n\n页面文本：\n{text}',
        max_tokens=1500, temperature=0)
    cols = data.get("columns") or []
    rows = [r for r in (data.get("rows") or []) if isinstance(r, list)][:limit]
    return {"url": s.url, "spec": spec, "columns": cols, "rows": rows, "count": len(rows),
            "replayed": replayed}


def rows_to_xlsx(columns: list, rows: list, title: str = "抓取数据") -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "data"
    ws.append(columns or [f"列{i+1}" for i in range(len(rows[0]) if rows else 1)])
    for r in rows:
        ws.append(r)
    for i, _c in enumerate(columns or [], start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def list_sessions() -> list[dict]:
    """当前内存会话 + 历史会话（来自 DB，标记 archived），重启后也能看到。"""
    mem = [s.snapshot_state() for s in sorted(SESSIONS.values(), key=lambda x: -x.started_at)]
    ids = {m["session_id"] for m in mem}
    try:
        hist = [x for x in store.agent_sessions(50) if x["session_id"] not in ids]
    except Exception:
        hist = []
    return mem + hist
