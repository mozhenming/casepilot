"""评测入口：跑 20 题，输出可对比的报告，并把结果落进 baseline.json / last_run.json。

用法：
    python tests/eval/run_eval.py                 # 全量跑，写 last_run.json
    python tests/eval/run_eval.py --baseline       # 同时刷新 baseline.json（收编后立基线用）
    python tests/eval/run_eval.py --limit 5        # 先跑 5 题冒烟
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import dataset  # noqa: E402
import scorer  # noqa: E402
import solver  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=solver.DEFAULT_BASE)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--no-judge", action="store_true")
    args = ap.parse_args()

    items = dataset.GOLDEN[: args.limit] if args.limit else dataset.GOLDEN
    rows, t0 = [], time.time()

    for i, (cat, api, points) in enumerate(items, 1):
        res = solver.solve(api, base=args.base)
        row = {"no": i, "category": cat, "api": api, "ok": res["ok"], "elapsed_ms": res["elapsed_ms"],
               "error": res.get("error", ""), "cases": len(res.get("cases") or [])}
        if res["ok"]:
            st = scorer.struct_check(res["data"])
            row["struct"] = st["score"]
            row["struct_items"] = st["items"]
            row["truncated"] = bool((res.get("meta") or {}).get("truncated"))
            if not args.no_judge:
                j = scorer.judge(res["cases"], points)
                row["judge"] = j["score"]
                row["judge_ok"] = j["ok"]
                if not j["ok"]:
                    row["judge_raw"] = j.get("raw", "")[:120]
        rows.append(row)
        flag = "OK " if res["ok"] else "ERR"
        extra = f"结构 {row.get('struct', '-')}/4 judge {row.get('judge', '-')}" if res["ok"] else row["error"]
        print(f"[{i:02d}/{len(items)}] {flag} {cat:4s} {res['elapsed_ms']:6d}ms 用例{row['cases']:2d} {extra}")

    gen_ok = sum(1 for r in rows if r["ok"])
    judged = [r for r in rows if r.get("judge", -1) >= 0]
    struct_full = sum(1 for r in rows if r.get("struct") == 4)
    struct_all = sum(r.get("struct", 0) for r in rows if r["ok"])
    struct_max = 4 * gen_ok if gen_ok else 1
    summary = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base": args.base,
        "total": len(rows),
        "generated_ok": gen_ok,
        "generate_rate": round(gen_ok / len(rows) * 100, 1) if rows else 0.0,
        "struct_full": struct_full,
        "struct_score_sum": struct_all,
        "struct_rate": round(struct_all / struct_max * 100, 1) if gen_ok else 0.0,
        "judge_samples": len(judged),
        "judge_parse_rate": round(len(judged) / gen_ok * 100, 1) if gen_ok else 0.0,
        "judge_points_hit": round(sum(r["judge"] for r in judged) / len(judged) / 4 * 100, 1) if judged else 0.0,
        "avg_elapsed_ms": int(sum(r["elapsed_ms"] for r in rows) / len(rows)) if rows else 0,
        "wall_ms": int((time.time() - t0) * 1000),
        "by_category": {},
    }
    for cat in dataset.by_category():
        sub = [r for r in rows if r["category"] == cat]
        ok = [r for r in sub if r["ok"]]
        summary["by_category"][cat] = {
            "n": len(sub), "ok": len(ok),
            "struct_avg": round(sum(r.get("struct", 0) for r in ok) / len(ok), 2) if ok else 0,
            "judge_avg": round(sum(r["judge"] for r in ok if r.get("judge", -1) >= 0)
                               / max(1, len([r for r in ok if r.get("judge", -1) >= 0])), 2) if ok else 0,
        }

    out = {"summary": summary, "rows": rows}
    (HERE / "last_run.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.baseline:
        (HERE / "baseline.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n".join([
        "-" * 56,
        f"生成成功 {gen_ok}/{summary['total']}（{summary['generate_rate']}%）",
        f"结构满分 {struct_full}/{gen_ok}，结构得分率 {summary['struct_rate']}%",
        f"judge 解析率 {summary['judge_parse_rate']}%，要点命中 {summary['judge_points_hit']}%",
        f"单题均耗时 {summary['avg_elapsed_ms']}ms，总墙钟 {summary['wall_ms']}ms",
    ]))
    return 0 if gen_ok == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
