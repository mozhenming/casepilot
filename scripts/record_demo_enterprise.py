"""一条龙体验录屏（企业版商城 8700 为靶子）—— 六站全流程，重录版。

前置：企业版商城(http://127.0.0.1:8700) 与 CasePilot(http://127.0.0.1:8600) 都在跑，
      且商城用干净库（orders=0），否则录到的是被测试污染的数据。
用法：python scripts/record_demo_enterprise.py
产出：runs/video/enterprise-demo.webm（后续用 ffmpeg 转 mp4 并压掉等待段）
"""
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
    el.style.cssText = 'position:fixed;bottom:18px;left:50%;transform:translateX(-50%);z-index:9999;' +
      'pointer-events:none;' +
      'background:#1e3a8a;color:#fff;padding:10px 22px;border-radius:10px;font-size:16px;' +
      'font-family:system-ui;box-shadow:0 4px 16px rgba(0,0,0,.35)';
    document.body.appendChild(el);
  }
  el.textContent = text;
}"""

SPEC = (
    "企业版商城接口（Base http://127.0.0.1:8700）：\n"
    "1) POST /api/v1/auth/login {username*,password*} 登录返回 data.token；密码错 401 文案「用户名或密码错误」；缺参 422\n"
    "2) GET /api/v1/cart 需要 Authorization: Bearer {{token}}；不带 token 是游客，返回 200 空车；伪 token 401\n"
    "3) POST /api/v1/cart/items {sku_id*,qty 1-99} 加购；qty 0 或 100 越界 422\n"
    "4) POST /api/v1/orders {address_id?} 下单：不传用默认地址，没有默认地址 422「请先添加收货地址」；"
    "金额按整数分（39900×2=79800）；库存按 SKU 条件扣减，不足 409 且不产单；同 Idempotency-Key 重复提交返回同一单号\n"
    "5) POST /api/v1/orders/{order_no}/pay / cancel：状态机 CREATED→PAID→SHIPPED→COMPLETED，"
    "CREATED/PAID→CANCELLED，非法迁移 409；取消回补库存\n"
    "6) GET /api/v1/orders?page=1&size=10 分页，size 1-50（51→422），page 0→422"
)
STYLE = ("【用例风格】断言只认：状态码 / 响应字段具体值 / 响应结构 / 明确比较规则；"
         "每条断言标注层级 L1-L5 与理由；正向链路至少一条业务语义断言。")

banner_log = []


def banner(pg, text, wait=1000):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)
    banner_log.append(text)
    try:
        pg.evaluate(BANNER_JS, text)
    except Exception:
        pass
    pg.wait_for_timeout(wait)


def capture_har(b, har_path: pathlib.Path) -> None:
    """先在商城当一次真实用户，留下 HAR 给第 7 站做流量固化。

    这里用新注册的临时账号，避免把 demo 账号的购物车弄脏（第 6 站代理要用干净购物车演示）。
    """
    u = "demo" + str(random.randint(10000, 99999))
    ctx = b.new_context(viewport={"width": 1280, "height": 800}, record_har_path=str(har_path))
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.accept())
    try:
        banner(pg, "第 1 站 · 被测对象：星辰商城·企业版（分层架构 + 25 个接口）", 1500)
        pg.goto(SHOP, wait_until="domcontentloaded")
        pg.wait_for_timeout(1200)
        banner(pg, "第 1 站 · 注册一个临时账号并登录", 1200)
        pg.click("#auth-btn")
        pg.wait_for_timeout(400)
        pg.click("#tab-reg")
        pg.fill("#f-user", u)
        pg.fill("#f-email", "a@b.com")
        pg.fill("#f-pass", "123456")
        pg.click("#auth-submit")
        pg.wait_for_timeout(1400)
        banner(pg, "第 1 站 · 搜商品 → 选 SKU → 加购（这些请求都被录成流量）", 1200)
        pg.fill("#q", "键盘")
        pg.click("#search-btn")
        pg.wait_for_timeout(900)
        pg.click("#grid .card")
        pg.wait_for_timeout(1100)
        pg.evaluate("() => { const s = document.querySelector('#sku-list');"
                    " const o = [...s.options].find(x => !x.disabled);"
                    " if (o) { s.value = o.value; s.dispatchEvent(new Event('change')); } }")
        pg.fill("#pd-qty", "2")
        pg.click("#btn-add-cart")
        pg.wait_for_timeout(1000)
        pg.click("#cart-btn")
        pg.wait_for_timeout(1000)
        banner(pg, "第 1 站 · 流量已记下（HAR 行车记录仪），下一步喂给 CasePilot", 1500)
    except Exception as e:
        print("商城操作阶段异常（继续）:", type(e).__name__, e)
    finally:
        ctx.close()  # 关 context 才会把 HAR 落盘


def main() -> int:
    har_path = OUT / "enterprise-traffic.har"
    if har_path.exists():
        har_path.unlink()
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        capture_har(b, har_path)

        ctx = b.new_context(viewport={"width": 1280, "height": 800},
                            record_video_dir=str(OUT),
                            record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        video_path = None
        try:
            pg.goto(BASE + "/", wait_until="domcontentloaded")
            banner(pg, "CasePilot 一条龙体验（企业版商城靶场）：生成 → 执行 → 报告 → 界面 → 代理 → 固化", 2200)

            # 第 2 站：喂料生成
            banner(pg, "第 2 站 · 喂料生成：把商城的接口与业务规则贴进去", 1200)
            pg.fill("#api-target", SPEC)
            try:
                pg.fill("#api-data", "username=demo\npassword=demo123\nsku_id=1\nproduct_id=1")
            except Exception:
                pass
            try:
                pg.fill("#api-refs", STYLE)
                pg.fill("#api-count", "5")
            except Exception:
                pass
            banner(pg, "第 2 站 · 测试数据也填了（少了登录账号会黄条提醒——这是本轮的修复点）", 2200)
            pg.click("#api-gen-btn")
            banner(pg, "第 2 站 · 生成中：模型按 方法+路径+断言集 去重，并检查描述里的规则有没有漏测", 4000)
            pg.wait_for_selector("#api-cases-panel table tr", timeout=480_000)
            banner(pg, "第 2 站 · 用例就绪：断言带 L1-L5 层级与理由，漏项会单独提示", 2600)

            # 第 3 站：执行
            banner(pg, "第 3 站 · 执行：base_url 指向企业版商城，真发请求真断言", 1300)
            try:
                pg.fill("#api-base", SHOP)
            except Exception:
                pass
            pg.click("#api-run-btn")
            pg.wait_for_timeout(9000)
            banner(pg, "第 3 站 · 结果出来了：通过率 + 断言分层 + 失败归因（用例问题/疑似缺陷分开）", 2600)

            # 第 4 站：报告
            banner(pg, "第 4 站 · 打开单文件 HTML 报告（失败用例带 curl 最小复现，一键复制）", 1400)
            try:
                with pg.context.expect_page(timeout=10000) as newp:
                    pg.click('a:has-text("打开 HTML 报告")')
                rp = newp.value
                rp.wait_for_timeout(2500)
                rp.close()
            except Exception as e:
                print("报告页打开异常:", type(e).__name__)

            # 第 5 站：界面测试
            banner(pg, "第 5 站 · 界面测试：对商城页面生成点击步骤并真跑（每步截图）", 1300)
            pg.click('button[data-view="ui"]')
            pg.wait_for_timeout(800)
            pg.fill("#ui-url", SHOP)
            try:
                pg.fill("#ui-data", "username=demo\npassword=demo123")
            except Exception:
                pass
            pg.click("#ui-gen-btn")
            banner(pg, "第 5 站 · 界面用例生成中……登录只作前置的用例会复用登录态，省掉重复登录", 3000)
            try:
                pg.wait_for_selector("#ui-cases table tr", timeout=240_000)
                pg.click("#ui-run-btn")
                pg.wait_for_timeout(12000)
                banner(pg, "第 5 站 · 界面用例执行完成（自愈次数与截图都在）", 2200)
            except Exception as e:
                banner(pg, f"第 5 站 · 界面测试演示略过（{type(e).__name__}）", 1600)

            # 第 6 站：浏览器代理
            banner(pg, "第 6 站 · 浏览器代理：一句话目标，AI 自己开浏览器干活", 1300)
            pg.click('button[data-view="agent"]')
            pg.wait_for_timeout(800)
            try:
                pg.fill("#agent-url", SHOP)
                pg.fill("#agent-goal", "用 demo/demo123 登录，搜索键盘，打开第一个商品加入购物车，然后打开购物车确认总价")
                pg.fill("#agent-max-steps", "12")
            except Exception:
                pass
            banner(pg, "第 6 站 · 开始：每步动作 + 截图 + 理由，全程可回看；会话落库，重启也不丢", 1400)
            pg.click("#agent-btn")
            pg.wait_for_timeout(45_000)
            banner(pg, "第 6 站 · 会话结束：可导出独立 Playwright 脚本", 2000)

            # 第 7 站：HAR 流量固化
            banner(pg, "第 7 站 · 流量固化：把刚才真实操作的 HAR 丢进来", 1300)
            pg.click('button[data-view="api"]')
            pg.wait_for_timeout(800)
            if har_path.exists():
                try:
                    pg.set_input_files("#api-har", str(har_path))
                    pg.wait_for_timeout(5000)
                    banner(pg, "第 7 站 · 真实流量已固化成带断言的回归用例（不用写一句话）", 2400)
                except Exception as e:
                    banner(pg, f"第 7 站 · 流量固化略过（{type(e).__name__}）", 1500)
            else:
                banner(pg, "第 7 站 · 流量固化（HAR 未生成，略过）", 1500)

            # 第 8 站：历史
            banner(pg, "第 8 站 · 执行历史：通过率趋势与回归卡片", 1300)
            pg.click('button[data-view="history"]')
            pg.wait_for_timeout(3000)
            banner(pg, "六站完毕 · 生成 → 执行 → 报告 → 界面 → 代理 → 固化 → 回归", 2800)
        except Exception as e:
            print("主录制异常（已录到出错点）:", type(e).__name__, e)
        finally:
            video_path = pg.video.path() if pg.video else None
            ctx.close()
            b.close()
    if video_path:
        dst = OUT / "enterprise-demo.webm"
        pathlib.Path(video_path).replace(dst)
        print("视频产出:", dst, f"({dst.stat().st_size // 1024} KB)")
        print("banner 步数:", len(banner_log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
