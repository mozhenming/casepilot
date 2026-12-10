"""单文件 HTML 测试报告：内嵌截图、可离线发人（评审时直接甩链接/文件）。"""
from __future__ import annotations

import base64
import html
import pathlib
import time

from . import config

CSS = """
:root{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--bg:#f6f8fb;--card:#fff;--accent:#4f46e5;--ok:#059669;--bad:#dc2626;--warn:#d97706}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:32px 24px 64px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;margin-bottom:20px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;letter-spacing:.2px}
.dot{width:10px;height:10px;border-radius:3px;background:linear-gradient(135deg,#6366f1,#22d3ee)}
h1{font-size:22px;margin:6px 0 4px}
.sub{color:var(--muted);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.grid{display:grid;grid-template-columns:220px 1fr;gap:20px;align-items:center}
.donut{width:180px;height:180px;border-radius:50%;display:grid;place-items:center;position:relative}
.donut:after{content:"";position:absolute;inset:16px;background:#fff;border-radius:50%;box-shadow:inset 0 0 0 1px var(--line)}
.donut b{position:relative;z-index:1;font-size:34px;letter-spacing:-1px}
.donut span{position:relative;z-index:1;display:block;text-align:center;color:var(--muted);font-size:12px;margin-top:-6px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.kpi{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#fbfcfe}
.kpi i{font-style:normal;color:var(--muted);font-size:12px;display:block}
.kpi b{font-size:20px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.chip{font-size:12px;border-radius:999px;padding:4px 10px;background:#eef2ff;color:#3730a3;border:1px solid #e0e7ff}
.chip.bad{background:#fef2f2;color:#b91c1c;border-color:#fee2e2}
.chip.warn{background:#fffbeb;color:#b45309;border-color:#fde68a}
.chip.ok{background:#ecfdf5;color:#047857;border-color:#d1fae5}
.case{border:1px solid var(--line);border-radius:12px;margin-bottom:10px;overflow:hidden;background:#fff}
.case>summary{cursor:pointer;list-style:none;padding:12px 16px;display:flex;align-items:center;gap:12px}
.case>summary::-webkit-details-marker{display:none}
.badge{font-size:11px;padding:2px 8px;border-radius:6px;font-weight:600}
.b-ok{background:#ecfdf5;color:#047857}.b-bad{background:#fef2f2;color:#b91c1c}
.b-p0{background:#fef2f2;color:#b91c1c}.b-p1{background:#fffbeb;color:#b45309}.b-p2{background:#eff6ff;color:#1d4ed8}
.b-lv{background:#eef2ff;color:#3730a3;font-weight:600}
.title{font-weight:600;flex:1}
.meta{color:var(--muted);font-size:12px;white-space:nowrap}
.body{padding:0 16px 16px;border-top:1px dashed var(--line)}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin:10px 0}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;background:#fafbfd}
code{background:#f1f5f9;padding:1px 5px;border-radius:4px;font-family:ui-monospace,Consolas,monospace;font-size:12px}
pre{background:#0f172a;color:#cbd5e1;padding:12px;border-radius:8px;overflow:auto;font-size:12px;line-height:1.5}
.steps{display:flex;gap:12px;overflow-x:auto;padding:6px 0 10px}
.step{min-width:220px;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#fff}
.step img{width:100%;display:block;border-bottom:1px solid var(--line)}
.step .cap{padding:8px 10px;font-size:12px}
.step .cap b{display:block;font-size:12px}
.fail{color:var(--bad);font-size:12px;margin-top:6px}
.copy{margin:0 0 12px;padding:6px 12px;border:1px solid #c7d2fe;background:#eef2ff;color:#3730a3;border-radius:8px;font:inherit;font-size:12px;cursor:pointer}
.copy:hover{background:#e0e7ff}
.note{background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:10px 12px;font-size:12.5px;color:#92400e;margin:10px 0}
.hint{color:var(--muted);font-size:12px}
footer{color:var(--muted);font-size:12px;text-align:center;margin-top:28px}
@media (max-width:720px){.grid{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}}
"""


def _img(path: str) -> str:
    p = pathlib.Path(path) if path else None
    if not p or not p.exists():
        return ""
    try:
        b64 = base64.b64encode(p.read_bytes()).decode()
        return f"data:image/jpeg;base64,{b64}"
    except Exception:
        return ""


def _e(s) -> str:
    return html.escape(str(s or ""))


