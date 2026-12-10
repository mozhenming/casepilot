# CasePilot · AI 测试用例平台（接口 + 界面 + 浏览器代理）

> 一份用例，四种产物：**人读用例文档 / pytest 脚本 / Playwright 脚本 / 真实执行报告**。
> 再加一个会自己看页面点按钮的浏览器代理，以及一条能跑回归的自检流水线。

一句话定位：**用例是资产，生成只是入口**。后面还有分层断言、真跑执行、失败归因、单文件报告、流量固化、定时回归。

---

## 1. 现在有什么（按能力列，不按模块列）

| 能力 | 说明 | 位置 |
|---|---|---|
| 双引擎 | 接口（httpx 真发请求）与界面（Playwright 真浏览器）共用一套用例模型 | `app/api_runner.py`、`app/ui_runner.py` |
| 用例双读者 | 同一条用例既有给人看的前置/步骤/预期，也有给机器跑的 request/assertions/ui_steps | `app/generator.py` + `app/prompts.py` |
| 断言五层（L1-L5） | 状态码 → 字段存在 → 类型 → 取值约束 → 业务语义，每条断言标出验到哪层 | `app/api_runner.py` |
| 流量转用例 | 浏览器导出的 HAR 直接固化成断言，用例不靠模型编 | `app/traffic.py` |
| 浏览器代理 | 一句话目标 → 每步元素快照 → 决定动作 → 截图+理由；也可录自己手操 | `app/browser_agent.py` |
| 代理产物 | 抓数据出 xlsx、导出可独立运行的 `.py`、把会话步骤当用例复跑出报告 | `/api/agent/scrape|export_script|run_test` |
| 失败归因 | 环境 / 用例 / 疑似缺陷三分，带置信度与原因 | `app/attribution.py` |
| 报告 | 单文件 HTML（截图内嵌）+ 每条断言的 L 层级 + 通过率趋势 + 上次回归卡片 | `app/reports.py`、`/reports/*` |
| 安全边界 | 协议白名单、域名白名单、只读模式、验证码即停、预算三限、急停 | `app/safety.py` + `tests/test_safety.py` |
| 回归自检 | 一条命令跑完六项检查并落机器可读记录 | `scripts/run_all.py` |
| 金标评测 | 20 题数据集 × 三层（dataset/solver/scorer），基线落 `tests/eval/baseline.json` | `tests/eval/` |
| 生成去重 + 漏项检查 | 按「方法+路径+断言集+请求体」签名去重；描述里提到的 4xx/5xx 与规则词没用例覆盖时出 info 提示 | `app/generator.py`、`app/checker.py` |
| 断言分层双指标 | meta 输出 `level_annotated_rate`（模型自己标注率）与 `level_fallback_rate`（兜底推断率），缺 level 用 `infer_level` 补并标 `(推断)` | `app/generator.py`、`app/models.py`、`app/reports.py` |
| 登录态复用 | 同一次执行内，「登录只是前置」的界面用例跳过重复登录（实测登录块耗时降 65%）；登录态没落 cookie/localStorage 时不跳，避免刷新掉线 | `app/ui_runner.py`、`tests/bench_login_reuse.py` |
| 会话持久化 | 代理会话逐步落 `agent_sessions` 表，服务重启后列表与详情仍可查（标 `archived`） | `app/store.py`、`app/browser_agent.py` |
| 失败最小复现 | 失败接口用例自动生成 `curl -sS ...`，报告里一键复制（含 query/headers/json/form 的 shell 转义） | `app/api_runner.py`、`app/reports.py` |

---

## 2. 快速开始

**一键启动：双击 `启动CasePilot.bat`**（自动起服务 + 开浏览器；停止双击 `停止CasePilot.bat`）。命令行方式：

```powershell
cd "."
python -m uvicorn app.main:app --host 127.0.0.1 --port 8600
```

打开 <http://127.0.0.1:8600>。密钥可在界面右上角「**模型设置**」里配置（任意 openai 兼容网关可切换，保存即时生效；写入本机 `.env.local`，**不进 git、不进聊天**）。

- 浏览器优先用本机 Edge/Chrome（`CP_BROWSER_CHANNEL=msedge,chrome,`），没有才退 Chromium。
- Chromium 内核缓存放哪由环境变量 `PLAYWRIGHT_BROWSERS_PATH` 决定（本机已指向 D 盘缓存），**代码里不写死绝对路径**。
- 改后端要重启（没开 `--reload`）；端口占用用 `Get-NetTCPConnection -LocalPort 8600 -State Listen` 找 PID。

