"""回归总调度：一条命令跑完全部自检，落一份机器可读的回归记录。

跑法：
    python scripts/run_all.py                 # 冒烟 + 安全/流量/代理面板 + 前端驱动
    python scripts/run_all.py --with-eval 5   # 再跑金标前 5 题（花模型额度，慢）
    python scripts/run_all.py --base http://127.0.0.1:8600

产物：runs/regression-<时间>.json 与 runs/last_regression.json（历史页读它）。
退出码：0 全绿；1 有红项。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
RUNS = ROOT / "runs"

STEPS = [
    ("设计三件套（token/emoji/css）", ["scripts/check_design.py"], False),
    ("接口引擎冒烟", ["tests/api_smoke.py"], True),
    ("界面引擎冒烟", ["tests/ui_smoke.py"], True),
    ("安全边界", ["tests/test_safety.py"], False),
    ("流量转用例+断言分层", ["tests/test_traffic.py"], True),
    ("代理面板驱动", ["tests/drive_agent.py"], True),
]


def run(name: str, args: list[str], base: str, needs_base: bool = True) -> dict:
    cmd = [PY] + [str(ROOT / a) for a in args]
    if needs_base:
        cmd.append(base)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="ignore")
    out = (p.stdout or "") + (p.stderr or "")
    tail = "\n".join([ln for ln in out.strip().splitlines()[-6:]])
    print(f"{'✓' if p.returncode == 0 else '✗'} {name}  {int((time.time() - t0) * 1000)}ms")
    if p.returncode != 0:
        print("   " + tail.replace("\n", "\n   "))
    return {"name": name, "ok": p.returncode == 0, "ms": int((time.time() - t0) * 1000), "tail": tail}


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT),
                              capture_output=True, text=True).stdout.strip()
    except Exception:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8600")
    ap.add_argument("--with-eval", type=int, default=0, help="跑金标前 N 题")
    ap.add_argument("--skip-ui", action="store_true", help="跳过需要浏览器的项")
    a = ap.parse_args()

    RUNS.mkdir(exist_ok=True)
    print(f"回归开始 {datetime.now():%Y-%m-%d %H:%M:%S}  base={a.base}")
    checks = []
    for name, args, needs_base in STEPS:
        if a.skip_ui and (("界面" in name and "冒烟" in name) or "驱动" in name):
            continue
        checks.append(run(name, args, a.base, needs_base))

    if a.with_eval:
        name = f"金标抽样 {a.with_eval} 题"
        cmd = [PY, str(ROOT / "tests/eval/run_eval.py"), "--limit", str(a.with_eval), "--no-judge"]
        t0 = time.time()
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="ignore")
        ok = p.returncode == 0
        print(f"{'✓' if ok else '✗'} {name}")
        checks.append({"name": name, "ok": ok, "ms": int((time.time() - t0) * 1000),
                       "tail": (p.stdout or "")[-400:]})

    total = len(checks)
    passed = sum(1 for c in checks if c["ok"])
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "commit": git_head(), "base": a.base,
           "total": total, "passed": passed, "green": passed == total, "checks": checks}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (RUNS / f"regression-{stamp}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    (RUNS / "last_regression.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"结果：{passed}/{total} 通过 → runs/last_regression.json")
    return 0 if rec["green"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

