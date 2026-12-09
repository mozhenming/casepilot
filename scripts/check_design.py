"""收轮检查三件套的总入口：token / emoji / css 一起跑，任一红则红。

用法：python scripts/check_design.py
DESIGN.md 里写的「三件套 exit 0」，指的就是这条命令。
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    bad = 0
    for name in ("check_tokens", "check_emoji", "check_css"):
        code = load(name).main()
        bad += 1 if code else 0
    print(f"设计三件套：{'全部通过' if not bad else f'{bad} 项未通过'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