### 自带可测对象（断网也能演示）

| 对象 | 地址 | 特点 |
|---|---|---|
| 登录 | `POST /api/demo/login` | 200 带 token / 401 错误密码 / 参数校验 |
| 商品列表 | `GET /api/demo/products` | 分页字段、库存含 0、价格边界 |
| 下单 | `POST /api/demo/orders` | 需要 token（401 分支）、库存不足 409 |
| 订单详情 | `GET /api/demo/orders/{id}` | 404 分支 |
| 演示页面 | `/demo/shop` | 登录 → 商品 → 加购 → 下单全链路 |

账号：`demo/demo123`、`tester/test123`。

### 外部靶场：企业版商城（推荐用来演示"真实项目"）

`enterprise-shop`（独立 git 仓库）：FastAPI + SQLAlchemy 2.0 + Pydantic v2 + SQLite + PyJWT，分层目录、25 个接口、8 条业务规则、统一信封 `{code,message,data,trace_id}`，自带 pytest(28)/selftest(59)/Docker/接口文档。

- 启动：双击 `启动星辰商城-企业版.bat`，监听 `http://127.0.0.1:8700`
- 账号：`demo/demo123`（有默认地址）、`tester/test123`（无地址）
- 投喂材料：`docs/真实项目投喂材料包-商城.md` A 部分；体验动线：`docs/一条龙体验手册.md`

---

## 3. 五种用法

1. **接口用例**：接口测试页贴 URL/cURL/OpenAPI/文字描述 → 生成 → 勾选 → 执行 → 报告。
2. **界面用例**：界面测试页填页面地址 → 扫描元素 → 生成步骤 → Playwright 真跑（每步截图，失败自愈一次）。
3. **浏览器代理**：一句话目标（或切「录制」手操）→ 实时时间线 → 导出脚本 / 抓数据 / 复跑。
4. **流量固化**：DevTools → Network → 右键 Save all as HAR → 上传 → 直接得到带 L1-L5 断言的用例。
5. **回归**：`python scripts/run_all.py`，历史页会显示「上次回归」卡片。

---

## 4. 自检与回归

```powershell
python scripts/run_all.py --base http://127.0.0.1:8600   # 六项：设计三件套/接口冒烟/界面冒烟/安全/流量分层/面板驱动
python scripts/check_design.py                            # token + emoji + css 三件套，exit 0 才算过
python tests/eval/run_eval.py --baseline                  # 金标 20 题，写 baseline.json
python tests/eval/run_eval.py --limit 5                   # 抽样跑，省额度
```

- 「不回退」的判定口径：**≥ `tests/eval/baseline.json` 的实测值**，不引用历史文档里的旧数字。
- 定时回归：`.github/workflows/regression.yml`（每周一 03:00 + 手动触发），产物是 `runs/last_regression.json` 与截图。

---

## 5. 安全边界（写死在代码里，不靠配置放宽）

| 边界 | 行为 |
|---|---|
| 协议 | 只允许 http/https；`file://`、`javascript:`、`data:`、盘符路径一律 403 |
| 域名 | 默认只放 `127.0.0.1/localhost`；外站要显式勾选并二次确认，且强制只读 |
| 只读模式 | 禁止 click/fill/press/select/hover/scroll |
| 验证码 | 页面出现验证码/风控关键词 → 立即停，状态 `blocked` |
| 预算 | 步数 / 时长 / token 三限，任一触顶即停并说明停在哪 |
| 急停 | `/api/agent/stop` 立刻置停止位，面板可暂停/继续 |

---

## 6. 目录

```
app/            引擎与路由（main/llm/generator/api_runner/ui_runner/browser_agent/traffic/safety/vision/reports/store/errors）
static/         index.html + tokens.css + app.css + icons.js（无构建、无依赖）
tests/          api_smoke / ui_smoke / test_safety / test_traffic / drive_agent / eval/*
scripts/        run_all.py（回归）/ check_design.py（三件套）/ migrate_v1_history.py
docs/           DESIGN.md（设计规范）/ 视觉样张库.html / 改造计划-完全体.md / 验收记录.md / 诊断与重构方案.md
                能力边界.md（能测什么）/ 新手体验指南.md（10 分钟上手）/ 交接-给下游Agent.md / 测试报告-QA轮.md / 复检轮-总结.md
legacy/v1/      改造前的 v1 快照（仅留档，不参与运行）
```

