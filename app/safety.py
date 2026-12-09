"""浏览器代理的安全边界（红线级，代码里写死，不靠配置放宽）。

四条：
1. 协议白名单：只允许 http/https（file:/javascript:/data:/ftp:/chrome: 一律拒）；
2. 域名白名单：默认只放本机回环 + 显式 allow_external 的用户确认；
3. 只读模式：非本地目标强制 readonly，写类动作直接拒；
4. 验证码/风控检测：命中关键词即停（blocked）。
另外：每次导航（含重定向）都重新校验落地 URL。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

ALLOWED_SCHEMES = ("http", "https")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

# 写类动作：readonly 下禁止
WRITE_ACTIONS = {"click", "fill", "press", "select", "hover", "scroll"}

CAPTCHA_HINTS = ("验证码", "captcha", "滑块", "安全验证", "请完成验证", "人机验证", "滑动验证")


class SafetyError(PermissionError):
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


def parse(url: str):
    return urlparse((url or "").strip())


def is_local(url: str) -> bool:
    u = parse(url)
    return (u.hostname or "").lower() in LOCAL_HOSTS


def check_scheme(url: str) -> None:
    u = parse(url)
    scheme = (u.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SafetyError("SAFETY_SCHEME", f"只允许 http/https，拒绝 {scheme or '空'} 协议",
                          "浏览器代理不会打开本地文件或脚本协议")
    if not u.netloc:
        raise SafetyError("SAFETY_URL", "地址缺少主机名", "写成 http://host/path 的完整形式")


def check_target(url: str, *, allow_external: bool = False) -> bool:
    """通过则返回是否本地；不通过抛 SafetyError。"""
    check_scheme(url)
    if is_local(url):
        return True
    if not allow_external:
        raise SafetyError("SAFETY_HOST", f"目标 {parse(url).hostname} 不在白名单",
                          "默认只测本机页面；确需外站请在启动时勾选并确认")
    return False


def check_action(action: str, readonly: bool) -> None:
    if readonly and action in WRITE_ACTIONS:
        raise SafetyError("SAFETY_READONLY", f"只读模式下不允许 {action}",
                          "非本地目标默认只读，避免误操作")


def detect_captcha(text: str) -> str | None:
    low = (text or "").lower()
    for kw in CAPTCHA_HINTS:
        if kw.lower() in low:
            return kw
    return None


def safe_rel(path: str) -> str:
    """把会话产物路径收敛到安全字符集，防目录穿越。"""
    return re.sub(r"[^A-Za-z0-9._-]", "_", path)[:120]
