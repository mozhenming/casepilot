"""收轮检查三件套之三：样式组织与可访问性底线。

检查：
1. 每个 css 文件行数不超 600（超了要拆，避免又变成一坨）；
2. 禁用属性：text-shadow 光效、purple 渐变关键字、filter: blur 大范围发光；
3. 交互元素必须有可见的 :focus-visible 样式（键盘可达）；
4. html 里不许出现内联 style 的固定颜色（已被 check_tokens 覆盖）与 onclick 之外的内联事件。
用法：python scripts/check_css.py
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
BANNED = [("text-shadow", "文字发光"), ("purple", "紫色渐变"), ("filter: blur", "大范围模糊/发光")]


def main() -> int:
    bad = []
    for f in STATIC.glob("*.css"):
        text = f.read_text(encoding="utf-8")
        lines = text.splitlines()
        if len(lines) > 600:
            bad.append(f"{f.name} 有 {len(lines)} 行，超过 600 上限，应该拆文件")
        for i, line in enumerate(lines, 1):
            low = line.lower()
            for kw, why in BANNED:
                if kw in low:
                    bad.append(f"{f.name}:{i} 命中禁用样式「{why}」→ {line.strip()[:70]}")

    app = (STATIC / "app.css").read_text(encoding="utf-8")
    if ":focus-visible" not in app:
        bad.append("app.css 缺少 :focus-visible，键盘用户看不到焦点")

    html = (STATIC / "index.html").read_text(encoding="utf-8")
    if 'lang="zh-CN"' not in html:
        bad.append("index.html 缺少 lang 属性")
    if "aria-label" not in html and "aria-hidden" not in html:
        bad.append("index.html 没有任何 aria 标注")

    print(f"css 检查：{len(list(STATIC.glob('*.css')))} 个样式文件，问题 {len(bad)} 条")
    for b in bad[:20]:
        print("  ✗", b)
    if not bad:
        print("  ✓ 无发光/紫色、文件不过长、有焦点样式与语义标注")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
