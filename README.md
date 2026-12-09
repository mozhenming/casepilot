# CasePilot · AI 接口测试工具

> 输入接口信息 → AI 生成测试用例（等价类/边界值/异常/断言 + 设计思路）→ 批量执行 → 测试报告。
> 与 Postman 的区别：Postman 是手动调试工具，CasePilot 是 **AI 生成用例 + 自动化执行 + 报告**的测试应用。

## 核心链路

```
导入接口（URL/cURL/文本）
  → AI 生成用例（等价类 / 边界值 / 异常 / 安全，每条带 rationale 设计思路）
  → 批量执行（requests 真发请求、真断言）
  → 测试报告（通过率 / 失败明细）
```

## 六大亮点

| # | 功能 | 说明 |
|---|---|---|
| ① | Excel 导出 | 用例集一键导出 .xlsx（openpyxl） |
| ② | 历史续写 | SQLite 用例库，选历史用例「接着编写」 |
| ③ | 风格学习 | 从历史用例抽命名/断言偏好注入生成 |
| ④ | 资料上传 | 需求/接口文档进上下文，生成贴业务的用例 |
| ⑤ | 思路可视化 | 每条用例带 rationale（为什么这么设计） |
| ⑥ | 用例自检 | 覆盖率 4 维度检查 + 补漏建议 |

## 快速开始

```bash
# 依赖：Python 3.10+，pip install fastapi uvicorn requests openpyxl
cp .env.example .env.local   # 填 OPENAI_COMPATIBLE_API_KEY（MiMo/GLM/DeepSeek 等 openai-compatible 即可）
python -m uvicorn app.main:app --port 8600
# 打开 http://127.0.0.1:8600
```

自带 demo 接口 `GET /api/ping?msg=hi`（演示/自测不依赖外网）。

## API

| 接口 | 说明 |
|---|---|
| `POST /api/generate` | AI 生成用例（api_info / refs / extend_ids / case_count） |
| `POST /api/run` | 批量执行（cases / base_url） |
| `POST /api/check` | 用例自检（覆盖率 4 维度） |
| `GET /api/history` | 历史用例列表 |
| `POST /api/export` | 导出 Excel |
| `POST /api/upload_refs` | 上传参考资料（txt/md） |

## 质量体系

- 金标 20 题评测（`tests/golden_eval.py`）：5 类接口场景（CRUD/边界/流程/安全/契约）× 4 质量要点，Llm-as-judge 评分
- 结构校验：断言具体 / rationale 完整 / 设计思路存在

## 密钥安全

`.env.local` 在 .gitignore 中，密钥不进 git。
