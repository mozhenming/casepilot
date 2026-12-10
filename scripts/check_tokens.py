"""收轮检查三件套之一：设计 token 与颜色纪律。

规则（对应 docs/DESIGN.md §Don'ts）：
1. 除 static/tokens.css 外，任何 .css / .html 里不许出现硬编码颜色（#rgb/#rrggbb/rgb()/hsl()）；
2. 所有 var(--x) 必须在 tokens.css 里有定义；
3. 不许用 !important 兜样式（除 tokens.css 的 theme 覆盖）。
用法：python scripts/check_tokens.py   退出码 0=通过 1=有问题
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
COLOR = re.compile(r"(?<![&\w])#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
VAR_USE = re.compile(r"var\(\s*(--[a-z0-9-]+)")
VAR_DEF = re.compile(r"^\s*(--[a-z0-9-]+)\s*:", re.M)
SKIP = {"tokens.css"}
# prefers-reduced-motion 里用 !important 压制动效是无障碍标准写法，放行
ALLOW_IMPORTANT = re.compile(r"prefers-reduced-motion|animation-duration:\s*1ms|transition-duration:\s*1ms")


def main() -> int:
    tokens = (STATIC / "tokens.css").read_text(encoding="utf-8")
    defined = set(VAR_DEF.findall(tokens))
    bad: list[str] = []
    used: set[str] = set()

    for f in list(STATIC.glob("*.css")) + list(STATIC.glob("*.html")) + list(STATIC.glob("*.js")):
        if f.name in SKIP:
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if COLOR.search(line):
                bad.append(f"{f.name}:{i} 硬编码颜色 → {line.strip()[:80]}")
            if "!important" in line and not ALLOW_IMPORTANT.search(line):
                bad.append(f"{f.name}:{i} 使用了 !important")
            used.update(VAR_USE.findall(line))

    missing = sorted(v for v in used if v not in defined)
    for v in missing:
        bad.append(f"变量未定义：{v}")

    print(f"token 检查：{len(defined)} 个变量，被引用 {len(used)} 个，问题 {len(bad)} 条")
    for b in bad[:20]:
        print("  ✗", b)
    if not bad:
        print("  ✓ 颜色全部走变量，无未定义变量，无 !important")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
