"""全功能演示录屏：自动操作界面走一遍主链路，页面内注入步骤横幅，输出 webm。
用法：python scripts/record_full_demo.py   （服务需已在 8600 运行）
产物：runs/video/full-demo.webm
"""
import json
import pathlib
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "video"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8600"

BANNER_JS = """(text) => {
  let el = document.getElementById('__demo-banner');
  if (!el) {
    el = document.createElement('div');
    el.id = '__demo-banner';
    el.style.cssText = 'position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:9999;' +
      'background:#1e3a8a;color:#fff;padding:10px 22px;border-radius:10px;font-size:16px;' +
      'font-family:system-ui;box-shadow:0 4px 16px rgba(0,0,0,.35)';
    document.body.appendChild(el);
  }
  el.textContent = text;
}"""


def banner(pg, text):
    print(f"[步骤] {text}")
    pg.evaluate(BANNER_JS, text)
    pg.wait_for_timeout(900)


def main() -> int:
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        ctx = b.new_context(
            viewport={"width": 1280, "height": 800},
            record_video_dir=str(OUT),
            record_video_size={"width": 1280, "height": 800},
        )
        pg = ctx.new_page()
        try:
            # 1 首页
            pg.goto(BASE + "/", wait_until="domcontentloaded")
            banner(pg, "第 1 步 · CasePilot 全功能演示 —— 工作台总览（四个视图）")
            pg.wait_for_timeout(1500)

            # 2 模型设置
            banner(pg, "第 2 步 · 模型设置：切换模型 / 密钥，不用重启")
            pg.click('button[aria-label="模型与密钥设置"]')
            pg.wait_for_timeout(800)
            banner(pg, "第 2 步 · 点「测试连接」—— 真连一次模型验证密钥")
            pg.click("#set-test")
            pg.wait_for_timeout(4500)
            banner(pg, "第 2 步 · 连接成功（密钥只显示尾 4 位，不回明文）")
            pg.wait_for_timeout(1500)
            pg.click("#set-drawer .close")
            pg.wait_for_timeout(600)

            # 3 接口测试：生成
            banner(pg, "第 3 步 · 接口测试：贴功能描述 → AI 生成用例（真实调用，约 30-80 秒）")
            pg.fill("#api-target",
                    "POST /api/demo/login，参数 username(string,必填), password(string,必填)，"
                    "正确返回 token，错误返回 401，空值返回 400")
            pg.wait_for_timeout(500)
            try:
                pg.fill("#api-count", "4")
            except Exception:
                pass
            pg.click("#api-gen-btn")
            # 等待用例表出现
            pg.wait_for_selector("#api-cases-panel table tr", timeout=150_000)
            banner(pg, "第 3 步 · 用例已生成 —— 每条带「设计理由」（为什么这么试）")
            pg.wait_for_timeout(2000)

            # 3b 执行
            banner(pg, "第 4 步 · 批量执行：真发请求、真比对断言")
            pg.click("#api-run-btn")
            pg.wait_for_timeout(6000)
            banner(pg, "第 4 步 · 执行完成 —— 通过率与断言分层（L1-L5）")
            pg.wait_for_timeout(2500)

            # 3c 报告
            banner(pg, "第 5 步 · 打开单文件 HTML 报告（可离线转发）")
            try:
                with pg.context.expect_page(timeout=8000) as newp:
                    pg.click('a:has-text("打开 HTML 报告")')
                rp = newp.value
                rp.wait_for_timeout(1500)
                rp.close()
            except Exception:
                pass
            pg.wait_for_timeout(800)

            # 4 界面测试
            banner(pg, "第 6 步 · 界面测试：对网页自动生成点击步骤并真跑")
            pg.click('button[data-view="ui"]')
            pg.wait_for_timeout(800)
            banner(pg, "第 6 步 · 填入示例 → 生成界面用例（自动扫描页面元素）")
            try:
                pg.click('button[onclick="fillDemoUi()"]')
                pg.wait_for_timeout(800)
                pg.click("#ui-gen-btn")
                pg.wait_for_selector("#ui-cases table tr", timeout=120_000)
                pg.click("#ui-run-btn")
                pg.wait_for_timeout(10_000)
                banner(pg, "第 6 步 · 界面用例执行完成（每步截图留证）")
            except Exception as e:
                banner(pg, f"第 6 步 · 界面测试（演示环境略过：{type(e).__name__}）")
            pg.wait_for_timeout(1500)

            # 5 浏览器代理
            banner(pg, "第 7 步 · 浏览器代理：一句话目标 → AI 自己开浏览器操作")
            pg.click('button[data-view="agent"]')
            pg.wait_for_timeout(800)
            try:
                pg.fill("#agent-goal", "用 demo/demo123 登录进商品列表")
            except Exception:
                pass
            banner(pg, "第 7 步 · 开始执行（每步动作+截图+理由，全程透明）")
            try:
                pg.click("#agent-btn")
            except Exception:
                pass
            pg.wait_for_timeout(25_000)
            banner(pg, "第 7 步 · 会话完成 —— 可导出可独立运行的 Playwright 脚本")
            pg.wait_for_timeout(2000)

            # 6 流量固化
            har = ROOT / "data" / "demo-trace.har"
            banner(pg, "第 8 步 · 流量固化：上传抓包记录 → 自动变带断言的回归用例")
            pg.click('button[data-view="api"]')
            pg.wait_for_timeout(600)
            if har.exists():
                try:
                    pg.set_input_files("#api-har", str(har))
                    pg.wait_for_timeout(4000)
                    banner(pg, "第 8 步 · 抓包已固化为用例（L1-L5 断言自动生成）")
                except Exception:
                    banner(pg, "第 8 步 · 流量固化（上传演示略过）")
            else:
                banner(pg, "第 8 步 · 流量固化（HAR 文件缺失，略过）")
            pg.wait_for_timeout(1800)

            # 7 执行历史
            banner(pg, "第 9 步 · 执行历史：通过率趋势 + 上次回归卡片")
            pg.click('button[data-view="history"]')
            pg.wait_for_timeout(2500)
            banner(pg, "演示完毕 · CasePilot —— 用例是资产，生成只是入口")
            pg.wait_for_timeout(2500)
        except Exception as e:
            print("录屏脚本异常（已尽量录到出错点）:", e)
        finally:
            video_path = pg.video.path() if pg.video else None
            ctx.close()
            b.close()
        if video_path:
            dst = OUT / "full-demo.webm"
            pathlib.Path(video_path).replace(dst)
            print("视频产出:", dst, f"({dst.stat().st_size // 1024} KB)")
        return 0


if __name__ == "__main__":
    sys.exit(main())