---

## 7. 和 v1 的差别（保留这份对照，因为它就是转型理由）

| 维度 | v1 | 现在 |
|---|---|---|
| 用例模型 | 人读与机读混在一个自然语言 `steps` 字符串里，执行靠正则抠 URL | 人读与机读同源生成、字段级对应 |
| 请求能力 | 只发 JSON body，**不发 headers**，鉴权接口一条都测不了 | headers/query/form/body 四路 + `{{var}}` + `extract` 链式传递 |
| 断言 | 3 种，单条用例只能 1 个 | 8 种 + L1-L5 分层，单条 1-6 个 |
| 执行 | 串行 | 无依赖并发，有依赖自动串行 |
| 界面测试 | 无 | Playwright + 语义定位 + 自愈 + 每步截图 |
| 浏览器代理 | 无 | 会话式 goal/record，预算三限，导出即可跑 |
| 失败处理 | 只有 passed=false | 三分类归因 + 置信度 |
| 报告 | 页面里的 div，刷新即丢 | 单文件 HTML + 落库 + 趋势 + 上次回归 |
| 自检 | 100-25n 的伪覆盖率 | 确定性校验 + 六项回归 + 金标基线 |

---

## 8. 能力边界（诚实版，完整版见 `docs/能力边界.md`）

**能测什么**：HTTP/HTTPS 接口全能（**不管前端是 App、小程序还是网页，后端是 HTTP 就能测**）；Web 网页的界面测试与浏览器代理全能。**测不了**：App 原生界面（要接 Appium/Airtest）、原生桌面控件、小程序原生容器。工业协议（Modbus）挂账中。

**跟 AI agent 测试的区别**：别人是「让 AI 替你点」，这里是「让 AI 替你想，脚本替你跑，金标替你把关」——AI 只管设计（生成用例+写思路），执行是确定性脚本（回归可重复），生成质量由金标 20 题评测把关，产物是可复用的测试资产（用例库/脚本/报告）而不是一次性探索记录。

**跟真人/抓包的关系**：代替「把想到的写下来」的机械劳动（套路用例初稿、用例文档、抓包 HAR→带断言回归用例、录制→脚本、回归执行报告）；代替不了判断（测试策略、业务潜规则、体验、缺陷定级、上线决策）。抓包是观察流量，流量固化是抓包的下一站——问题变成资产。

**其他已知边界**：canvas 与纯视觉回归未做（视觉 key 用户拍板「以后补」，当前 DOM 降级）；代理比编译式执行贵且慢，定位是「没用例时先摸一遍」；本地单机工具，无多用户/云端，代理会话重启即失效；金标全量 30-60 分钟（受上游模型延迟影响）。

---

## 9. 文档索引

| 文档 | 用途 |
|---|---|
| `docs/能力边界.md` | 能测什么（网页/App/接口矩阵）、跟 agent 测试/真人/抓包的区别、能代替什么不能代替什么 |
| `docs/新手体验指南.md` | 零基础 10 分钟上手（启动 → 生成 → 执行 → 报告 → 代理 → 历史），含两轮盲测记录 |
| `docs/交接-给下游Agent.md` | 整仓交接说明书：文件地图、33 条 API、错误码、坑清单、验收口径、下一步方向 |
| `docs/测试报告-QA轮.md` | QA 轮：验收结论 + 全量测试 + 代码 review 两遍 + 新手文档 |
| `docs/复检轮-总结.md` | 复检轮总结：一页结论 + 复跑/反向审/文档对账全部证据 + 改动清单 |
| `docs/DESIGN.md` | 设计规范：变量、签名件参数、特效预算、Don'ts、偏差留痕 |
| `docs/视觉样张库.html` | 15 张样张，可勾选导出回执 |
| `docs/改造计划-完全体.md` | 这次改造的施工计划（含验收口径与红线） |
| `docs/验收记录.md` | 逐项验收结果与证据 |
| `docs/诊断与重构方案.md` | 起点诊断（25 条缺陷）与四条技术路线对比 |


