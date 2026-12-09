# 历史用例库（SQLite）：保存/列表/风格提取（亮点②③的支撑）
import json, sqlite3, time, pathlib

DB = pathlib.Path(__file__).resolve().parent.parent / "casepilot.db"


def _conn():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, api_info TEXT, title TEXT,
        category TEXT, priority TEXT, steps TEXT, expected TEXT,
        assertion TEXT, rationale TEXT, created_at REAL)""")
    return c


def save_cases(api_info: str, cases: list):
    c = _conn()
    for x in cases:
        c.execute("INSERT INTO cases (api_info,title,category,priority,steps,expected,assertion,rationale,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (api_info, x.get("title", ""), x.get("category", ""), x.get("priority", ""),
                   x.get("steps", ""), x.get("expected", ""), json.dumps(x.get("assertion", {}), ensure_ascii=False),
                   x.get("rationale", ""), time.time()))
    c.commit(); c.close()


def list_cases(limit=50) -> list:
    c = _conn()
    rows = c.execute("SELECT id,api_info,title,category,priority,steps,expected,assertion,rationale,created_at FROM cases ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    keys = ["id", "api_info", "title", "category", "priority", "steps", "expected", "assertion", "rationale", "created_at"]
    return [dict(zip(keys, r)) for r in rows]


def style_hint(sample_n=8) -> str:
    """亮点③：从历史用例抽风格特征（命名/分类偏好/断言偏好）给生成器。"""
    cases = list_cases(sample_n)
    if not cases:
        return ""
    lines = []
    for c in cases:
        a = json.loads(c["assertion"]) if isinstance(c["assertion"], str) else c["assertion"]
        lines.append(f"- [{c['category']}/{c['priority']}] {c['title']} | 断言类型:{a.get('type', '?')}")
    return "历史用例风格样本（命名与断言偏好）：\n" + "\n".join(lines)


def extend_from(cases_ids: list, api_info: str) -> str:
    """亮点②：取指定历史用例作为续写上下文。"""
    c = _conn()
    ph = ",".join("?" * len(cases_ids))
    rows = c.execute(f"SELECT title,category,steps,expected FROM cases WHERE id IN ({ph})", cases_ids).fetchall()
    c.close()
    return "\n".join(f"- [{r[1]}] {r[0]} | {r[2]} → {r[3]}" for r in rows)
