# CasePilot v2 · AI 测试用例平台（接口 + 界面双引擎）

> 一份用例，四种产物：**人工用例文档 / pytest 脚本 / Playwright 脚本 / 真实执行报告**。

v1 是"AI 生成接口用例 + 跑一遍"的 demo；v2 把它重构成**用例资产平台**：
用例是资产，生成只是入口，后面还有自检、执行、归因、报告、回归。

---

## 1. 和 v1 的差别（一句话版）

| 维度 | v1 | v2 |
|---|---|---|
| 用例模型 | 人读与机读混在一个自然语言 `steps` 字符串里，执行靠正则抠 URL | 人读（前置/步骤/预期）与机读（request/assertions/ui_steps）同源生成、字段级对应 |
| 请求能力 | 只发 JSON body，**不发 headers**，鉴权接口一条都测不了 | headers / query / form / body 四路 + `{{var}}` + `extract` 变量传递 |
| 断言 | 3 种，单条用例只能 1 个 | 8 种，单条用例 1-4 个，逐条给期望/实际 |
| 执行 | 串行 | 无依赖并发 4 线程，有依赖自动串行 |
| 界面测试 | 无 | Playwright 真浏览器 + 语义定位 + 失败自愈 + 每步截图 |
| 失败处理 | 一条失败只有 passed=false | 三分类归因（环境/用例/疑似缺陷）+ 置信度 + 原因 |
| 生成稳定性 | 单次长输出，截断即整批失败；3/20 题 500 | 分片并行 + 6 层 JSON 修复 + 截断保留完整用例 + 重试 |
| 报告 | 页面里的一个 div，刷新即丢 | 单文件 HTML（截图内嵌）+ run 落库 + 通过率趋势 |
| 自检 | 覆盖率打分（100-25n，伪度量） | 确定性校验：缺断言/变量没传/控件不存在/断言文案是编的 |

---

## 2. 快速开始

```powershell
cd "D:\code work\gitcode\casepilot\v2"
D:/code work/python/venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8600
```

打开 <http://127.0.0.1:8600>。密钥复用仓库根目录的 `.env.local`（`OPENAI_COMPATIBLE_API_KEY` / `MIMO_BASE_URL`），不进 git。

浏览器默认用本机 Edge/Chrome（`CP_BROWSER_CHANNEL=msedge,chrome`），免下载 140MB 内核；没有就自动退 Chromium。

### 自带的可测对象（断网也能演示）

| 对象 | 地址 | 特点 |
|---|---|---|
| Demo API | `POST /api/demo/login`、`POST /api/demo/orders`、`GET /api/demo/products` | 鉴权、token、参数校验、404/409、库存边界 |
| Demo 页面 | `/demo/shop` | 登录、密码错误提示、搜索、购物车、结算、售罄 |

---

## 3. 目录结构

```
v2/
├── app/
│   ├── main.py          FastAPI 路由 + 全局异常处理 + demo API
│   ├── llm.py           模型客户端：重试 / 6 层 JSON 修复 / 截断保留
│   ├── generator.py     分片并行生成 + 合并去重 + 数据绑定 + 前置条件 + 自检
│   ├── models.py        用例规整（非法条目跳过而不是整批失败）
│   ├── prompts.py       接口 / 界面 / 定位 / Agent 四套 prompt
│   ├── api_runner.py    接口执行：8 类断言、变量、并发
│   ├── ui_resolver.py   元素定位：选择器 → 语义打分 → 模型裁决
│   ├── ui_runner.py     Playwright 执行 + 截图 + 自愈
│   ├── ui_agent.py      探索式 Agent（目标驱动，最多 8 步）
│   ├── attribution.py   失败三分类归因
│   ├── checker.py       生成后自检
│   ├── data_bind.py     测试数据绑定（负向用例不注入）
│   ├── setup.py         前置条件落地（"已登录"→ 真的先登录）
│   ├── exporter.py      Excel / Markdown
│   ├── codegen.py       pytest / Playwright 脚本
│   ├── reports.py       单文件 HTML 报告
│   └── store.py         run 落库 / 趋势 / 人工反馈
├── static/
│   ├── index.html       前端单页（三工作流 + 结果看板）
│   └── demo/shop.html   演示被测页面
├── tests/
│   ├── api_smoke.py     接口引擎冒烟（不依赖 LLM）
│   ├── ui_smoke.py      界面引擎冒烟（不依赖 LLM）
│   ├── e2e_generate.py  端到端（生成→执行→报告）
│   └── ui_drive.py      真实浏览器驱动前端全流程
└── docs/诊断与重构方案.md
```

