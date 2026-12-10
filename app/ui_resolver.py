"""元素定位器：语义描述 -> 真实 DOM 元素。

三档定位（这是「AI 控制浏览器」的工程化落地，而不是让大模型瞎猜坐标）：
1. 精确选择器：用例自带 selector 时直接用
2. 本地语义匹配：把「用户名输入框 / 登录按钮」这类中文描述，和页面上的 label、
   placeholder、可见文字做规整化匹配，命中率很高且零成本
3. 大模型裁决：本地匹配不到时，把可交互元素快照（带 id）交给模型选，返回 id
"""
from __future__ import annotations

import re

from . import llm, prompts

SNAPSHOT_JS = r"""
() => {
  document.querySelectorAll('[data-cp-id]').forEach(e => e.removeAttribute('data-cp-id'));
  const sel = 'a[href],button,input,textarea,select,summary,[role="button"],[role="link"],[role="tab"],[role="checkbox"],[contenteditable="true"]';
  const vis = Array.from(document.querySelectorAll(sel)).filter(e => {
    const r = e.getBoundingClientRect();
    const s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'
      && !e.disabled && e.getAttribute('aria-hidden') !== 'true';
  });
  return vis.slice(0, 120).map((e, i) => {
    e.setAttribute('data-cp-id', String(i));
    const txt = (e.innerText || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    const lab = e.getAttribute('aria-label') || (e.labels && e.labels[0] ? e.labels[0].innerText : '') || '';
    const ph = e.getAttribute('placeholder') || '';
    const role = e.getAttribute('role') || (e.tagName === 'A' ? 'link' : e.tagName === 'BUTTON' ? 'button'
      : e.tagName === 'INPUT' ? (e.type === 'submit' ? 'button' : 'textbox') : e.tagName.toLowerCase());
    return {id: i, tag: e.tagName.toLowerCase(), type: (e.type || ''), role,
            name: (lab || txt || ph || e.name || '').trim().slice(0, 40),
            placeholder: ph.slice(0, 30), text: txt};
  });
}
"""

_NOISE = re.compile(r"(请输入|请填写|请选择|输入框|按钮|链接|下拉框|复选框|单选框|文本框|搜索框|图标|控件|元素|区域|界面|页面|栏|框|输入|点击|按钮点击)")
_PREFIX = re.compile(r"^(请输入|请填写|请选择|请|输入)")


def _norm(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[\s\u3000]+", "", s)
    s = _PREFIX.sub("", s)
    s = _NOISE.sub("", s)
    return s


def _score(target: str, el: dict) -> float:
    t = _norm(target)
    if not t:
        return 0.0
    best = 0.0
    for field in (el.get("name"), el.get("placeholder"), el.get("text"), el.get("type")):
        f = _norm(field or "")
        if not f:
            continue
        if t == f:
            best = max(best, 1.0)
        elif t in f or f in t:
            ratio = min(len(t), len(f)) / max(len(t), len(f))
            best = max(best, 0.62 + 0.28 * ratio)
        else:
            common = len(set(t) & set(f))
            if common:
                best = max(best, 0.35 * common / max(len(set(t)), 1))
    return best


def snapshot(page) -> list[dict]:
    try:
        return page.evaluate(SNAPSHOT_JS) or []
    except Exception:
        return []


def page_text(page, limit: int = 1200) -> str:
    """页面当前可见文案，喂给生成器，让断言能引用真实文字而不是编造。"""
    try:
        txt = page.locator("body").inner_text(timeout=4000)
        return re.sub(r"\n{2,}", "\n", txt).strip()[:limit]
    except Exception:
        return ""


def resolve(page, target: str, selector: str | None = None, allow_llm: bool = True) -> tuple[object, str, float]:
    """返回 (locator, 定位方式, 置信度)。找不到时 locator 为 None。"""
    if selector:
        try:
            loc = page.locator(selector).first
            if loc.count() > 0:
                return loc, "selector", 1.0
        except Exception:
            pass
    snap = snapshot(page)
    if not snap:
        return None, "empty", 0.0
    scored = sorted(((_score(target, el), el) for el in snap), key=lambda x: -x[0])
    top = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    # 精确命中或明显领先的强匹配：毫秒级直接返回；模糊命中交给模型裁决，避免「购物车」误配「加入购物车」
    if top[0] >= 0.98 or (top[0] >= 0.9 and top[0] - second >= 0.08):
        return page.locator(f'[data-cp-id="{top[1]["id"]}"]').first, "heuristic", round(top[0], 2)

    # 本地不够确定：大模型裁决（快照里已经有 id，直接回指，不用生成选择器）
    if allow_llm and len(snap) > 1:
        try:
            data, _ = llm.chat(prompts.LOCATOR_SYSTEM, prompts.locator_user(target, snap), max_tokens=200, temperature=0)
            eid = data.get("id") if isinstance(data, dict) else None
            conf = float(data.get("confidence") or 0) if isinstance(data, dict) else 0
            if eid is not None:
                loc = page.locator(f'[data-cp-id="{int(eid)}"]').first
                if loc.count() > 0:
                    return loc, "ai", max(conf, 0.5)
            return None, "ai_miss", 0.0
        except Exception:
            pass
    if scored and scored[0][0] >= 0.55:
        el = scored[0][1]
        return page.locator(f'[data-cp-id="{el["id"]}"]').first, "heuristic-weak", round(scored[0][0], 2)
    return None, "miss", 0.0


def guess_selector(steps: list[dict]) -> list[dict]:
    """把语义 target 编译成「优先选择器 + 语义兜底」的静态脚本描述（导出 Playwright 代码用）。"""
    out = []
    for s in steps:
        s = dict(s)
        t = s.get("target") or ""
        if s.get("action") in ("fill", "click", "expect_visible") and t:
            s["suggested"] = (f'page.get_by_label("{t}")' if "输入" in t or "框" in t
                              else f'page.get_by_role("button", name="{_NOISE.sub("", t)}")')
        out.append(s)
    return out


# 供自检层复用（同一套语义打分，避免两套标准）
score = _score
