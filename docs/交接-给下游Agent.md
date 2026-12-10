# CasePilot 交接说明书（给下游指挥 Agent）

> **这份文档是什么**：CasePilot 从「简历上很垃圾的第二个项目」改造到「产品级完全体」的全过程记录 + 现状说明书。写给**下一个指挥 Agent**，让你在不看聊天记录、不读代码的情况下，能准确判断现状、下达不返工的指令、验收执行结果。
>
> **文档口径**：只写发生过的事实。每个结论后面都有「怎么验的」。没有做的、做不了的、挂账的，全部单列（第 12 节），不美化。
>
> **生成时间**：2026-12-10 06:10（本地 Windows，UTC+8）
> **对应代码状态**：`4eacf80`（复检轮），分支 `feat/product-complete`，tag `pre-product-complete`

---

## 1. 一页纸速览

| 项 | 值 |
|---|---|
| 仓库 | `D:\code work\gitcode\casepilot` |
| 分支 / 关键提交 | `feat/product-complete`；`f0ab887`（冻结改造前）→ `62f789a`（收编 v2 为根）→ `c5674d1`（完全体收口）→ `6e748be`（QA 轮）→ `4eacf80`（复检轮） |
| 项目是什么 | AI 测试用例平台：接口 + 界面双引擎、浏览器代理、分层断言、流量固化、单文件报告、回归流水线 |
| 后端 | Python 3.12.10（`D:/code work/python/venv/Scripts/python.exe`）+ FastAPI + uvicorn + httpx + Playwright 1.45.1 + openpyxl + SQLite |
| 前端 | 原生单页（零构建、零依赖）：`static/index.html`（1017 行）+ `tokens.css` + `app.css` + `icons.js` |
| 启动 | `cd "D:\code work\gitcode\casepilot"` 然后 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8600`（**无 --reload**） |
| 当前跑着的实例 | 8600（2026-12-10 08:04 重启，代码为 `4eacf80`） |
| 模型 | MiMo `mimo-v2.6-flash`（openai 兼容），密钥只在 `.env.local` |
| 金标基线（锁定） | 生成 **20/20（100%）**、结构满分题 **18/20（90%）**、结构分合计 **78/80（97.5%）**、judge 解析 100%、要点命中 **93.8%**、单题均 111s、总墙钟 39 分钟 → `tests/eval/baseline.json` |
| 回归 | `python scripts/run_all.py --base http://127.0.0.1:8600` 六项，20 秒内，当前 **6/6 全绿** |
| 设计门禁 | `python scripts/check_design.py`（token/emoji/css 三件套）三项 exit 0 |
| 未做（挂账） | 视觉模型接入、canvas 视觉回归、Modbus、样张库 30 张、录屏重录、推 GitHub（推前必须问用户） |

**一句话给指挥 Agent**：这个项目现在能跑、能自证、能复跑；你要做的是在「不破坏现有六项全绿 + 金标 ≥ baseline」的前提下，挑第 14 节里的方向继续推，并按第 15 节的格式给执行方下指令。

**使用场景（决定优先级）**：这是求职作品集项目，用户 2026-12-12/13 有招聘会、主投深圳 AI 测试/应用开发岗。所以「能当面演示、能讲清怎么做的、能在 30 秒内自证」优先于「功能数量」；任何会引入不稳定因素（演示现场翻车）的改动都要排到招聘会之后。

---

## 2. 环境与前置

### 2.1 机器与依赖

| 依赖 | 版本/位置 | 备注 |
|---|---|---|
| OS | Windows（本机），Shell 是 PowerShell 7.6.4 | Bash 不可用，别下 bash 指令 |
| Python | `D:/code work/python/venv/Scripts/python.exe`（3.12.10） | 装好的包：fastapi、uvicorn、httpx、playwright 1.45.1、openpyxl、pytest、esprima（本轮为查语法临时装） |
| 浏览器 | 本机 Edge / Chrome，`CP_BROWSER_CHANNEL=msedge,chrome,` | Playwright 自带 chromium **没装**（`D:\code work\caches\playwright` 下没有内核），所以代码与导出脚本都走 channel 兜底 |
| Chromium 缓存路径 | 环境变量 `PLAYWRIGHT_BROWSERS_PATH`（机器上已有指向 D 盘） | 代码只读环境变量，**产品源码零本机绝对路径** |
| 前端 | 无 node、无构建 | 改完 `.css/.js/.html` 直接刷新浏览器，不用重启后端 |

### 2.2 环境变量（全部从 `.env.local` 或系统环境读，代码里无默认密钥）

| 变量 | 默认 | 用途 | 能否进 git |
|---|---|---|---|
| `OPENAI_COMPATIBLE_API_KEY` 或 `MIMO_API_KEY` | 空 | 模型密钥 | **绝对不行** |
| `MIMO_BASE_URL` | `https://api.xiaomimimo.com/v1` | 模型网关 | 可以（不含密钥） |
| `MIMO_MODEL` | `mimo-v2.6-flash` | 模型名 | 可以 |
| `MIMO_TEMPERATURE` | `0.2` | 生成温度 | 可以 |
| `MIMO_TIMEOUT` | `120` | 单次调用超时（秒） | 可以 |
| `MIMO_RETRIES` | `2` | 失败重试次数 | 可以 |
| `CP_BROWSER_CHANNEL` | `msedge,chrome,` | 浏览器通道优先级（末尾空值=Playwright 自带内核） | 可以 |
| `CP_HEADLESS` | `1` | `0` 则有头运行 | 可以 |
| `PLAYWRIGHT_BROWSERS_PATH` | 空 | 内核缓存目录 | 可以 |
| `CP_DEBUG_PORT` | 空 | **只在测试录制模式时设**（9333），给 CDP 连进去点按钮用 | 可以 |

### 2.3 起停服务（这部分踩过坑，照抄）

```powershell
# 起（后台，日志落文件；Start-Process 会吞 stdout，所以必须看文件）
cd "D:\code work\gitcode\casepilot"
Start-Process -FilePath "D:/code work/python/venv/Scripts/python.exe" `
  -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8600" `
  -RedirectStandardOutput "server.out.log" -RedirectStandardError "server.err.log" -WindowStyle Hidden
