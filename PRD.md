# CasePilot · 项目交接文档（PRD + 背景 + 实现细节）

> 用途：**交接给其他 AI/开发者继续改进本项目**的完整上下文。自包含，读完可直接接手。
> 编写：2026-12-10 ｜ 版本 v1.0（demo 已跑通）

---

## 0. 路径清单（先看这个）

| 项 | 位置 |
|---|---|
| **代码仓库（本地）** | `D:\code work\gitcode\casepilot\` |
| **GitHub（公开）** | https://github.com/mozhenming/casepilot |
| **面试文档区** | `E:\doubaowoke\简历优化投递面试站\04-面试\项目资料\CasePilot\`（速记卡/项目介绍/面试题清单/测试报告/演示脚本/演示录屏.mp4/演示截图\） |
| 服务启动 | `cd D:\code work\gitcode\casepilot && "D:/code work/python/venv/Scripts/python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8600` |
| 服务地址 | http://127.0.0.1:8600（自带 demo 接口 `GET /api/ping?msg=hi`） |
| 密钥 | `.env.local`（OPENAI_COMPATIBLE_API_KEY=MiMo key，**不进 git**，从 `D:\code work\gitcode\aiclassroom-local\.env.local` 同源） |
| Python 环境 | `D:\code work\python\venv\`（fastapi/uvicorn/requests/openpyxl 都在这） |
| 金标评测 | `tests/golden_eval.py` + `tests/golden_results.json` |

## 1. 项目背景（诚实声明，改进时请保持诚实口径）

**⚠️ 重要：本项目是为求职简历准备的项目。** 用户是 23 岁本科求职者（桂电 2025 届），主投 **AI 测试/应用开发岗**（深圳，2026-12-12/13 招聘会）。本项目定位是**简历二项目**，开发方式是 vibe coding：用户当产品经理+架构师+测试，AI 当初级工程师写代码，用户审代码验收。

**为什么做这个项目**（选型逻辑，2026-12-10 凌晨 6 轮需求深挖定的）：
1. 前一个二项目 AIClassRoom（AI 互动课堂）被用户判定「与 VKB 项目定位重复」（都是教学方向）弃用
2. 新项目的筛选标准：**面试官少见 + 自己学新东西 + 与 VKB 松联动 + 面试演示够 + 不难 + 直击 AI 测试岗 + 有现成轮子**
3. 最终选「AI 接口测试工具」方向（用户举例的「自动化 Postman」的 AI 化）——补用户最大短板（他此前「pytest 是 AI 写的我不会」，做完本项目测试能力有真项目撑腰）
4. 六个亮点功能是用户明确要求的差异化（「单纯 LLM 工具不够，要做成应用得有亮点」）

**与用户其他项目的关系**（不重叠、松联动）：
- **VKB**（视频知识库，github.com/mozhenming 下另一个仓库）：知识管理/教学方向，660 测试体系。CasePilot 的「资料上传」功能可以吃 VKB 导出的知识文档当用例设计上下文（松联动点）
- **AIClassRoom**（github.com/mozhenming/aiclassroom-testing）：已降级为「一行实践」，其 **Llm-as-judge 金标评测方法论迁移到本项目**（tests/golden_eval.py 就是迁移产物）

**主线叙事**（面试口径）：「给 AI 产品建质量体系」——VKB 测知识库检索质量，CasePilot 用 AI 给接口建质量（而且用 Llm-as-judge 测 AI 生成的用例质量——测试工具自己也被测）。

## 2. PRD

### 2.1 产品定位

**一句话**：输入接口信息 → AI 生成测试用例（等价类/边界值/异常/断言 + 设计思路）→ 批量执行 → 测试报告。

**与竞品的差异**（面试必答）：
| 工具 | 定位 | 缺什么 |
|---|---|---|
| Postman | 手动调试接口 | 用例设计靠人（边界漏、异常想不到、断言弱） |
| HttpRunner | 自动化执行框架 | 用例还是人写的 |
| **CasePilot** | **AI 生成用例+自动执行+报告** | 补的就是「用例设计 AI 化」这一环 |

### 2.2 目标用户与场景

- **真实场景**：面试演示（HR/技术面试官）——demo 稳定性优先（自带 /api/ping 就是为此设计的）
- **产品假设用户**：初中级测试工程师（写套路用例费时）、开发自测
- 实用性定位：~~面试演示够用~~（2026-12-10 升级为**完全体**定位，见 `改进计划.md`）

### 2.3 核心功能（P0，已实现）

1. **导入接口**：URL/cURL/文本描述（自由文本，LLM 理解）
2. **AI 生成用例**：默认 8 条（3-20 可调），覆盖等价类-有效/等价类-无效/边界值/异常/安全，每条带断言+rationale
3. **批量执行**：requests 真发请求、真断言（status/body_contains/json_field 三类）
4. **测试报告**：通过率/失败明细/latency

### 2.4 六大亮点（P1，已实现，用户钦点的差异化）

| # | 功能 | 实现位置 | 说明 |
|---|---|---|---|
| ① | Excel 导出 | `app/exporter.py` | openpyxl 生成 .xlsx（9 列含设计思路） |
| ② | 历史续写 | `app/db.py` + 前端「续写」按钮 | SQLite 存用例，选历史用例注入 prompt「接着编写」 |
| ③ | 风格学习 | `db.style_hint()` | 历史用例抽「命名/分类/断言偏好」样本注入 prompt（few-shot） |
| ④ | 资料上传 | `/api/upload_refs` | txt/md 上传→进生成上下文（VKB 文档喂它=松联动） |
| ⑤ | 思路可视化 | `generator.py` 的 design_notes+rationale 字段 | 每条用例带「为什么这么设计」（可解释性） |
| ⑥ | 用例自检 | `app/checker.py` | 覆盖率 4 维度（类别覆盖/P0 存在/断言有效性/边界占比）+补漏建议 |

### 2.5 技术架构

```
前端 static/index.html（原生 HTML+JS 单页，零依赖）
   │  fetch JSON
