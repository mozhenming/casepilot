# CasePilot 演示截图采集（供合成演示视频）
import time, pathlib
from patchright.sync_api import sync_playwright

OUT = pathlib.Path(r"E:\doubaowoke\简历优化投递面试站\04-面试\项目资料\CasePilot\演示截图")
OUT.mkdir(parents=True, exist_ok=True)

def main():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.goto("http://127.0.0.1:8600", wait_until="domcontentloaded")
        time.sleep(2)
        pg.screenshot(path=str(OUT / "01_首页.png"))
        print("01 ✅", flush=True)

        # 填接口信息（自带 demo 接口）
        pg.fill("#api_info", "GET http://127.0.0.1:8600/api/ping?msg=hi，参数 msg(string,选填,默认pong)，返回 {echo, len}")
        pg.fill("#case_count", "8")
        time.sleep(0.5)
        pg.screenshot(path=str(OUT / "02_输入接口.png"))
        print("02 ✅", flush=True)

        # 生成
        pg.click("button:has-text('生成用例')")
        time.sleep(40)
        pg.screenshot(path=str(OUT / "03_生成结果.png"))
        print(f"03 ✅", flush=True)

        # 执行
        pg.click("button:has-text('批量执行')")
        time.sleep(5)
        pg.screenshot(path=str(OUT / "04_执行报告.png"))
        print("04 ✅", flush=True)

        # 自检
        pg.click("button:has-text('用例自检')")
        time.sleep(3)
        pg.screenshot(path=str(OUT / "05_自检.png"))
        print("05 ✅", flush=True)

        # GitHub
        pg.goto("https://github.com/mozhenming/casepilot", wait_until="domcontentloaded")
        time.sleep(4)
        pg.screenshot(path=str(OUT / "06_GitHub.png"))
        print("06 ✅ 全部完成", flush=True)
        b.close()

if __name__ == "__main__":
    main()
