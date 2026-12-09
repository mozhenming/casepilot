"""轻量资产库：执行历史 + 回归趋势 + 生成约束（人工反馈回流）。

v1 的 db 只有一张 cases 表，每次生成无脑 INSERT，跑 10 次历史库就膨胀 10 倍，
而且 style_hint 取「最近 8 条」会把 A 接口的风格污染给 B 接口。
这里改成 run 维度存汇总，风格画像按类型聚合统计，而不是把原始用例再喂回模型。
"""
from __future__ import annotations

import json
import sqlite3
import time

from . import config


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH)
    c.execute("""CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT, kind TEXT, target TEXT, total INT, passed INT,
        pass_rate REAL, duration_ms INT, report TEXT, meta TEXT, created_at REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, content TEXT, created_at REAL)""")
    return c


def save_run(kind: str, target: str, run: dict, report: str = "", meta: dict | None = None) -> int:
    c = _conn()
    cur = c.execute(
        "INSERT INTO runs (run_id,kind,target,total,passed,pass_rate,duration_ms,report,meta,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (run.get("run_id"), kind, target, run.get("total", 0), run.get("passed", 0), run.get("pass_rate", 0),
         run.get("duration_ms", 0), report, json.dumps(meta or {}, ensure_ascii=False), time.time()))
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid


def list_runs(kind: str | None = None, limit: int = 20) -> list[dict]:
    c = _conn()
    if kind:
        rows = c.execute("SELECT id,run_id,kind,target,total,passed,pass_rate,duration_ms,report,created_at FROM runs WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit)).fetchall()
    else:
        rows = c.execute("SELECT id,run_id,kind,target,total,passed,pass_rate,duration_ms,report,created_at FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    keys = ["id", "run_id", "kind", "target", "total", "passed", "pass_rate", "duration_ms", "report", "created_at"]
    return [dict(zip(keys, r)) for r in rows]


def stats(kind: str | None = None) -> dict:
    runs = list_runs(kind, 12)
    series = [{"label": time.strftime("%m-%d %H:%M", time.localtime(r["created_at"])), "rate": r["pass_rate"], "report": r["report"], "total": r["total"]} for r in reversed(runs)]
    avg = round(sum(r["pass_rate"] for r in runs) / len(runs), 1) if runs else 0.0
    return {"runs": len(runs), "avg_rate": avg, "series": series}


def add_feedback(kind: str, content: str) -> None:
    content = (content or "").strip()
    if not content:
        return
    c = _conn()
    c.execute("INSERT INTO feedback (kind,content,created_at) VALUES (?,?,?)", (kind, content[:500], time.time()))
    c.commit()
    c.close()


def style_profile(kind: str) -> str:
    """从历史 run 汇总出「风格画像」，避免 v1 那种「最近 8 条污染」。"""
    parts = []
    c = _conn()
    rows = c.execute("SELECT meta FROM runs WHERE kind=? ORDER BY id DESC LIMIT 20", (kind,)).fetchall()
    c.close()
    cats: dict[str, int] = {}
    prios: dict[str, int] = {}
    for (m,) in rows:
        try:
            meta = json.loads(m or "{}")
        except Exception:
            continue
        for k, v in (meta.get("categories") or {}).items():
            cats[k] = cats.get(k, 0) + v
        for k, v in (meta.get("priorities") or {}).items():
            prios[k] = prios.get(k, 0) + v
    total = sum(cats.values()) or 1
    if cats:
        top = "、".join(f"{k}{v * 100 // total}%" for k, v in sorted(cats.items(), key=lambda x: -x[1])[:3])
        parts.append(f"历史分类分布：{top}")
    if prios:
        parts.append("优先级分布：" + "、".join(f"{k}×{v}" for k, v in sorted(prios.items())))
    c2 = _conn()
    fb = [r[0] for r in c2.execute("SELECT content FROM feedback WHERE kind=? ORDER BY id DESC LIMIT 5", (kind,)).fetchall()]
    c2.close()
    if fb:
        parts.append("人工反馈约束：" + "；".join(fb))
    return "\n".join(parts)