后端 FastAPI（app/main.py 路由）
   ├── generator.py  ← AI 生成层：MiMo（openai-compatible）+ 结构化 JSON prompt
   ├── runner.py     ← 执行层：requests 真请求 + 三类断言（现成轮子）
   ├── checker.py    ← 自检层：覆盖率 4 维度
   ├── db.py         ← SQLite：历史库 + 风格提取
   └── exporter.py   ← openpyxl：Excel 导出
```

**数据流**：前端填接口信息 → POST /api/generate（generator 调 MiMo 出 JSON 用例，存 SQLite）→ 用户点执行 → POST /api/run（runner 逐条 requests+断言）→ 报告；随时可 /api/check 自检、/api/export 导出。

**关键设计决策**：
- LLM 输出**结构化 JSON**（系统 prompt 给 schema）+ 容错解析（剥 markdown 代码块、正则提取兜底）——AI 输出不稳的工程化处理
- **rationale 字段是灵魂**——AI 黑盒变白盒，直接回应「AI 生成敢用吗」
- 执行引擎和生成层解耦——runner 不依赖 AI（纯 requests），换协议（如 Modbus）只需插适配器
- 自带 /api/ping demo 接口——演示/自测不依赖外网

### 2.6 API 清单

| 接口 | 方法 | 入参 | 出参 |
|---|---|---|---|
| `/api/generate` | POST | {api_info, refs?, extend_ids?, case_count?} | {design_notes, cases[]} |
| `/api/run` | POST | {cases, base_url?} | {total, passed, failed, pass_rate, results[]} |
| `/api/check` | POST | {cases} | {score, coverage, issues, suggestions} |
| `/api/history` | GET | ?limit | 用例列表 |
| `/api/export` | POST | {cases, api_info} | xlsx 文件流 |
| `/api/upload_refs` | POST | multipart file | {filename, text} |
| `/api/ping` | GET | ?msg | {echo, len}（demo 接口） |

## 3. 项目细节（实现说明，接手必读）

### 3.1 模块职责

| 文件 | 职责 | 关键点 |
|---|---|---|
| `app/generator.py` | AI 生成用例 | 系统 prompt 写死测试方法论；temperature 0.3；`urllib.request.install_opener(ProxyHandler({}))` 禁代理（见坑 1） |
| `app/runner.py` | 执行引擎 | `parse_steps` 从用例文本正则抽方法/URL/JSON body；断言三类型判定 |
| `app/checker.py` | 用例自检 | 4 维度：COVER_DIMS 类别覆盖/P0/断言 type 非空/边界值占比≥15%；每问题 25 分 |
| `app/db.py` | SQLite 三函数 | save_cases/list_cases/style_hint（风格抽样）/extend_from（续写上下文） |
| `app/exporter.py` | xlsx 导出 | 9 列：ID/标题/类别/优先级/接口/步骤/期望/断言/设计思路 |
| `app/main.py` | FastAPI 路由 | 同步 def 路由（FastAPI 自动线程池） |
| `static/index.html` | 前端 | 原生 JS 全局 CASES 状态；按钮四件套（生成/执行/自检/导出） |

### 3.2 已知问题清单（金标评测发现，改进方向）

| # | 问题 | 数据 | 建议修复 |
|---|---|---|---|
| 1 | **服务端 500 无兜底** | 金标 20 题中 3 题 500（MiMo 偶发/超时） | generator 加重试 1 次+失败提示（参考 aiclassroom 的 Retry/Repair） |
| 2 | **Llm-as-judge 解析失败 8/17** | 裁判输出截断/格式漂移（跨项目复现的坑！aiclassroom 也踩过） | 裁判 prompt 简答式+max_tokens 加大+正则兼容全角冒号（golden_eval.py 的 judge 函数） |
| 3 | 断言三类是子集 | 复杂业务断言（金额计算/原子性）覆盖不了 | 扩断言 DSL 或 AI 生成 python 断言片段 |
| 4 | 契约类用例质量偏低 | 契约类 3.0/8（简单接口下裁判打分严格） | 契约类 prompt 模板单列 |
| 5 | 无重试/回归调度 | 手动点执行 | 接 cron/CI（GitHub Actions） |

### 3.3 踩坑记录（改进时别再踩）

| 坑 | 现象 | 修复 |
|---|---|---|
| **socks5 代理被 urllib 误读** | 金标脚本 0 输出卡死（env 里 ALL_PROXY=socks5:// 被 urllib 当 http 代理，socks5 协议它不认） | `urllib.request.install_opener(build_opener(ProxyHandler({})))` 空代理——本地/直连请求全禁代理。**服务端 generator.py 同坑同修** |
| uvicorn 起服务报 no module fastapi | 系统 python 无 venv 包 | 必须用 `D:/code work/python/venv/Scripts/python.exe -m uvicorn` |
| 后台任务 stdout 丢输出 | python -u 也没输出（重定向层吞） | 以产物文件（json）为准，别信 stdout 日志 |

### 3.4 测试体系（质量证据）

- **金标 20 题**（tests/golden_eval.py）：5 类接口场景（CRUD/边界/流程/安全/契约）× 4 题，每题 4 个质量要点（有效等价类/无效参数/边界/可执行断言）
- **双评分 8 分制**：结构 4 项（设计思路/用例数≥5/断言具体/rationale 完整）+ Llm-as-judge 要点 4 项
- **v1 结果**：生成 17/20（3 题 500）；**结构 17/17 全满分**；裁判有效样本 9 题要点命中 **3.56/4（89%）**；流程类 7.8/8 最强
- **自举冒烟**：用自带 /api/ping 当被测对象全链路真跑（生成 24s→执行 66.7%→自检 75 分）

## 4. 简历/面试口径（改进后请保持一致）

- **简历写法**：「自研 AI 接口测试工具 CasePilot」——轮子（requests/FastAPI/openpyxl）是现成的，**测试体系设计（prompt 工程/rationale 外显/自检/金标）是自己的**。不冒充原创框架，不编造用户量
- **数字口径**：金标 20 题 / 结构 100% / 要点命中 89% / 六亮点 / 24 秒生成
- **一句话定位**：「Postman 是手动调试工具，这是 AI 生成用例+批量执行+报告的自动化测试应用」
- 禁「删库」字样（用「批量删除」）；密钥绝不进 git

## 5. 红线（改进时必须遵守）

1. 不编造简历内容（面试一问就穿帮）
2. `.env.local`/密钥不进 git（.gitignore 已配）
3. 简历口径：轮子是现成的、体系是自己的——不冒充原创产品
4. **定位更新（2026-12-10 用户拍板）：项目完全体**——按产品级完成度做（功能完备/健壮/UI 专业/测试文档齐全），面试演示只是场景之一；不为炫技堆无价值复杂度，但不以「演示够用」降配。详见 `改进计划.md`

## 6. 建议改进路线（TODO 优先级）

> **最新执行计划见同目录 `改进计划.md`**（AI 浏览器代理 + UI 升级完整施工手册，含 frontend-governance 四阶段 UI 流程），下表为其来源概要。

1. **P0**：生成失败兜底（重试+友好提示）——金标 3 题 500 的修复
2. **P0**：judge 解析加固（简答式 prompt+宽松正则）
3. **P1**：断言增强（AI 生成 python 断言片段/JSON path）
4. **P1**：协议适配器扩展（Modbus/TCP——接用户嵌入式测试经历的钩子）
5. **P2**：回归调度（GitHub Actions 定时跑用例集）
6. **P2**：契约类用例模板优化（契约 3.0/8 的提升）

---

## 7. 现状对齐（2026-12-10 改造完成后回填，不改写上文历史记录）

> 上文 §2-§3 是**改造前**的 v1 实现说明，保留原貌以便对照。下面是「PRD 的说法 → 现在实际是什么」，面试与检索请以本节为准。

| 上文说法 | 现在实际 | 位置 |
|---|---|---|
| 定位「生成用例+执行+报告」 | 加了两层：**分层断言**（L1-L5）与**浏览器代理**（自然语言目标驱动 / 录制复跑） | `app/api_runner.py`、`app/browser_agent.py` |
| 用例模型是自然语言 `steps` | 人读字段（前置/步骤/预期）与机读字段（request/assertions/ui_steps）同源生成、字段级对应 | `app/generator.py`、`app/prompts.py` |
| 执行层 `runner.py` 三类断言、不发 headers | `api_runner.py`：8 类断言 + L1-L5 标注 + headers/query/form/body 四路 + `{{var}}`/`extract` 链式传递 + 无依赖并发 | `app/api_runner.py` |
| 自检 `checker.py` 覆盖率打分（100-25n） | 去掉伪度量，改为确定性校验（缺断言/变量没传/控件不存在/断言文案是编的）+ 金标基线评测 | `app/checker.py`、`tests/eval/` |
| 历史库 `db.py` | `store.py`：runs/cases/feedback 三表 + legacy 用例迁移（178 条）+ 风格样本分 normal/legacy | `app/store.py`、`scripts/migrate_v1_history.py` |
| 报告是页面里的 div | 单文件 HTML（截图内嵌）+ run 落库 + 趋势 + 「上次回归」卡片 | `app/reports.py` |
| API 清单 7 个 | 现 30+ 个：新增界面链路 `/api/ui/*`、代理 `/api/agent/*`（含 SSE 流）、`/api/import_traffic`、`/api/regression` | `app/main.py` |
| 前端原生单页 | 仍是原生单页（零构建、零依赖），但拆成 `tokens.css/app.css/icons.js` 三个静态文件 + 完整设计规范 | `static/`、`docs/DESIGN.md` |
| 金标口径 17/20、结构 100%、要点 89% | **口径变更**：不回退 = ≥ `tests/eval/baseline.json` 实测值；旧数字仅作历史参照 | `tests/eval/run_eval.py` |
| 简历口径「生成用例+执行+报告」 | 可讲成「用例资产生成 → 五层断言 → 双引擎执行 → 失败归因 → 浏览器代理 → 定时回归」，轮子仍是现成的，体系仍是自己的 | `README.md` §7 |

**仍然是事实的诚实声明**（面试别说过头）：
- 轮子（FastAPI/httpx/Playwright/openpyxl/SQLite）都是现成的，自研的是用例模型、断言分层、归因规则、prompt 体系、安全边界与回归流水线。
- 视觉模型未接入（DOM 降级），canvas 与纯视觉回归没做，Modbus 只留了挂账理由。
- 本地单机工具：没有多用户、权限、云端部署；代理会话在内存，重启失效。