Start-Sleep 6; (Invoke-WebRequest http://127.0.0.1:8600/api/health -TimeoutSec 8).Content

# 停（按端口找 PID，CommandLine 查不到，别浪费时间）
$p=(Get-NetTCPConnection -LocalPort 8600 -State Listen).OwningProcess; Stop-Process -Id $p -Force
```

- **改后端必须重启**（没开 `--reload`）；改前端不用。
- 前端静态文件由 `StaticFiles` 挂在 `/static`，新增静态文件不用重启，但**删/改名**要重启。

> ⚠️ **Git Bash 坑（实测踩过）**：在 Git Bash 里用 `powershell -Command "Start-Process ..."` 起服务，会报「已添加项 NO_PROXY」/ 字典冲突。原因是 Git Bash 同时导出 `NO_PROXY` 与 `no_proxy`，而 PowerShell 的 `$env:` 字典大小写不敏感，两者撞键。
> 解法：① 直接在 PowerShell 原生窗口执行上面两条命令（最稳）；② 或在 Git Bash 里先 `unset NO_PROXY no_proxy` 再调用；③ 或改用 `python -m uvicorn ... > server.out.log 2> server.err.log &`（前台重定向，不起 PowerShell 子进程）。

### 2.4 密钥纪律（红线，执行方必须遵守）

1. 密钥只存在 `.env.local`（已在 `.gitignore`），**不进 git、不进聊天记录、不写进文档、不打进日志**。
2. 提交前跑一次扫描：`git diff --cached | Select-String -Pattern 'sk-[A-Za-z0-9]{12,}|API_KEY=\S{12,}|Bearer [A-Za-z0-9]{20,}'`，必须无命中。
3. 流量导入会把 `Authorization/Cookie/token/apikey` 类请求头值统一替换成 `{{auth}}`，别改成保留原值。

---

## 3. 产品现状：用户视角能做什么

四个视图（左侧栏）：**接口测试 / 界面测试 / 浏览器代理 / 执行历史**。首屏直接是工作台，不做叙事落地页（用户明确否掉）。

1. **接口用例**：贴 URL / cURL / OpenAPI 片段 / 纯文字 → 生成用例（带设计思路 rationale）→ 勾选 → 批量真跑 → 单文件 HTML 报告。
2. **界面用例**：填页面地址 → 扫描可交互元素 → 生成 `ui_steps` → Playwright 真跑（语义定位，失败自愈一次，每步截图）。
3. **浏览器代理**：
   - 目标驱动：一句话目标 → 每步「元素快照(+视觉描述)」→ 模型决定动作 → 执行 → 截图 + 理由，全过程 SSE 直播；
   - 录制模式：弹真窗口让你手操，页面内注入监听器把 click/fill 记下来，结束后导出可独立运行的 Playwright 脚本；
   - 会话产物：抓数据出表格/xlsx、导出 `.py`、把会话步骤当用例复跑出报告。
4. **流量固化**：DevTools → Network → Save all as HAR → 上传 → 得到带 L1-L3（数值字段自动加 L4、总数一致加 L5）断言的用例。
5. **执行历史**：通过率趋势条、「上次回归」卡片（读 `runs/last_regression.json`）、历次报告入口。

---

## 4. 代码地图（文件 → 行数 → 职责 → 关键点）

### 4.1 后端 `app/`（共 19 个模块，约 2900 行）

> 行数按**非空行**统计（`Get-Content xxx | Measure-Object -Line`）；改代码后 ±10 行属正常浮动，别当口径差异。

| 文件 | 行数 | 职责 | 关键点 |
|---|---|---|---|
| `main.py` | 427 | FastAPI 入口，33 个路由，demo 被测对象，并发闸门 `_RUN_SLOTS=BoundedSemaphore(2)` | 入参校验、`_SAFE_SEG` 防穿越、`StaticFiles(/static)`、`errors.install(app)` |
| `browser_agent.py` | 571 | 浏览器代理：会话状态机、goal/record 双模式、SSE、导出、抓取、复跑 | 每会话一个 worker 线程（Playwright 同步 API 只能在本线程用）；预算三限；`HELPER` 是导出脚本模板 |
| `api_runner.py` | 320 | 接口执行引擎：8 类断言、L1-L5 推断、`{{var}}`/`extract`、无依赖并发 4、有依赖串行 | `infer_level()` 决定断言层级；`run_suite()` 输出 `levels` 直方图与 `deep_cases` |
| `llm.py` | 254 | 模型调用：分片并发、6 层 JSON 修复、退避重试 `min(2**(n+1),8)`、失败样本落盘 | 全部失败抛 `LLMError(kind="batch_failed")` |
| `generator.py` | 152 | 用例生成编排：接口/界面两套 prompt 组装、风格注入、自检调用 | 注入 `meta.style_mix`，legacy 样本只做风格、不做可执行参考 |
| `ui_runner.py` | 169 | 界面执行：`launch/_shot/_abs/_norm_text/run_case/run_suite`，一步失败尝试自愈 | 截图落 `data/shots/<run_id>/` |
| `ui_resolver.py` | 120 | 元素定位三档：选择器 → 本地语义打分（label/placeholder/text）→ 模型裁决 | `snapshot()` 给每个元素打 `data-cp-id` |
| `ui_agent.py` | 103 | 老的探索式 Agent（`/api/ui/agent` 还在，作为轻量入口保留） | 新功能请走 `browser_agent` |
| `reports.py` | 185 | 单文件 HTML 报告（CSS 内联、截图 base64 内嵌、归因图例） | 文件名 `report-<时间戳>-<4位>.html` |
| `store.py` | 152 | SQLite 三表：`runs` / `feedback` / `cases`；风格画像、续写上下文 | `upsert_legacy_case` 幂等（先查再 upsert） |
| `traffic.py` | 155 | HAR / 请求列表 → 用例；脱敏；L2/L3/L4/L5 断言生成 | 静态资源正则跳过；重复请求去重 |
| `errors.py` | 88 | 统一错误信封 + 5 个 handler + `trace_id` | `_LLM_MAP` 把 `LLMError.kind` 映射成 code/status/人话/建议 |
| `safety.py` | 57 | 代理安全边界纯函数：协议、域名、只读、验证码、路径 | 无副作用，方便单测 |
| `vision.py` | 82 | 视觉能力探针 + 描述 + 给代理的上下文；无 key 时返回 DOM 降级 | `probe()` 用 1x1 PNG 试模型是否真能看图 |
| `codegen.py` | 160 | 用例 → pytest / Playwright 脚本文本 | 导出用 |
| `exporter.py` | 113 | 用例 → xlsx（9 列，含设计思路） | openpyxl |
| `checker.py` | 69 | 确定性自检：缺断言/变量没传断言/断言文案是否页面真有 | 已废弃 v1 的 100-25n 打分 |
| `attribution.py` | 64 | 失败归因：环境 / 用例 / 疑似缺陷 + 置信度 | 规则表，非模型 |
| `models.py` / `data_bind.py` / `setup.py` | 164/76/52 | 数据模型、测试数据绑定、初始化 | 改动少，别乱动 |
| `config.py` | 44 | 路径、env 加载、模型参数、浏览器通道、`browser_env()` | 产品源码零绝对路径 |

### 4.2 前端 `static/`

| 文件 | 行数 | 说明 |
|---|---|---|
| `index.html` | 1017 | 四视图 + 教学条 + 抽屉 + 全部内联 JS（无框架、无构建） |
| `app.css` | 346 | 全部用 `var(--*)`，零 hex；含四态、表格、时间线、预算条、focus-visible |
| `tokens.css` | 102 | 73 个变量：浅色主题 + `data-theme="dark"` 钩子 + 归因色 + 字号 11-40 + 阴影 3 级 + z-index 7 层 + 尺寸（rail 208/topbar 56/row 44） |
| `icons.js` | 31 | 18 个线性图标（路径数据），`icon(name,size)`，尺寸只允许 16/20/24，stroke 1.75 |
| `demo/shop.html` | 147 | 自带演示页面（登录 → 商品 → 加购 → 下单） |

### 4.3 测试与脚本

| 文件 | 行数 | 干什么 | 怎么跑 |
|---|---|---|---|
| `tests/api_smoke.py` | 75 | 接口引擎冒烟（鉴权/变量传递/边界） | `python tests/api_smoke.py [base]` |
| `tests/ui_smoke.py` | 51 | 界面引擎冒烟（手写用例，不过模型） | `python tests/ui_smoke.py [base]` |
| `tests/test_safety.py` | 66 | 安全五条（协议/外域/只读/验证码/白名单） | `python tests/test_safety.py` |
| `tests/test_traffic.py` | 47 | 流量导入 + L1-L5 分层 + 脱敏 + 真跑 | `python tests/test_traffic.py [base]` |
| `tests/drive_agent.py` | 63 | 真实浏览器驱动代理面板（起会话→出帧→停止→截图） | `python tests/drive_agent.py [base]` |
| `tests/test_record.py` | 56 | 录制模式端到端（CDP 连进去点 3 下 → 检查录到动作 → 导出含 fill/click） | 需 `CP_DEBUG_PORT=9333` 起服务 |
| `tests/eval/{dataset,solver,scorer,run_eval}.py` | 60/23/56/91 | 金标三层：20 题 5 类 × 4 题；solver 打 `/api/generate`；scorer 结构 4 项 + judge 4 要点 | `python tests/eval/run_eval.py --limit 5` |
| `tests/ui_drive.py` / `tests/e2e_generate.py` | 52/81 | 老的前端驱动 / 端到端生成 | 保留，回归没跑 |
| `scripts/run_all.py` | 78 | 六项回归总调度，写 `runs/last_regression.json` | `python scripts/run_all.py --base ... [--skip-ui] [--with-eval N]` |
| `scripts/check_design.py` + 3 个 check_* | 23+44+33+43 | 设计三件套门禁 | `python scripts/check_design.py` |
| `scripts/migrate_v1_history.py` | 59 | v1 历史用例迁移（只读源库、幂等） | `python scripts/migrate_v1_history.py --dry` 先看 |
| `scripts/make_screenshots.py` | 97 | 抓真实响应造 HAR → 上传 → 执行 → 截六张交付图 | `python scripts/make_screenshots.py [base]` |

### 4.4 文档 `docs/` 与根目录

| 文件 | 行数 | 说明 |
|---|---|---|
| `README.md` | 104 | 能力表、五种用法、自检命令、安全边界、目录、已知边界 |
| `PRD.md` | 147 | 原始 PRD（改造前口径），**§7 是现状对齐表** |
| `改进计划.md` | 222 | 用户给的工程书 + **§7 收尾记录（已做/挂账/口径变更）** |
| `docs/改造计划-完全体.md` | 289 | 本次施工计划 v3（A-G 阶段、§4 验收、§5 红线） |
| `docs/DESIGN.md` | 143 | 13 节设计规范（变量、签名件参数、6 个特效预算、Don'ts、偏差留痕、§11 视觉决策回执） |
| `docs/视觉样张库.html` | 332 | 4 章 15 张样张，A/B 变体，可勾选导出回执（**回执未实际导出**） |
| `docs/验收记录.md` | 77 | 34 项验收逐项 + 证据 + 复跑命令 + 遗留风险 |
| `docs/诊断与重构方案.md` | 297 | 起点诊断（v1 的 25 条硬伤）+ 四条浏览器路线对比 |
| `legacy/v1/` | — | 改造前 v1 全量快照（含旧 `casepilot.db`），只留档不参与运行 |

---

## 5. 关键实现细节（改代码前必须知道）

### 5.1 用例模型：一份用例两个读者

```jsonc
{
  "id": "TR-01", "title": "POST /api/demo/login → 200", "priority": "P1",
  "design_method": "流量录制", "preconditions": "…", "manual_steps": ["…"], "expected_text": "…",  // 给人看
  "request": {"method": "POST", "path": "/api/demo/login", "headers": {"Authorization": "{{auth}}"},
              "query": {}, "body": {"username": "demo", "password": "demo123"}},                  // 给机器跑
  "assertions": [{"type": "status", "op": "eq", "value": 200, "level": 1},
                 {"type": "types", "fields": {"$.code": "number"}, "level": 3}],
  "extract": {"token": "$.data.token"},                                                        // 变量传递
  "ui_steps": [{"action": "fill", "target": "用户名", "value": "demo", "level": 3}]              // 界面用
}
```

- 后端**不猜**：`request`/`assertions` 直接执行；缺字段的用例会被 `checker.py` 标红（缺断言、断言文案页面没有）。
- 生成侧强制模型输出结构化 JSON，`llm.py` 有 6 层修复（剥 ```json、截断补全、宽松解析、单条重试、分片重试、最后抛 `batch_failed`）。

### 5.2 断言体系：8 种类型 × 5 个层级

类型（`api_runner.eval_assertion`）：`status` / `latency` / `jsonpath` / `header` / `body_contains` / `body_regex` / `schema`（必需字段齐全）/ `types`（逐字段类型）/ `json_equals`。

层级推断规则（`infer_level`，用例显式写 `level` 优先）：

| 判定 | 层级 |
|---|---|
| `type=status` | **L1** 状态码 |
| `op=exists / not_exists` | **L2** 字段存在 |
| `type=types` 或 `schema` | **L3** 类型 |
| `type=latency`、`op ∈ {gt,lt,gte,lte,len_*,regex,range}` | **L4** 取值约束 |
| `type=json_equals` 或显式 `level=5` | **L5** 业务语义 |

`run_suite` 输出：`levels: {L1: n, …}` + `deep_cases`（最深 ≥L4 的用例数）。界面显示「断言分层 L1×2 · L2×7 · L3×2 · L4×3 · L5×1，验到 L4+ 的用例 2/2」。

**当前缺口（诚实）**：生成侧 prompt 还没强制模型写 `level`，所以自然生成的用例层级靠推断（多数落在 L3-L4）；流量固化的用例层级是确定的。想提高 L5 占比，改 `prompts.py`（第 14 节方向 A 的附带项）。

### 5.3 接口执行引擎

- **并发判定**：任意用例带 `extract` 或 request 里含 `{{…}}` → 整批串行（形成链路）；否则 `ThreadPoolExecutor(4)`。
- **变量**：`{{name}}` 从 `env` + 前序 `extract` 取值；整串匹配时保留原始类型，不做字符串化。
- **归因**（`attribution.classify_failure`）：连接失败/超时 → 环境；断言写错/定位失败 → 用例；5xx/契约字段缺失 → 疑似缺陷；置信度 0.6-0.95。
- **超时**：用例级 `timeout` 覆盖 env 级，默认 15s。

### 5.4 界面执行引擎

三档定位（`ui_resolver.resolve`）：
1. 用例自带 `selector` → 直接用；
2. 本地语义打分：把「用户名输入框」规整化后与 label/placeholder/text/type 比对，≥0.98 或（≥0.9 且领先第二名 0.08）直接命中，毫秒级；
3. 本地不确定 → 把带 `data-cp-id` 的元素快照交给模型选 id（不生成选择器，避免瞎编）。

失败自愈：一步失败后重扫快照再试一次，报告里记 `heals` 次数。每步截图落 `data/shots/<run_id>/<n>.png`，报告内嵌 base64。

### 5.5 浏览器代理（本轮最大新增）

**架构**：`Session` 对象（内存字典 `SESSIONS`）+ 每个会话一个 daemon 线程跑 Playwright 同步 API + SSE 只读事件缓冲（路由线程不碰 Playwright 对象）。

**状态机**：`idle → running → (paused ⇄ running) → done | stopped | blocked | budget_exceeded | error`。

**动作集**：`goto / click / fill / press / select / hover / scroll / wait / expect_text / done`。模型每步只能从快照里挑 `target_id`，或给 `done` + `passed` + `summary`。

**预算三限**（`over_budget()`）：`max_steps`（默认 12，上限 40）、`max_seconds`（默认 180，上限 900）、`max_tokens`（默认 60k，按 prompt+completion 累加）。任一触顶 → 状态 `budget_exceeded` 并写明停在哪一条。

**录制模式**：`add_init_script(RECORDER_JS)` 注入监听器（click/change），1.2s 轮询 `window.__cpActs` 增量写进 trace；停止后 `export_script` 输出带语义 helper 的独立脚本。

**导出脚本的鲁棒性**（这块返工过两次）：
- 不用「元素名字」硬当选择器，而是 `_raw()`（CSS）→ `get_by_label` → `get_by_placeholder` → `[name=…]` → `get_by_role("textbox")` 逐级兜底；
- `launch()` 先试 `msedge` → `chrome` → 自带内核，避免目标机器没装 chromium；
- 实测：goal 导出的 `data/agent-full.py`、录制导出的 `data/record-full.py` 都能独立 `python` 运行、退出码 0。

**抓数据**（`scrape`）：新开无头浏览器 → **重放会话里成功的 fill/click**（`_replay` 用同一套语义定位）→ 取 body 文本 → 一次模型调用抽成 `{columns, rows}` → 可选写 xlsx。实测登录后抽到 3 行商品（含 stock=0 的）。

**复跑出报告**（`/api/agent/run_test`）：把前端会话步骤转成 `ui_steps` 用例，交给 `ui_runner.run_suite`，走正常报告链路。

### 5.6 安全边界（红线的代码落点）

| 边界 | 代码 | 行为 |
|---|---|---|
| 协议白名单 | `safety.check_scheme` | 只允许 http/https；`file:/javascript:/data:/ftp:/盘符` 一律 `SAFETY_SCHEME` 403 |
| 原始地址先判 | `browser_agent.start` + `main.api_agent_start` | **带协议或盘符的原始串先校验**，绝不拼接 base_url 绕过（这是修过的一个真漏洞） |
| 域名白名单 | `safety.check_target` | 默认只放 `127.0.0.1/localhost/::1/0.0.0.0`；外站要 `allow_external=true` 且前端二次确认，且强制 `readonly` |
| 只读模式 | `safety.check_action` | 禁 `click/fill/press/select/hover/scroll` |
| 验证码即停 | `safety.detect_captcha` | 页面文本命中「验证码/captcha/滑块/安全验证/请完成验证/人机验证/滑动验证」→ `blocked` |
| 预算/急停 | `Session.over_budget`、`stop(force=1)` | 触顶即停；急停置停止位并唤醒暂停 |

测试：`tests/test_safety.py` 5/5；API 层实测 `file:///C:/Windows/win.ini`→403、盘符路径→403、`https://example.com`→403 `SAFETY_HOST`。

### 5.7 流量固化规则（`traffic.py`）

- 输入：HAR（`{log:{entries:[…]}}`）或 `[{method,url,status,headers,body,request_body}]`；路由按 `content-type` 判 multipart 还是 JSON（**不能同时声明 `UploadFile` 又读 `body()`**，会把 body 吃掉）。
- 跳过：非 http 方法、静态资源后缀（js/css/png/jpg/gif/svg/ico/woff/ttf/map）、同 method+url 重复。
- 断言生成：`status`=L1；响应 dict 的每个键 `exists`=L2；`types`=L3；数值字段自动加 `gte 0`=L4；若某列表字段长度等于某个整数字段（如 `total`）→ 自动加 `len_eq`=L5。
- 脱敏：`Authorization/Cookie/token/apikey/secret` 类头值 → `{{auth}}`，并在用例 `variables` 里登记。

### 5.8 金标评测三层

- `dataset.py`：20 题，5 类（CRUD/边界/流程/安全/契约）各 4 题。每题含接口描述、期望覆盖要点。
- `solver.py`：POST `/api/generate`，记录耗时、用例数、是否 500。
- `scorer.py`：**结构 4 项**（有设计思路 / 用例数≥5 / 断言具体 / rationale 完整）+ **judge 4 要点**（简答式 prompt，容忍「得分：3」、中文数字、失败重试一次）。
- `run_eval.py`：`--limit N`、`--baseline`（写 `baseline.json`）、`--no-judge`；输出生成率、结构满分、judge 解析率、要点命中、分类小计、单题均耗时、总墙钟。

### 5.9 报告与资产库

- 报告是**单文件 HTML**：CSS 内联、截图 base64 内嵌、归因图例、通过率环、失败用例默认展开，可离线发给别人。
- `store.py` 三表：

| 表 | 字段 | 用途 |
|---|---|---|
| `runs` | id, run_id, kind, target, total, passed, pass_rate, duration_ms, report, meta, created_at | 趋势与历史 |
| `cases` | id, legacy_id(唯一), kind, api_info, title, category, priority, steps, expected, assertion, rationale, legacy, created_at | v1 迁移落点 + 续写/风格 |
| `feedback` | id, kind, content, created_at | 人工反馈回流（生成约束沉淀） |

- 风格画像按类型聚合统计（`style_hint(normal_n=8)`：normal 优先、不足用 legacy 补并标 `[legacy]`），**不再把原始用例喂回模型**（v1 的跨接口污染就是这么来的）。

### 5.10 设计系统与门禁

- 唯一颜色来源 `static/tokens.css`（73 个变量）；其余文件出现 hex/rgb/hsl 就红。
- 两个签名件：**环形描边进度**（800ms）+ **归因色带**（环境/用例/缺陷/待确认四纹理）。
- 6 个特效预算：环 800 / 数字滚动 600 / KPI stagger 60 / 行 hover 120 / 面板 180 / 色带 hover 160（ms）。
- Don'ts：禁紫渐变、禁按钮光效（text-shadow）、禁 emoji 图标、禁超两级阴影。
- 门禁 `check_design.py`：① 颜色必须走变量 + 变量必须已定义 + `!important` 只允许出现在 `prefers-reduced-motion`；② 真 emoji（U+1F000-1FAFF 等）零容忍，箭头/勾叉属排版符号放行；③ css 单文件 ≤600 行、无 `text-shadow`/`purple`/`filter: blur`、必须有 `:focus-visible`、html 必须有 `lang` 与 aria。

### 5.11 回归调度

- `scripts/run_all.py` 六步（全部串行，2026-12-10 实测总 20 秒）：设计三件套 127ms / 接口冒烟 1757ms / 界面冒烟 7157ms / 安全边界 119ms / 流量分层 1180ms / 代理面板驱动 10877ms。
- 每步失败会把最后 6 行输出打进记录；结果写 `runs/regression-<ts>.json` 与 `runs/last_regression.json`（历史页读它）。
- `.github/workflows/regression.yml`：`schedule: 0 19 * * 0`（= 北京时间周一 03:00）+ `workflow_dispatch`，`runs-on: self-hosted`（因为要真浏览器），密钥走 GitHub Secrets。

---

## 6. API 全清单（33 条，`app/main.py`）

### 6.1 页面与健康

| 方法 | 路径 | 入参 | 说明 |
|---|---|---|---|
| GET | `/` | — | 主工作台（`static/index.html`） |
| GET | `/demo/shop` | — | 自带被测页面（登录 → 商品 → 加购 → 下单） |
| GET | `/api/health` | — | `{ok, model:{model,base_url,key,temperature}, browser_channels, time}`（实测返回原样），**演示前第一件事就是打它** |
| GET | `/api/ping` | `msg` | 回声，用于确认"是不是这个实例在响应" |

### 6.2 演示被测接口（CasePilot 拿它们当靶子）

| 方法 | 路径 | 入参 | 关键行为 |
|---|---|---|---|
| POST | `/api/demo/login` | `{username,password}` | 空值 400；错误 401；成功 `{"code":0,"data":{"token":"<32hex>","username":…}}` |
| GET | `/api/demo/products` | `q,page,size` | `size` 越界 400；返回 `{total,page,items:[{id,name,price,stock}]}` |
| POST | `/api/demo/orders` | `{product_id,qty}` + `Authorization: Bearer <token>` | 无 token 401；非整数 400；qty 越界 400；无商品 404；库存不足 409 |
| GET | `/api/demo/orders/{oid}` | 路径 | 不存在 404 |

演示数据：用户 `demo/demo123`、`tester/test123`；商品 1「机械键盘 K87」¥399 stock 100、2「人体工学椅」¥1299 stock 3、3「4K 显示器」¥1899 **stock 0**（专供"库存不足"用例）。

### 6.3 生成与执行

| 方法 | 路径 | 入参 | 返回/备注 |
|---|---|---|---|
| POST | `/api/generate` | `kind(api/ui), target, intent, count(2-20), constraints, refs, extend_text, test_data, snapshot, page_text` | 用例数组 + `meta`；`kind=ui` 时会自动扫描页面 |
| POST | `/api/upload_refs` | multipart `file`（≤512KB） | `{filename,text(≤12000字),chars}` |
| POST | `/api/run` | `kind, cases[], env{}, base_url, title` | 跑完直接出报告：`{run, report, report_url}`；并发上限 2，超出 429 `RUN_BUSY`；用例上限 200 |
| GET | `/shots/{run_id}/{name}` | 路径 | 界面用例截图（防穿越校验） |
| GET | `/reports/{name}` | 路径 | 单文件 HTML 报告（防穿越校验） |

### 6.4 界面扫描与轻量 Agent

| 方法 | 路径 | 入参 | 说明 |
|---|---|---|---|
| POST | `/api/ui/scan` | `url`（相对路径自动补 8600） | 返回 `{elements[], count, page_text}`，每个元素带 `data-cp-id` |
| POST | `/api/ui/agent` | `url, goal, max_steps(3-12)` | 老的"探索+出报告"一体入口，保留 |

### 6.5 浏览器代理（会话式）

| 方法 | 路径 | 入参 | 说明 |
|---|---|---|---|
| POST | `/api/agent/start` | `url, mode(goal/record), goal, readonly, allow_external, max_steps, max_seconds, max_tokens` | 先校验协议再校验参数（顺序很重要）；返回 `{session_id,...}` |
| GET | `/api/agent/stream?session_id=&start=` | — | **SSE**，`text/event-stream`，每帧 `data: {json}\n\n`，8 秒 keep-alive 心跳 |
| GET | `/api/agent/session/{id}` | — | 快照（状态、步数、预算、trace） |
| GET | `/api/agent/sessions` | — | 会话列表 + `vision.status()` |
| POST | `/api/agent/pause` / `resume` / `stop` | `{session_id, force?}` | 暂停 / 继续 / 停止（`force=1` 急停） |
| POST | `/api/agent/export_script` | `{session_id}` | 返回 `text/x-python` 附件 `agent-<id>.py`，可脱离本服务独立跑 |
| POST | `/api/agent/scrape` | `{session_id, spec, limit, xlsx?}` | 重放登录动作后抓页面文本，模型抽成 `{columns,rows}`；`xlsx=1` 直接回表格文件 |
| POST | `/api/agent/run_test` | `{session_id, cases[], title}` | 把用例在你录过的那个页面上跑一遍并出报告 |

### 6.6 流量、导出、历史

| 方法 | 路径 | 入参 | 说明 |
|---|---|---|---|
| POST | `/api/import_traffic` | HAR 文件（multipart）或 JSON 列表（raw body） | 返回固化后的用例 + `skipped` 数；**返回里的 `levels` 只是占位值**（L1/L2/L3 都等于用例数），真实分层看执行结果 |
| POST | `/api/export` | `cases[], format(xlsx/md/pytest/playwright), title, base_url` | 四种导出 |
| GET | `/api/regression` | — | 读 `runs/last_regression.json`，没跑过返回 `record:null` + 提示 |
| GET | `/api/runs` | `kind,limit` | 执行历史 |
| GET | `/api/stats` | `kind` | 通过率趋势（历史页条形图） |
| POST | `/api/feedback` | `{kind,content}` | 人工反馈回流，返回当前风格画像 |
| GET | `/api/style` | `kind` | `{profile, sample_mix:{normal,legacy}}` |
| GET | `/api/history` | `limit,legacy(all/1/0)` | 用例资产列表 + 总数（当前 total=178，全部 legacy） |

---

## 7. 错误码表（统一信封）

所有业务错误返回：

```json
{"ok": false, "code": "LLM_REJECTED", "message": "模型服务拒绝了请求",
 "hint": "多半是密钥失效或额度用尽，检查密钥与余额",
 "trace_id": "045956-489175", "detail": "Invalid API Key"}
```

| code | HTTP | 触发条件 | 用户该做什么 |
|---|---|---|---|
| `BAD_PARAM` | 400 | 参数缺失/类型错/超限 | 按 `hint` 改入参 |
| `BAD_PATH` | 404 | 报告/截图路径含非法字符或越界 | 正常使用不会出现 |
| `NOT_FOUND` | 404 | 报告/截图/订单不存在 | — |
| `RUN_BUSY` | 429 | 已有 2 个执行在跑 | 等当前任务结束 |
| `SAFETY_SCHEME` | 403 | 非 http/https（`file:`、盘符、`javascript:`） | 换 http 地址 |
| `SAFETY_HOST` | 403 | 非本机域名且未开外站 | 勾"允许外站"或换本机地址 |
| `SAFETY_READONLY` | 403 | 只读模式下发写动作 | 关只读 |
| `SAFETY_CAPTCHA` | 403/blocked | 命中验证码文本 | 人工处理，代理不代过验证码 |
| `SESSION_NOT_FOUND` | 404 | 会话 id 失效 | 重新开会话 |
| `AGENT_START_FAILED` | 500 | 浏览器启动失败（内核/通道缺失） | 检查 `CP_BROWSER_CHANNEL` 与 Edge/Chrome 是否可用 |
| `SCRAPE_FAILED` | 502 | 抽取异常 | 重试或换更明确的 spec |
| `NO_CASES` | 400 | 流量里没有可用请求 | 换接口再抓（静态资源会被跳过） |
| `LLM_NO_KEY` | 503 | 没配密钥 | 填 `.env.local` 后重启 |
| `LLM_REJECTED` | 503 | 上游 4xx（密钥/额度） | 查密钥与余额 |
| `LLM_UNAVAILABLE` | 503 | 上游 5xx（已自动重试） | 稍后再试 |
| `LLM_TIMEOUT` | 504 | 调用超时（已重试） | 精简输入或稍后 |
| `LLM_NETWORK` | 503 | 连不上网关 | 查网络/代理 |
| `LLM_EMPTY` | 502 | 返回空 | 重试或换模型 |
| `LLM_BAD_OUTPUT` | 502 | JSON 修不回来 / 分片全失败 | 重试；失败样本在 `data/llm_failures/` |
| `INTERNAL` | 500 | 未捕获异常 | 把 `trace_id` 给维护者，查 `server.err.log` |
| `REGRESSION_BAD` | 500 | 回归记录文件损坏 | 重跑 `run_all.py` |

`trace_id` 格式 **`HHMMSS-6位随机`**（时分秒，如 `080006-fed116`；代码在 `errors.new_trace_id`，用 `time.strftime("%H%M%S")`），与日志一一对应：在 `server.err.log` 里搜这个串即可定位整条请求。

> 另注：demo 端点用的是 `HTTPException`，会被映射成 `HTTP_<状态码>`（如 `HTTP_400`），人话在 `message` 里、建议在 `hint` 里（`errors._HTTP_HINT` 已按 400/401/403/404/409/422/429 补齐）。

---

## 8. 数据与产物

| 目录/文件 | 内容 | 谁写 |
|---|---|---|
| `data/casepilot.db` | SQLite：`runs` / `cases` / `feedback` 三表 | `store.py` |
| `data/reports/report-<ts>-<4位>.html` | 单文件报告（CSS 内联、截图 base64） | `reports.py` |
| `data/shots/<run_id>/<n>.jpg` | 界面用例每步截图 | `ui_runner._shot` |
| `data/shots/<session_id>/` | 代理每步截图（`step_N.jpg`，压宽 800 / q68 的缩略 base64 也进 SSE） | `browser_agent._shot` |
| `data/llm_failures/` | 模型输出修不回来的原文，排查用 | `llm.py` |
| `data/screenshots/deliver-1..6*.png` | 六张交付截图（工作台/用例/结果/报告/代理/历史） | `scripts/make_screenshots.py` |
| `runs/regression-<ts>.json`、`runs/last_regression.json` | 回归记录（六步耗时、通过、失败尾巴） | `scripts/run_all.py` |
| `tests/eval/last_run.json`、`baseline.json` | 金标数字与锁定基线 | `tests/eval/run_eval.py` |
| `server.out.log` / `server.err.log` | 服务日志（已 gitignore） | uvicorn |
| `legacy/v1/` | 改造前全量快照（含旧 `casepilot.db`，178 条用例源） | 一次性归档 |

**当前库内事实**：`cases` 表 178 条，全部 `legacy=1`（v1 迁移而来，`legacy_id` 唯一，重跑 0 新增）；`runs` 表有 20+ 条（含本轮验证跑）；风格样本 `normal=0 / legacy=8` → 意味着现在生成时注入的风格全部标了 `[legacy]`，**这是正常状态不是 bug**。

---

## 9. 验证与复跑（每项都给命令 + 预期 + 耗时）

| 目的 | 命令 | 预期 | 耗时 |
|---|---|---|---|
| 服务活着 | `Invoke-WebRequest http://127.0.0.1:8600/api/health` | `ok:true`、`model.key:true`、`browser_channels` 含 msedge | 1s |
| 六项回归 | `python scripts/run_all.py --base http://127.0.0.1:8600` | 打印 `6/6`，写 `runs/last_regression.json` | ~20s |
| 设计门禁 | `python scripts/check_design.py` | 三行 PASS，exit 0 | 2s |
| 接口冒烟 | `python tests/api_smoke.py` | 全绿（鉴权/变量传递/边界） | 2s |
| 界面冒烟 | `python tests/ui_smoke.py` | 全绿（Playwright 真跑 demo 页） | 7s |
| 安全五条 | `python tests/test_safety.py` | `5 passed` | 1s |
| 流量分层 | `python tests/test_traffic.py` | 2 条用例、2/2 通过、`L1-L5` 直方图 | 2s |
| 代理面板 | `python tests/drive_agent.py` | 起会话出帧、`data/agent-panel.png` | 11s |
| 录制模式 | `CP_DEBUG_PORT=9333` 起服务 → `python tests/test_record.py` | 录到 3 个动作、导出含 `fill/click` | 15s |
| 金标（抽样） | `python tests/eval/run_eval.py --limit 5` | 5 题跑完，写 `last_run.json` | 3-5min |
| 金标（锁定基线） | `python tests/eval/run_eval.py --baseline` | 20 题，覆盖 `baseline.json` | **35-40min** |
| 重出交付截图 | `python scripts/make_screenshots.py http://127.0.0.1:8600` | `deliver-1..6` 六张 | ~40s |

**验收口径（必须照这个说，别用 v1 的死数字）**：
1. 回归六项 6/6，且 `runs/last_regression.json` 的 `commit` 字段是当前 HEAD（不一致就重跑）；
2. 金标四项 ≥ `baseline.json`：生成 20/20、结构满分题 18/20、结构分 78/80、judge 解析 100%、要点命中 ≥93.8%；
3. 设计三件套 exit 0；
4. 代理四条实测：goal 跑通、录制导出脚本可独立运行、抓数据出 3 行、复跑出报告；
5. 安全四条实测：`file:///` 403、盘符 403、外域 403、无会话 404。

---

## 10. 我踩过的坑（照抄修法，别重走一遍）

| # | 现象 | 根因 | 修法 / 防再犯 |
|---|---|---|---|
| 1 | 前端整页 JS 全废：点任何按钮没反应、视图不切换、控制台 `Unexpected string` | 写 `index.html` 时反引号被工具链吞掉，模板串变成 `$"流量导入（{r.count} 条）"` | 改完一定要在真实浏览器里跑一遍；怀疑语法就 `pip install esprima`，把 `?.`/`??` 用正则降级后 `esprima.parseScript(src)`，报错行号就是真凶 |
| 2 | `/api/import_traffic` 报「不是合法 JSON」，但明明 POST 的是 JSON | `main.py` 当时**没 `import json`**，`NameError` 被 `except` 吞成 `BAD_PARAM`，错误信息骗人 | 被"参数错"骗时先看 `server.err.log` 有没有 `name 'json' is not defined`；函数内临时 `print` 是最快的定位手段 |
| 3 | 同上，改成声明 `file: UploadFile = File(None)` 后仍然"不是合法 JSON" | 声明了 multipart 表单参数，FastAPI 会按 multipart 解析，JSON body 被吃掉 | 改成只收 `request: Request`，自己按 `content-type` 分支：multipart → `await request.form()`，否则 → `await request.body()` |
| 4 | `file:///C:/Windows/win.ini` 居然能跑（200） | 先算 `_abs(url)` 拼成 `http://127.0.0.1:8600/file:///...`，再校验就通过白名单了 | **原始串先判协议**：`"://" in url or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:")` → `safety.check_scheme` |
| 5 | 传 `file://` 时返回的是 400 `BAD_PARAM` 而不是 403 `SAFETY_SCHEME` | 路由里"目标必填"校验排在协议校验前面，先抛了 | 校验顺序固定：协议 → 模式 → 目标 → 动作类参数 |
| 6 | 录制模式每条动作被记两遍 | `add_init_script` 注入一次，`page.goto` 后又 `evaluate` 注入一次，监听器叠加 | **只留 `add_init_script`**；脚本内部用 `if (!window.__cpRec)` 幂等保护 |
| 7 | 导出的 `.py` 拿去独立跑必崩（找不到元素） | 导出时把元素"名字"直接当 CSS 选择器 | 导出用语义 helper：CSS → `get_by_label` → `get_by_placeholder` → `[name=]` → `get_by_role`；导出后**必须真跑一次**再算完成 |
| 8 | 导出脚本 `p.chromium.launch()` 崩：找不到可执行文件 | 机器上 `PLAYWRIGHT_BROWSERS_PATH` 指向的目录没有内核 | `launch()` 里 channel 兜底链 `msedge → chrome → 自带`，任一个成功即用 |
| 9 | 起服务报 `address already in use` / bind 失败 | 旧 v1 进程还占着 8600（改了端口号，老的 8600 是 v1） | `(Get-NetTCPConnection -LocalPort 8600 -State Listen).OwningProcess` → `Stop-Process -Force`；`CommandLine` 查不到是权限问题，别耗时间 |
| 10 | 后台起的服务"没反应"、也看不到任何输出 | `Start-Process` 吞掉了 stdout/stderr | 一律 `-RedirectStandardOutput/-RedirectStandardError` 到文件；测试脚本把状态写 `drive.log` 再判产物 |
| 11 | Playwright `strict mode violation`：`text=填入示例` 命中两个 | 文本选择器命中多处 | 用 id 选择器（`#btn-sample`），别用可见文本定位测试目标 |
| 12 | 交付截图里顶栏"飘"到页面中间、出现重影 | `full_page=True` 截图时 `sticky` 顶栏被复制到每个视口位置（不是 bug） | 交付截图改元素截图（`locator.screenshot()`）或 `full_page=False` |
| 13 | 金标全量跑到 3/20 就废了 | 中途重启服务，评测进程被 kill，数据丢弃 | 金标期间**不许重启服务、不许改后端**；要改就先停下评测 |
| 14 | 金标单题 48-257 秒，全量 39 分钟 | 一题 8 条用例、分片并发、judge 再调一次模型 | 日常只跑 `--limit 5`；只有要改口径时才跑全量 `--baseline` |
| 15 | 改完后端接口仍然按老逻辑跑 | uvicorn 没开 `--reload` | 改 `app/` 下任何文件 → 重启；改 `static/` → 刷新浏览器即可 |
| 16 | 新增 `icons.js` 后页面报 `icon is not defined` | `main.py` 当时没挂 `StaticFiles`，`/static/*` 全 404 | 已修：`app.mount("/static", StaticFiles(...))`；新增静态文件后确认 `/static/xxx` 能 200 |
| 17 | 预算输入框被挤成三行、字号怪 | 用了 `.row` 布局 + 写了不存在的变量名（`--bg-sub/--bg-card/--mono`） | 三格用 `grid-template-columns:repeat(3,1fr)`；出现"样式不生效"先用 `check_tokens.py` 查变量是否真的定义了 |
| 18 | 断言表"通过"列文字竖排 | 列宽 36px 装不下"通过/失败" | 列宽 52px + `white-space:nowrap` |
| 19 | `python scripts/run_all.py` / `tests/test_traffic.py` 无参跑报「连接失败」 | 5 个脚本的默认 base 还写着旧端口 **8601**（端口从 8610→8600 那次只改了全局，漏了脚本默认值）；`run_all --base` 一传就被掩盖，所以闸门一直是绿的 | 已统一成 8600（`run_all.py` 的 `--base` 默认也改）；**教训：闸门脚本的默认值要和文档对齐，否则只有"照文档手敲"的人会踩** |
| 20 | 报告里看不到 L1-L5 | `reports.py` 只渲染断言类型/期望/实际，层级只在网页结果面板里 | 已修：断言表加「层级」列（`L1`-`L5` 徽标）+ 顶部「断言分层 L1×2 · L2×7 …」一行 |
| 21 | 代理暂停十几秒后一恢复就 `budget_exceeded` | `over_budget()` 用 `time.time() - started_at`，把暂停时长也算进 `max_seconds` | 已修：`Session.elapsed()` 扣掉 `_paused_sec`，暂停不烧预算（实测暂停 9s，墙钟 24s / 内部计时 16s） |
| 22 | 用不存在的 session_id 调 `/api/agent/pause|resume` 返回 500 | 这两个路由没走 `_sess()`，直接 `SESSIONS[sid]` → KeyError | 已修：统一走 `_sess()` → 404 `SESSION_NOT_FOUND`（与 stop/session 一致） |

---

## 11. 当前基线（原样抄，别四舍五入）

### 11.1 金标（`tests/eval/baseline.json` / `last_run.json`）

| 指标 | 值 |
|---|---|
| 跑完时间 | 2026-12-10 05:57:46 |
| 题量 | 20（CRUD/边界/流程/安全/契约 各 4） |
| 生成成功 | **20/20 = 100%** |
| 结构满分题数 | **18/20 = 90%**（另 2 题只生成 2 条用例，结构 3/4） |
| 结构分合计 | **78/80 = 97.5%** |
| judge 解析率 | **100%**（20/20 样本可解析） |
| 要点命中 | **93.8%** |
| 单题平均耗时 | 111,230 ms |
| 总墙钟 | 2,329,229 ms（≈39 分钟） |
| 掉结构分的两题 | 「安全」与「契约」各有一题只出 2 条用例（结构 3/4） |

### 11.2 六项回归（`runs/last_regression.json`，2026-12-10 06:00:56）

| 步骤 | 结果 | 耗时 |
|---|---|---|
| 设计三件套 | PASS | 127 ms |
| 接口冒烟 | PASS | 1,757 ms |
| 界面冒烟 | PASS | 7,157 ms |
| 安全边界 | PASS | 119 ms |
| 流量分层 | PASS | 1,180 ms |
| 代理面板驱动 | PASS | 10,877 ms |
| **合计** | **6/6** | ≈21 s |

> 注意：本记录的 `commit` 字段在 2026-12-10 06:49 复跑后已刷成 `c5674d1`（6/6）。之后若再有改动，记得重跑一次再对外报数。

### 11.3 本轮实测产物（可复现）

| 项 | 证据 |
|---|---|
| goal 会话 | `20261210-052144-daee`，6 步，`passed=true`，每步 317-370ms |
| 导出脚本独立跑 | `data/agent-full.py`（74 行）、`data/record-full.py`（82 行），均 exit 0 |
| 录制会话 | `20261210-054245-fa11`，4 个动作（`#username` / `#password` / `#login-btn`） |
| 抓数据 | `20261210-052730-3dcb`，replayed=3，抽到 3 行商品 |
| 复跑出报告 | `passed=1/1` → `data/reports/report-ui-20261210-052833-8a91.html` |
| 示例报告 | `data/reports/report-20261210-060211-31dd.html`（10,403 B，已交付） |
| 六张截图 | `data/screenshots/deliver-1..6*.png`（92/34/71/61/72/97 KB） |

---

## 12. 遗留与挂账（诚实清单 + 建议下手路径）

| # | 项 | 状态 | 为什么没做 | 建议怎么接 |
|---|---|---|---|---|
| 1 | 视觉模型接入（真视觉，非 DOM 降级） | **未做** | 用户没有多模态 key，用户已拍板"以后补" | 拿 key 后只改 `app/vision.py`：`probe()` 换真实图像请求、`describe()` 出结构化描述、`CP_VISION=1` 打开；验收＝`/api/agent/sessions` 的 `vision.available=true` + 一条 canvas 用例能跑 |
| 2 | canvas / 纯视觉回归 | **未做** | 依赖第 1 项 | 视觉接通后补一个 `<canvas>` 演示页 + 截图比对（SSIM 阈值），加进 `run_all.py` 第七步 |
| 3 | 样张库 30 张 + 用户点选回执 | **部分** | 实际 15 张、4 章；用户没在页面上点"导出回执" | 若要补：先扩到 30 张（`docs/视觉样张库.html`），再让用户点一遍导出；**或**承认现状（`DESIGN.md` §11 已按五问答案等价回填决策表） |
| 4 | Modbus / 串口适配 | **未做** | 没有真机、没装 `pymodbus` | 有设备再谈；接口层可先做"报文用例 → 模拟从站"的离线版 |
| 5 | 演示视频重录 | **未做** | 需要用户出镜/出画面；v1 录屏正本在 E 盘 | 先写 3 分钟讲解词（第 14 节 B），一次录完 |
| 6 | 推 GitHub | **未做** | 红线：推之前必须问用户；workflow 用了 self-hosted runner | 见第 14 节 C |
| 7 | `docs/诊断与重构方案.md` §七 的 `<!--METRICS-->` 占位 | **未回填** | 优先级低于交付 | 用第 11 节的真实数字替换，2 分钟的事 |
| 8 | 重复的调试 `print`（同一段打印两遍） | **已修（2026-12-10）** | — | 已删重复对；`grep "[traffic] 收到" app/main.py` 只剩 1 处 |
| 9 | `/api/import_traffic` 的 `levels` 曾是占位值 | **已修（2026-12-10）** | — | 改为按断言 `level` 真实计数并附 `deep_cases`；实测 `{"L1":2,"L2":7,"L3":2,"L4":3,"L5":1}`、`deep_cases=2` |
| 10 | `.github/workflows/regression.yml` 未验证过 | **未验证** | 没有 self-hosted runner 环境 | 先在本地 `act` 或用真 runner 跑一次再声称可用 |
| 11 | 生成侧没强制模型写 `level` | **设计缺口** | 靠 `infer_level` 推断足够用 | 想提高 L5 占比就改 `prompts.py`，加"每条断言必须标 level 并说明业务含义" |
| 12 | 界面用例的变量/登录态复用 | **短板** | 界面引擎目前每条用例独立开页 | 加 `storage_state` 复用：登录一次存 `state.json`，后续用例 `new_context(storage_state=...)` |
| 13 | 5 个脚本默认端口残留 8601（无参跑必失败） | **已修（复检轮）** | 旧端口迁移只改全局没改脚本默认值，而闸门总是传 `--base` 所以一直绿 | 已统一 8600；以后改端口要 `grep 8601|8610` 全仓扫一遍 |
| 14 | 报告不显示 L1-L5（与"报告能说清测到多深"的说法不符） | **已修（复检轮）** | `reports.py` 只渲染类型/期望/实际 | 已加「层级」列 + 顶部分层行；改报告模板后记得看 `badge b-lv` 数量 |
| 15 | 代理暂停时长被算进时长预算 | **已修（复检轮）** | `over_budget` 用墙钟 | 已用 `elapsed()` 扣 `_paused_sec`；复测暂停 9s 不触发超限 |
| 16 | 无效会话调 pause/resume 返回 500 | **已修（复检轮）** | 两个路由没走 `_sess()` | 已统一 404 `SESSION_NOT_FOUND` |
| 17 | 矩阵外：`codegen.py` 生成的 pytest 用 `requests`，同样不吃 `trust_env=False` | **已知（低）** | 生成物跑在用户机器上，`requests` 遇 socks 代理只走代理不崩，与 httpx 的 ImportError 不同类 | 若要更稳：生成模板里加 `session.trust_env = False`，并在注释说明"测试内网时绕开系统代理" |

---

## 13. 红线与纪律（违反即返工，执行方必须逐条遵守）

1. **密钥**：`.env.local` 不进 git、不进聊天、不进文档、不打日志；提交前跑一次 `git diff --cached | Select-String 'sk-[A-Za-z0-9]{12,}|API_KEY=\S{12,}'`。
2. **大文件**：`.mp4` 不进 git（正本在 E 盘），`.db` 只在 `data/` 且已 ignore。
3. **产品源码零本机绝对路径**：`app/`、`static/` 里不许出现 `D:\`、`C:\Users\`；需要路径就进 `config.py` 读环境变量。`docs/` 与交接文档允许写路径。
4. **不删数据**：任何"清空/复位"操作一律改口径叫"批量删除"，且必须先 `--dry` 或先备份；禁"删库"字样与 `rm -rf data/`。
5. **只测本机或自有页面**：默认只放 `127.0.0.1/localhost`；开外站必须用户明确同意 + 只读。
6. **验证码即停**：命中验证码文本立刻 `blocked`，不许尝试绕过、不许代填。
7. **推 GitHub 前必须问用户**：包括是否私有、是否推 `feat/product-complete`、workflow 用不用 self-hosted。
8. **不打穿现有闸门**：`check_design.py` 三项必须 exit 0；`run_all.py` 必须 6/6；金标四项不得低于 `baseline.json`。要降低任何一项，先拿到用户明确同意并同步改口径文档（`改进计划.md` §4 + `验收记录.md`）。
9. **改后端必须重启**，重启必须按 §2.3 的方式（重定向日志），不许让 `Start-Process` 裸跑。
10. **不许"声称完成"而不给证据**：每个交付必须带「命令 + 输出 + 产物路径（或截图）」。

---

## 14. 下一步候选（直接可派工，按性价比排序）

### A. 把「生成侧分层」做实（性价比最高，1-2 小时）

- **目标**：让模型生成的用例自带 `level` 与业务语义，L5 占比从"靠推断"变成"靠设计"。
- **改动点**：`app/prompts.py` 的接口/界面两套 prompt 加断言分层要求 + 每条断言一句"为什么这层"；`app/checker.py` 加一条"断言层级分布"自检（全 L1-L2 标黄）。
- **验收**：金标 `--limit 5` 跑完，`levels` 直方图里 L4+L5 占比 ≥50%，六项回归仍 6/6。
- **风险**：prompt 变长会拉高耗时（当前单题 111s），控制在 +15% 内。

### B. 演示脚本 + 3 分钟讲解词（1 小时，面试直接能用）

- **目标**：`docs/演示脚本.md`：从"空库 → 贴 cURL → 生成 → 跑 → 报告 → 代理登录 → 录制 → 导出 Python → 抓数据出表 → 历史页回归卡"一条线，每步一句话台词 + 预期屏幕。
- **验收**：文字稿 + 时间轴（0:00-3:00）+ 三个"翻车了怎么说"的兜底话术（模型超时、浏览器没起、端口被占）。
- **风险**：无代码风险。

### C. 推 GitHub（30 分钟，**需用户点头**）

- **前置**：确认私有库；`git log -p --all | Select-String 'sk-'` 无命中；`.env.local` 不在历史。
- **动作**：`git remote add origin …` → 推 `feat/product-complete` + tag；README 顶部加三张截图（用 raw 链接或 `docs/` 相对路径）。
- **验收**：远端能看到 `c5674d1` 与两个 tag；本地 `git status` 干净。
- **风险**：历史里若有密钥就不可逆（必须先扫描）；self-hosted workflow 在别人机器上跑不了。

### D. 代理能力增强（半天到一天）

- **D1 会话持久化**：`SESSIONS` 存内存，进程重启即丢 → 落 sqlite（表 `sessions`），支持 `/api/agent/sessions` 列历史。
- **D2 失败自愈**：动作失败后先重扫快照重试一次，再让模型换目标（当前只重试一次定位）。
- **D3 用例 DSL 导出**：会话步骤 → 独立 pytest 文件（带 fixture、断言、截图钩子），比现在的脚本更"工程"。
- **验收**：重启服务后旧会话仍可查；注入一个失败动作能看到自愈日志；导出的 pytest 能 `pytest -q` 全绿。

### E. 界面引擎登录态复用（2 小时，解决真实痛点）

- 现状：每条界面用例独立开 context，带登录的页面每条都要重登。
- 做法：`ui_runner.run_suite` 先跑一条 `login` 用例，`context.storage_state(path=…)`，后续用例 `new_context(storage_state=…)`。
- 验收：3 条需要登录的界面用例总耗时下降 ≥40%，全绿。

### F. 报告升级（3 小时）

- 现状：单文件 HTML 已含 KPI/断言表/归因/截图。
- 加：分层雷达（L1-L5 覆盖度）、失败用例的"最小复现 curl"一键复制、同一 `target` 的历史对比（上一轮 vs 这一轮新失败的用例）。
- 验收：报告在离线打开（断网）仍完整；对比区能列出"新失败/已修复"。

### G. 金标扩题 + 并行压缩（半天，只在要对外报数字时做）

- 20 题 → 40 题（每类 8 题），`run_eval` 支持 `--jobs 3` 并行题级调度（注意别打爆模型限流）。
- 验收：40 题跑完 ≤20 分钟，`baseline.json` 同步更新，`验收记录.md` 口径跟着改。

---

## 15. 怎么指挥执行方（给指挥 Agent 的写法规范）

### 15.1 先知道执行方的能力边界

- 它能：读写本机文件、跑 PowerShell/Python、起停服务、开真浏览器（Edge/Chrome）、截图、跑测试、改代码、提交 git。
- 它的执行模式是**完全访问**（无沙箱），命令直接落在真实 Windows 上，所以**你的指令必须自带边界**——它不会每次来问你"要不要执行"。
- 它不会：替用户点验证码、访问内网无授权的系统、把密钥打进日志、未经同意推远端。

### 15.2 一条合格指令必须含 6 个字段

```
【目标】一句话说清要达成什么（可验证的状态，不是动作）
【范围】允许改哪些文件/目录；哪些绝对不许动
【验收】用什么命令、看什么数字/产物算过
【不破坏】现有 6/6 回归 + 金标 ≥ baseline + 三件套 exit 0
【交付】给我什么（文件路径/截图/命令输出/报告链接）
【遇到阻塞】哪些情况必须停下来问我，而不是自己拍板
```

### 15.3 好指令 vs 坏指令（真实对照）

| 坏 | 为什么坏 | 改成 |
|---|---|---|
| "优化一下代理" | 没有可验证状态，它会瞎改 | "代理 goal 模式在 demo 页登录时，若某步定位失败，要重扫快照重试一次；验收＝注入一个坏 selector 能看到 heals≥1 且最终 passed；回归 6/6" |
| "把视觉接上" | 没有 key，必然卡住 | "先只改 `vision.py` 的 `probe()`，无 key 时返回 `available:false` 不报错；验收＝有/无 key 两种情况下 `/api/agent/sessions` 都不 500" |
| "报告再好看点" | 主观，无法验收 | "报告加 L1-L5 覆盖度条；验收＝在 1440 宽下不出横向滚动、断网可打开、`check_design.py` exit 0" |
| "推上去吧" | 违反红线 | "先做密钥历史扫描并给我结果，我确认后再推私有库" |

### 15.4 交付验收时你要检查什么（防它自吹）

1. **命令与输出**：是不是真跑了（有时间戳、有退出码），而不是"应该可以"。
2. **产物存在性**：报告/截图/JSON 的路径能不能打开，字节数是否合理。
3. **回归没退化**：`runs/last_regression.json` 的 `commit` 是否等于新 HEAD、是否 6/6。
4. **口径一致**：它引用的数字是不是 `baseline.json` 里的（不是 v1 的 17/20、89%）。
5. **诚实性**：没做的有没有明说"没做"；有没有把"降级方案"说成"已实现"。

### 15.5 建议的推进节奏

```
第一轮：跑一次 §9 的六项回归 + /api/health，确认基线没漂（20 秒）
第二轮：挑第 14 节的一个方向，按 15.2 的格式下指令
第三轮：验收（15.4），过了再进下一个方向；不过就打回，只修不扩
```

---

## 16. 一页速查卡

```powershell
# 环境
cd "D:\code work\gitcode\casepilot"
D:/code work/python/venv/Scripts/python.exe -V          # 3.12.10

# 起 / 停服务
Start-Process "D:/code work/python/venv/Scripts/python.exe" `
  -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8600" `
  -RedirectStandardOutput "server.out.log" -RedirectStandardError "server.err.log" -WindowStyle Hidden
(Get-NetTCPConnection -LocalPort 8600 -State Listen).OwningProcess | ForEach-Object { Stop-Process -Id $_ -Force }

# 体检（20 秒）
(Invoke-WebRequest http://127.0.0.1:8600/api/health).Content
D:/code work/python/venv/Scripts/python.exe scripts/run_all.py --base http://127.0.0.1:8600
D:/code work/python/venv/Scripts/python.exe scripts/check_design.py

# 金标
D:/code work/python/venv/Scripts/python.exe tests/eval/run_eval.py --limit 5        # 3-5 分钟
D:/code work/python/venv/Scripts/python.exe tests/eval/run_eval.py --baseline       # 35-40 分钟，会覆盖基线

# 截图重出
D:/code work/python/venv/Scripts/python.exe scripts/make_screenshots.py http://127.0.0.1:8600

# git
git -C "D:\code work\gitcode\casepilot" status --short
git -C "D:\code work\gitcode\casepilot" log --oneline -3
```

**常见故障 → 第一反应**

| 故障 | 第一反应 |
|---|---|
| 页面按钮全无反应 | 打开控制台看语法错误（大概率 JS 引号/反引号被吞） |
| 接口 400 "不是合法 JSON" | 先查 `server.err.log` 有没有 `NameError`，别信错误文案 |
| 代理 403 | 看 code：`SAFETY_SCHEME` 换 http；`SAFETY_HOST` 勾外站或换本机 |
| 代理 500 `AGENT_START_FAILED` | `CP_BROWSER_CHANNEL` 与 Edge/Chrome 是否可用；用 `python tests/drive_agent.py` 复现 |
| 报告 404 | `/reports/<name>` 的 name 必须来自返回体，不能自己拼 |
| 生成 503 | `/api/health` 看 `model.key`；`LLM_REJECTED` 是密钥/额度问题 |
| 回归某项红 | 看 `runs/last_regression.json` 对应步骤的 `tail`（最后 6 行输出就在里面） |
| 端口占用 | `Get-NetTCPConnection -LocalPort 8600 -State Listen` → 杀 |
| 改后端没生效 | 没重启（无 `--reload`） |

---

## 附：这份文档覆盖了什么、没覆盖什么

**覆盖**：项目定位、代码地图（60+ 个源码文件、行数、职责）、33 条 API、20 个错误码、3 张表、12 项环境变量、12 条验证命令、5 条验收口径、18 个坑、12 项挂账、7 个下一步方向、指挥规范。

**没覆盖（故意的）**：密钥值、用户的个人信息与求职细节、聊天过程中的争论与反复（结论已进文档）、v1 的完整代码细节（在 `legacy/v1/`，需要就看，不要维护）。



