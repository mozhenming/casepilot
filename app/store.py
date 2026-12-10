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
    # 用例资产表：v1 历史用例迁移进来的落点（legacy=1 表示来自旧版、无机读字段）
    c.execute("""CREATE TABLE IF NOT EXISTS cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        legacy_id INTEGER UNIQUE,
        kind TEXT DEFAULT 'api',
        api_info TEXT, title TEXT, category TEXT, priority TEXT,
        steps TEXT, expected TEXT, assertion TEXT, rationale TEXT,
        legacy INT DEFAULT 0, created_at REAL)""")
    # 浏览器代理会话：服务重启后仍能看到历史（B4）
    c.execute("""CREATE TABLE IF NOT EXISTS agent_sessions (
        session_id TEXT PRIMARY KEY,
        url TEXT, goal TEXT, mode TEXT, status TEXT, readonly INT,
        steps_used INT, duration_ms INT, verdict TEXT, error TEXT,
        trace TEXT, started_at REAL, updated_at REAL)""")
    return c


def upsert_legacy_case(item: dict) -> bool:
    """按 legacy_id 幂等导入旧用例；返回是否新插入（不是更新）。"""
    c = _conn()
    exists = c.execute("SELECT 1 FROM cases WHERE legacy_id=?", (item["legacy_id"],)).fetchone() is not None
    c.execute(
        """INSERT INTO cases (legacy_id,kind,api_info,title,category,priority,steps,expected,assertion,rationale,legacy,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,1,?)
           ON CONFLICT(legacy_id) DO UPDATE SET
             api_info=excluded.api_info, title=excluded.title, category=excluded.category,
             priority=excluded.priority, steps=excluded.steps, expected=excluded.expected,
             assertion=excluded.assertion, rationale=excluded.rationale""",
        (item["legacy_id"], item.get("kind", "api"), item.get("api_info", ""), item.get("title", ""),
         item.get("category", ""), item.get("priority", ""), item.get("steps", ""), item.get("expected", ""),
         item.get("assertion", ""), item.get("rationale", ""), item.get("created_at") or time.time()))
    c.commit()
    c.close()
    return not exists


def count_cases(legacy: bool | None = None) -> int:
    c = _conn()
    if legacy is None:
        n = c.execute("SELECT count(*) FROM cases").fetchone()[0]
    else:
        n = c.execute("SELECT count(*) FROM cases WHERE legacy=?", (1 if legacy else 0,)).fetchone()[0]
    c.close()
    return n


def list_cases(limit: int = 50, legacy: bool | None = None) -> list[dict]:
    c = _conn()
    sql = ("SELECT id,legacy_id,kind,api_info,title,category,priority,steps,expected,assertion,rationale,legacy,created_at FROM cases")
    args: tuple = ()
    if legacy is not None:
        sql += " WHERE legacy=?"
        args = (1 if legacy else 0,)
    rows = c.execute(sql + " ORDER BY id DESC LIMIT ?", args + (limit,)).fetchall()
    c.close()
    keys = ["id", "legacy_id", "kind", "api_info", "title", "category", "priority",
            "steps", "expected", "assertion", "rationale", "legacy", "created_at"]
    return [dict(zip(keys, r)) for r in rows]


def style_hint(normal_n: int = 8) -> dict:
    """风格 few-shot：优先正常样本，不足用 legacy 补齐并标注（风格≠可执行）。"""
    normal = [x for x in list_cases(normal_n, legacy=False) if not x["legacy"]]
    need = max(0, normal_n - len(normal))
    legacy = list_cases(need, legacy=True) if need else []
    lines = []
    for x in normal:
        lines.append(f"- [{x['category']}/{x['priority']}] {x['title']}")
    for x in legacy:
        lines.append(f"- [legacy][{x['category']}/{x['priority']}] {x['title']}")
    text = ""
    if lines:
        text = "历史用例风格样本（命名与分类偏好，[legacy] 为旧版本用例，仅参考措辞不参考结构）：\n" + "\n".join(lines)
    return {"text": text, "normal": len(normal), "legacy": len(legacy)}


def extend_text(ids: list[int]) -> str:
    """历史续写：取指定用例作为续写上下文（新老用例都支持）。"""
    if not ids:
        return ""
    c = _conn()
    ph = ",".join("?" * len(ids))
    rows = c.execute(f"SELECT title,category,steps,expected FROM cases WHERE id IN ({ph})", ids).fetchall()
    c.close()
    return "\n".join(f"- [{r[1]}] {r[0]} | {r[2]} → {r[3]}" for r in rows)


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


def save_agent_session(state: dict) -> None:
    """B4：会话落库（每步一次 upsert；trace 只留最近 40 步，避免库无限膨胀）。"""
    sid = str(state.get("session_id") or "")
    if not sid:
        return
    trace = (state.get("trace") or [])[-40:]
    c = _conn()
    c.execute(
        """INSERT INTO agent_sessions (session_id,url,goal,mode,status,readonly,steps_used,duration_ms,
                                       verdict,error,trace,started_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(session_id) DO UPDATE SET
             status=excluded.status, steps_used=excluded.steps_used, duration_ms=excluded.duration_ms,
             verdict=excluded.verdict, error=excluded.error, trace=excluded.trace, updated_at=excluded.updated_at""",
        (sid, state.get("url", ""), state.get("goal", ""), state.get("mode", ""), state.get("status", ""),
         1 if state.get("readonly") else 0, int(state.get("steps_used") or 0),
         int(state.get("duration_ms") or 0), json.dumps(state.get("verdict") or {}, ensure_ascii=False),
         state.get("error", ""), json.dumps(trace, ensure_ascii=False),
         float(state.get("started_at") or time.time()), time.time()))
    c.commit()
    c.close()


def agent_sessions(limit: int = 50) -> list[dict]:
    c = _conn()
    rows = c.execute(
        """SELECT session_id,url,goal,mode,status,readonly,steps_used,duration_ms,verdict,error,trace,
                  started_at,updated_at FROM agent_sessions ORDER BY updated_at DESC LIMIT ?""",
        (limit,)).fetchall()
    c.close()
    out = []
    for r in rows:
        try:
            verdict = json.loads(r[8] or "{}")
        except Exception:
            verdict = {}
        try:
            trace = json.loads(r[10] or "[]")
        except Exception:
            trace = []
        out.append({"session_id": r[0], "url": r[1], "goal": r[2], "mode": r[3], "status": r[4],
                    "readonly": bool(r[5]), "steps_used": r[6], "duration_ms": r[7], "verdict": verdict,
                    "error": r[9], "trace": trace, "started_at": r[11], "updated_at": r[12],
                    "archived": True})
    return out


def agent_session(sid: str) -> dict | None:
    for s in agent_sessions(200):
        if s["session_id"] == sid:
            return s
    return None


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
    if kind == "api":
        hint = style_hint(8)
        if hint["text"]:
            parts.append(hint["text"])
    return "\n".join(parts)
