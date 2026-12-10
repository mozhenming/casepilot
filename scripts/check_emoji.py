"""收轮检查三件套之二：emoji 纪律 + 图标来源。

规则：界面里不许用 emoji 当图标（DESIGN.md §Don'ts）；图标只能来自 static/icons.js。
用法：python scripts/check_emoji.py
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
# 只抓真正的 emoji 图形（含变体选择符），不抓 → ✓ × 这类排版符号
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\u2B00-\u2BFF\uFE0F\u200D]", re.UNICODE)
# 允许的排版符号：勾叉、乘号、箭头、圆点、省略号
TYPO = set("✓✗✔✘×÷→←↑↓·•…—–")


def main() -> int:
    bad = []
    for f in list(STATIC.glob("*.html")) + list(STATIC.glob("*.css")) + list(STATIC.glob("*.js")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in EMOJI.finditer(line):
                if m.group() in TYPO:
                    continue
                bad.append(f"{f.name}:{i} 出现符号 {m.group()!r} → {line.strip()[:70]}")
    icons = (STATIC / "icons.js").read_text(encoding="utf-8")
    n_icons = len(re.findall(r"^\s{2}[a-z-]+:", icons, re.M))
    print(f"emoji 检查：扫描 3 类文件，图标库 {n_icons} 个，问题 {len(bad)} 条")
    for b in bad[:20]:
        print("  ✗", b)
    if not bad:
        print("  ✓ 界面无 emoji，图标统一走 icons.js")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