---

## 4. 核心设计（面试可讲的部分）

### 4.1 一份用例，双读者

```json
{
  "manual_steps": ["1. 提交 demo/demo123"],        // 人读
  "expected_text": "200 且返回 data.token",         // 人读
  "request": {"method": "POST", "path": "/api/demo/login", "body": {...}},  // 机读
  "assertions": [{"type": "status", "op": "eq", "value": 200}],             // 机读
  "extract": {"token": "$.data.token"}              // 用例间传递
}
```

界面用例同构，机读部分是 `ui_steps`，`target` 写**语义描述**而不是选择器。

### 4.2 语义定位三层

1. 用例自带 selector → 直接用；
2. 本地打分：把"用户名输入框"规整成"用户名"，和页面 label/placeholder/可见文字比对，精确命中毫秒级返回；
3. 匹配不到或存在歧义（如"购物车"可能匹配"加入购物车"）→ 把可交互元素快照（带 id）交给模型选，返回 id。

这样既能抗页面改版，又不至于每步都调模型（成本/时延可控）。

### 4.3 失败归因

| 标签 | 判据 | 动作 |
|---|---|---|
| 环境问题 | 连接失败/超时/DNS/5xx 网关 | 查服务与网络 |
| 用例问题 | 401/403、控件找不到、断言字段不存在 | 改用例，别提单 |
| 疑似缺陷 | 业务 5xx、功能未生效、超时 | 提单，附请求与截图 |
| 待确认 | 契约/文案不一致 | 人工裁决 |

### 4.4 生成后自检（执行前的闸门）

- 接口：缺断言、JSONPath 不规范、引用了未提供的 `{{var}}`、标题重复；
- 界面：没有 `expect_*`、断言文案不在页面文案里（大概率是编的）、控件在快照里找不到。

自检是**确定性规则**，零 token、可解释——不是给模型自己打分。

---

## 5. 三分钟演示脚本

1. 接口测试 → 「填入示例」→ 生成（约 60-90s，6 条）→ 看设计思路与自检结果；
2. 全选执行 → 看通过率 + 失败归因（故意有 1-2 条用例设计错误被标出来）；
3. 打开 HTML 报告 → 断言明细 / 归因 / 响应片段；
4. 导出 Excel（手工用例格式）+ pytest（可直接跑）；
5. 界面测试 → URL 填 `/demo/shop` → 生成 4 条 → 执行 → 看截图时间轴与自愈标记；
6. Agent 探索 → 目标"用 demo/demo123 登录并确认欢迎语" → 看模型逐步决策轨迹；
7. 执行历史 → 通过率趋势。

---

## 6. 测试

```powershell
# 引擎冒烟（不花 token，秒级）
python tests/api_smoke.py     # 6/6
python tests/ui_smoke.py      # 3/3

# 端到端（会调模型，2-4 分钟）
python tests/e2e_generate.py
```

---

## 7. 已知边界（诚实声明）

- 界面引擎目前覆盖 Web；canvas / 强视觉校验未做（路线图里有视觉回归）；
- 探索式 Agent 的成本高于编译式执行，默认只作为"没有用例时先摸一遍"的补充；
- 报告与 run 存 SQLite，没有多用户/权限，定位是本地工具 + 演示；
- 模型输出仍有概率出现"编造控件/编造文案"，v2 的处理是**自检提前标红 + 归因区分责任**，而不是假装 100% 正确。

---

## 8. 路线图

- **P1**：API 造数 → UI 验证的混合场景；flaky 检测（同用例跑 N 次比对结果）；金标评测接入 CI。
- **P2**：MCP server 化（让 Claude Code / Cursor 直接调用）；视觉回归基线；Modbus/CAN 协议适配。