LABEL_CLS = {"疑似缺陷": "bad", "环境问题": "warn", "用例问题": "warn", "待确认": "", "通过": "ok"}


def render(run: dict, title: str = "") -> str:
    kind = run.get("kind", "api")
    total = run.get("total", 0)
    passed = run.get("passed", 0)
    rate = run.get("pass_rate", 0)
    color = "#059669" if rate >= 90 else ("#d97706" if rate >= 60 else "#dc2626")
    buckets: dict[str, int] = {}
    for r in run.get("results") or []:
        lb = (r.get("attribution") or {}).get("label", "未归因")
        buckets[lb] = buckets.get(lb, 0) + 1
    chips = "".join(
        f'<span class="chip {LABEL_CLS.get(k, "")}">{_e(k)} · {v}</span>' for k, v in buckets.items() if k != "通过"
    ) or '<span class="chip ok">无失败项</span>'

    target = run.get("base_url") or run.get("url") or ""
    levels = run.get("levels") or {}
    lv_line = ""
    if levels:
        parts = " · ".join(f"{_e(k)}×{v}" for k, v in levels.items())
        deep = run.get("deep_cases")
        lv_line = (f'<div class="hint" style="margin-top:6px">断言分层：{parts}'
                   + (f' ｜ 验到 L4+ 的用例 {_e(deep)} 条' if deep is not None else "") + "</div>")
    head = f"""
<div class="wrap">
  <div class="top">
    <div>
      <div class="brand"><span class="dot"></span> CasePilot · 测试报告</div>
      <h1>{_e(title or ('界面测试' if kind == 'ui' else '接口测试') + '执行报告')}</h1>
      <div class="sub">对象：{_e(target)} ｜ 时间：{time.strftime('%Y-%m-%d %H:%M:%S')} ｜ 耗时：{run.get('duration_ms', 0) / 1000:.1f}s ｜ 执行方式：{'Playwright 真实浏览器' if kind == 'ui' else 'httpx 真实请求'}</div>
    </div>
  </div>
  <div class="card">
    <div class="grid">
      <div class="donut" style="background:conic-gradient({color} {rate}%, #eef2f7 0)">
        <b>{rate:.0f}%</b><span>{passed}/{total} 通过</span>
      </div>
      <div>
        <div class="kpis">
          <div class="kpi"><i>用例总数</i><b>{total}</b></div>
          <div class="kpi"><i>通过</i><b style="color:var(--ok)">{passed}</b></div>
          <div class="kpi"><i>失败</i><b style="color:var(--bad)">{total - passed}</b></div>
          <div class="kpi"><i>{'AI 自愈定位' if kind == 'ui' else '平均响应'}</i><b>{run.get('heals', 0) if kind == 'ui' else str(run.get('avg_latency_ms', 0)) + 'ms'}</b></div>
        </div>
        <div class="chips">{chips}</div>
        {lv_line}
        <div class="hint" style="margin-top:10px">归因口径：环境问题=请求没到业务逻辑；用例问题=断言/定位写错；疑似缺陷=服务端 5xx、契约字段缺失、功能未生效。</div>
      </div>
    </div>
  </div>
"""
    cards = ['<div class="card"><h3 style="margin:0 0 14px">用例明细</h3>']
    for r in run.get("results") or []:
        case = r.get("case") or {}
        ok = r.get("passed")
        attr = r.get("attribution") or {}
        prio = case.get("priority", "P1")
        cards.append(f'<details class="case" {"open" if not ok else ""}>')
        cards.append(
            f'<summary><span class="badge {"b-ok" if ok else "b-bad"}">{"PASS" if ok else "FAIL"}</span>'
            f'<span class="badge b-{prio.lower()}">{_e(prio)}</span>'
            f'<span class="title">{_e(case.get("id"))} {_e(case.get("title"))}</span>'
            f'<span class="meta">{_e(case.get("design_method"))} · {r.get("duration_ms", r.get("latency_ms", 0))}ms</span></summary>'
        )
        cards.append('<div class="body">')
        if case.get("preconditions"):
            cards.append(f'<div class="hint" style="margin-top:10px">前置条件：{_e(case["preconditions"])}</div>')
        if not ok and attr.get("reason"):
            cards.append(f'<div class="note"><b>失败归因 · {_e(attr.get("label"))}（置信度 {attr.get("confidence", 0)}）</b><br>{_e(attr.get("reason"))}</div>')
        if kind == "api":
            cards.append('<table><tr><th style="width:32%">断言</th><th style="width:30%">期望</th><th>实际</th><th style="width:56px">层级</th><th style="width:60px">结果</th></tr>')
            for a in r.get("assertions") or []:
                lv = a.get("level")
                inferred = a.get("level_source") == "inferred"
                lv_cell = (f'<span class="badge b-lv" title="模型未标注，按断言类型推断">L{int(lv)}(推断)</span>'
                           if lv and inferred else (f'<span class="badge b-lv">L{int(lv)}</span>' if lv else ""))
                cards.append(
                    f'<tr><td><code>{_e(a.get("type"))}</code> {_e(a.get("desc"))}</td><td>{_e(a.get("expected"))}</td>'
                    f'<td>{_e(a.get("actual"))}</td><td>{lv_cell}</td>'
                    f'<td style="color:{"var(--ok)" if a.get("ok") else "var(--bad)"}">{"✓" if a.get("ok") else "✗"}</td></tr>'
                )
            cards.append("</table>")
            if r.get("error"):
                cards.append(f'<div class="fail">{_e(r["error"])}</div>')
            if r.get("request_preview"):
                cards.append(f'<div class="hint">请求：<code>{_e(r["request_preview"])}</code> ｜ 状态码 {_e(r.get("status_code"))}</div>')
            if r.get("response_head"):
                cards.append(f'<pre>{_e(r["response_head"][:400])}</pre>')
            if not ok and r.get("curl"):
                cid = f"curl-{abs(hash(r['curl'])) % 100000000}"
                cards.append('<div class="hint" style="margin-top:10px">最小复现（粘到终端即可重放；token 为本机演示值）：</div>')
                cards.append(f'<pre id="{cid}">{_e(r["curl"])}</pre>'
                             f'<button class="copy" type="button" onclick="copyCurl(\'{cid}\', this)">复制 curl</button>')
        else:
            cards.append('<div class="steps">')
            for s in r.get("timeline") or []:
                img = _img(s.get("shot"))
                cards.append(
                    '<div class="step">' + (f'<img src="{img}" alt="step">' if img else '')
                    + f'<div class="cap"><b>{"✓" if s.get("ok") else "✗"} {s.get("i")}. {_e(s.get("action"))} {_e(s.get("target"))}</b>'
                    + f'<span class="hint">{_e(s.get("value"))}</span>'
                    + (f'<div class="fail">{_e(s.get("note"))}</div>' if s.get("note") and not s.get("ok") else f'<div class="hint">{_e((s.get("note") or "")[:80])}</div>')
                    + f'<div class="hint">{s.get("ms", 0)}ms</div></div></div>'
                )
            cards.append("</div>")
            if r.get("error"):
                cards.append(f'<div class="fail">中断原因：{_e(r["error"])}</div>')
        if case.get("rationale"):
            cards.append(f'<div class="hint" style="margin-top:8px">设计理由：{_e(case["rationale"])}</div>')
        cards.append("</div></details>")
    cards.append("</div>")

    foot = '<footer>由 CasePilot 生成 · 用例 / 执行 / 归因 一体化 · 报告单文件可离线分享</footer></div>'
    script = """
<script>
function copyCurl(id, btn) {
  var el = document.getElementById(id), txt = el.textContent, old = btn.textContent;
  function done() { btn.textContent = "已复制"; setTimeout(function () { btn.textContent = old; }, 1500); }
  function fallback() {
    try {
      var r = document.createRange(); r.selectNodeContents(el);
      var s = getSelection(); s.removeAllRanges(); s.addRange(r);
      document.execCommand("copy") ? done() : (btn.textContent = "请手动复制");
    } catch (e) { btn.textContent = "请手动复制"; }
  }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(txt).then(done).catch(fallback);
  } else { fallback(); }
}
</script>
"""
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(title or 'CasePilot 测试报告')}</title><style>{CSS}</style></head><body>
{head}
{''.join(cards)}
{foot}
{script}
</body></html>"""


def save(run: dict, title: str = "") -> tuple[str, str]:
    name = f"report-{run.get('run_id') or time.strftime('%Y%m%d-%H%M%S')}.html"
    path = config.REPORT_DIR / name
    path.write_text(render(run, title), encoding="utf-8")
    return name, str(path)

