"""一条龙体验手册 · 完整演示录屏（星辰商城为靶子，六站全流程）
前置：星辰商城(8700) 与 CasePilot(8600) 都在运行。
用法：python scripts/record_handbook_demo.py   → runs/video/handbook-demo.webm
"""
import json
import pathlib
import random
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "video"
OUT.mkdir(parents=True, exist_ok=True)
SHOP = "http://127.0.0.1:8700"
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

SPEC_A = ("登录与购物车链路：1) POST /api/login {username*,password*} 登录返回 token，错密码 401；"
    "2) GET /api/cart 购物车：游客返回空、无效 token 返回 401；3) POST /api/cart/add {product_id*,quantity 1-99} 加购。"
    "【业务规则】游客购物车返回空；无效 token 401；quantity 边界 1-99。")
SPEC_B = ("订单链路：1) POST /api/orders {product_id*,quantity} 下单：amount=单价乘数量、真扣库存、同参数 10 秒幂等、库存不足 409；"
    "2) POST /api/orders/{id}/cancel 取消恢复库存，已取消再取消 409。"
    "【业务规则】金额=单价乘数量；库存真扣减；重复提交幂等；取消恢复库存。")
PRD = ("【业务规则】游客购物车返回空；无效 token 返回 401；金额=单价×数量供核对；库存真扣减；"
       "重复提交幂等；取消恢复库存；登出 token 失效；quantity 边界 1-99。")
STYLE = "【用例风格】断言只认：状态码/响应字段具体值/响应结构/明确比较规则；每条带设计理由。"

banner_calls = []


def banner(pg, text, wait=1000):
    print(f"[步骤] {text}", flush=True)
    pg.evaluate(BANNER_JS, text)
    pg.wait_for_timeout(wait)


