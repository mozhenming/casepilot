"""把 v1 的历史用例库迁进 v2 的 store（幂等，只读源库）。

用法：
    python scripts/migrate_v1_history.py --src "D:/code work/gitcode/casepilot/legacy/v1/casepilot.db"
    python scripts/migrate_v1_history.py --src ... --dry     # 只统计不写

规则（与《改造计划》A1 一致）：
- 老用例的 steps 是自然语言，落 manual 字段，不再当作可执行用例（legacy=1）；
- 风格 few-shot 允许用 legacy 补齐，但注入时标 [legacy]（风格≠可执行）。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import store  # noqa: E402


def read_v1(src: pathlib.Path) -> list[dict]:
    con = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT id,api_info,title,category,priority,steps,expected,assertion,rationale,created_at "
            "FROM cases ORDER BY id").fetchall()
    finally:
        con.close()
    keys = ["legacy_id", "api_info", "title", "category", "priority",
            "steps", "expected", "assertion", "rationale", "created_at"]
    return [dict(zip(keys, r)) for r in rows]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT.parent / "casepilot.db"))
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    src = pathlib.Path(args.src)
    if not src.exists():
        print(f"[FAIL] 源库不存在：{src}")
        return 2

    items = read_v1(src)
    print(f"[INFO] 源库用例 {len(items)} 条：{src}")

    if args.dry:
        print("[DRY] 不落库")
        return 0

    added = 0
    for it in items:
        if store.upsert_legacy_case(it):
            added += 1

    total = store.count_cases()
    legacy = store.count_cases(legacy=True)
    hint = store.style_hint(8)
    print(f"[OK] 新插入 {added} 条，库内总 {total} 条（legacy={legacy}）")
    print(f"[OK] 风格样本：normal={hint['normal']} legacy={hint['legacy']}")

    if total - legacy != 0 and legacy == 0:
        print("[WARN] legacy 计数异常")
        return 3
    if len(items) != legacy:
        print(f"[WARN] 条数不一致：源 {len(items)} vs 库内 legacy {legacy}")
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