def main() -> int:
    u = "demo" + str(random.randint(10000, 99999))
    har_path = OUT / "shop-traffic.har"
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)

        # ===== 阶段 0：真实操作商城并抓流量（HAR） =====
        ctx_h = b.new_context(viewport={"width": 1280, "height": 800},
                              record_har_path=str(har_path))
        ph = ctx_h.new_page()
        ph.on("dialog", lambda d: d.accept())
        try:
            banner(ph, "第 1 步 · 被测对象：星辰商城（本地真实商城）—— 先当用户逛一逛", 1500)
            ph.goto(SHOP, wait_until="domcontentloaded")
            ph.wait_for_timeout(800)
            banner(ph, "第 1 步 · 注册并登录（随手造个账号）", 1200)
            ph.click("#auth-btn")
            ph.wait_for_timeout(400)
            ph.click("#tab-reg")
            ph.fill("#f-user", u)
            ph.fill("#f-email", "a@b.com")
            ph.fill("#f-pass", "123456")
            ph.click("text=确 定")
            ph.wait_for_timeout(700)
            ph.click("#tab-login")
            ph.fill("#f-user", u)
            ph.fill("#f-pass", "123456")
            ph.click("text=确 定")
            ph.wait_for_timeout(900)
            banner(ph, "第 1 步 · 搜索商品、加购（这些操作会被录成流量）", 1200)
            ph.fill("#q", "键盘")
            ph.keyboard.press("Enter")
            ph.wait_for_timeout(700)
            ph.click("text=加入购物车")
            ph.wait_for_timeout(500)
            ph.on("dialog", lambda d: d.accept())
            ph.click("text=加入购物车")
            ph.wait_for_timeout(700)
            banner(ph, "第 1 步 · 流量已记录（HAR 行车记录仪）—— 玩法：F12 也能手动导", 1400)
        except Exception as e:
            print("商城操作阶段异常（继续）:", e)
        finally:
            ctx_h.close()  # HAR 落盘

        # ===== 主录制上下文 =====
        ctx = b.new_context(viewport={"width": 1280, "height": 800},
                            record_video_dir=str(OUT),
                            record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        try:
            pg.goto(BASE + "/", wait_until="domcontentloaded")
            banner(pg, "CasePilot 一条龙体验 · 六站全流程（靶场：星辰商城）", 1800)

            # 第 2 站：喂料生成（拆模块——一轮一条链路，稳且快）
            banner(pg, "第 2 站 · 喂料生成：按模块拆分（第 1 轮：登录+购物车链路）", 1400)
            pg.fill("#api-target", SPEC_A)
            try:
                pg.fill("#api-refs", STYLE)
                pg.fill("#api-count", "5")
            except Exception:
                pass
            pg.click("#api-gen-btn")
            pg.wait_for_selector("#api-cases-panel table tr", timeout=240_000)
            banner(pg, "第 2 站 · 第 1 轮完成：拆小料 30-60 秒稳出（设计理由都在）", 2200)
            banner(pg, "第 2 站 · 第 2 轮：换料再生成（订单链路）", 1300)
            pg.fill("#api-target", SPEC_B)
            pg.click("#api-gen-btn")
            pg.wait_for_timeout(2500)
            try:
                pg.wait_for_selector("#api-cases-panel table tr", timeout=240_000)
            except Exception:
                pass
            banner(pg, "第 2 站 · 两轮用例就绪 —— 拆模块是最佳实践", 1800)

            # 第 3 站：执行
            banner(pg, "第 3 站 · 执行：base_url 指向商城，真发请求真断言", 1300)
            try:
                pg.fill("#api-base", SHOP)
            except Exception:
                pass
            pg.click("#api-run-btn")
            pg.wait_for_timeout(8000)
            banner(pg, "第 3 站 · 通过率与断言分层 L1-L5 出来了（红的是真发现）", 2200)

            # 第 4 站：报告
            banner(pg, "第 4 站 · 打开单文件 HTML 报告（可离线发人）", 1200)
            try:
                with pg.context.expect_page(timeout=8000) as newp:
                    pg.click('a:has-text("打开 HTML 报告")')
                rp = newp.value
                rp.wait_for_timeout(1800)
                rp.close()
            except Exception:
                pass

            # 第 5 站：界面测试
            banner(pg, "第 5 站 · 界面测试：对商城页面生成点击步骤并真跑", 1300)
            pg.click('button[data-view="ui"]')
            pg.wait_for_timeout(700)
            pg.fill("#ui-url", SHOP)
            try:
                pg.click('button[onclick="fillDemoUi()"]')
                pg.wait_for_timeout(500)
            except Exception:
                pass
            try:
                pg.fill("#ui-url", SHOP)
            except Exception:
                pass
            pg.click("#ui-gen-btn")
            try:
                pg.wait_for_selector("#ui-cases table tr", timeout=150_000)
                pg.click("#ui-run-btn")
                pg.wait_for_timeout(11_000)
                banner(pg, "第 5 站 · 界面用例执行完成（每步截图留证）", 1800)
            except Exception as e:
                banner(pg, f"第 5 站 · 界面测试（演示略过：{type(e).__name__}）", 1500)

            # 第 6 站：浏览器代理
            banner(pg, "第 6 站 · 浏览器代理：一句话目标 → AI 自己开浏览器干活", 1400)
            pg.click('button[data-view="agent"]')
            pg.wait_for_timeout(700)
            try:
                pg.fill("#agent-url", SHOP)
                pg.fill("#agent-goal",
                        f"注册账号 {u}9/123456（邮箱 a@b.com）并登录，搜索键盘加入购物车，下单 2 件，核对订单金额是 798")
            except Exception:
                pass
            banner(pg, "第 6 站 · 开始：动作时间线每步截图 + 理由，全程透明", 1300)
            pg.click("#agent-btn")
            pg.wait_for_timeout(35_000)
            banner(pg, "第 6 站 · 会话完成 —— 可导出可独立运行的 Playwright 脚本", 1800)

            # 第 7 站：HAR 流量固化
            banner(pg, "第 7 站 · 流量固化：把刚才真实操作的 HAR 丢进来", 1300)
            pg.click('button[data-view="api"]')
            pg.wait_for_timeout(600)
            if har_path.exists():
                try:
                    pg.set_input_files("#api-har", str(har_path))
                    pg.wait_for_timeout(4500)
                    banner(pg, "第 7 站 · 真实流量已固化为带断言的回归用例（零描述）", 2000)
                except Exception:
                    banner(pg, "第 7 站 · 流量固化（上传演示略过）", 1400)
            else:
                banner(pg, "第 7 站 · 流量固化（HAR 缺失略过）", 1400)

            # 第 8 站：历史
            banner(pg, "第 8 站 · 执行历史：通过率趋势 + 回归卡片", 1300)
            pg.click('button[data-view="history"]')
            pg.wait_for_timeout(2500)
            banner(pg, "六站完毕 · 生成 → 执行 → 报告 → 界面 → 代理 → 流量固化 → 回归", 2600)
        except Exception as e:
            print("主录制异常（已尽量录到出错点）:", e)
        finally:
            video_path = pg.video.path() if pg.video else None
            ctx.close()
            b.close()
        if video_path:
            dst = OUT / "handbook-demo.webm"
            pathlib.Path(video_path).replace(dst)
            print("视频产出:", dst, f"({dst.stat().st_size // 1024} KB)")
        return 0


if __name__ == "__main__":
    sys.exit(main())
