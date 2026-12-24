# 模型接入最小脚手架（盐城 OPC 硬约束）

纯 Python 标准库，无需安装依赖；Python 3.9+ 即可（本机 3.13 已验证语法）。

## 它解决什么

赛事要求「至少一项核心功能通过开放盐城 OPC 社区平台调用模型」。本脚手架提供：

1. 一个 OpenAI 兼容网关客户端（`models` / `chat`），调用后自动生成**脱敏调用元数据日志** `logs/model_calls.jsonl`（不含正文、不含 Key），可作为复赛「成功调用记录」的原始素材，再自行整理成表格/截图。
2. 一个 0 模型调用的**确定性规则层**（数字/单位一致性、约定术语缺失检查），用于演示「模型负责语义、规则负责硬校验、人负责确认」的架构，也可作为评测脚本的起点。

## 使用步骤（Windows PowerShell）

```powershell
cd "本文件夹路径"
python opc_client.py selftest          # 1) 先验证本地规则层，不需要 Key

Copy-Item .env.example .env            # 2) 填 .env（网关地址/API Key/模型名）
# 也可不用 .env，直接在当前会话设置：
# $env:OPC_API_BASE="..."; $env:OPC_API_KEY="..."; $env:OPC_MODEL="..."

python opc_client.py models           # 3) 验证 Key 与网关，拉取可用模型
python opc_client.py chat --purpose "差异归纳" --user "把以下两版文档的变更点列成差异清单：..."
```

调用成功后查看 `logs/model_calls.jsonl`，每条包含：时间、用途、模型、HTTP 状态、耗时、token 用量、输入字符数；失败时记录错误类型且**不会**生成成功记录。

## 整理成复赛证据时的建议字段

| 字段 | 取值来源 |
|---|---|
| 调用时间 | 日志 `ts`（建议同时保留平台账单/用量页截图） |
| 模型与网关 | `model`、`OPC_API_BASE`（盐城专属 or 公共，需运营认可） |
| 用途 | `purpose`（如：差异归纳/术语对齐/韩文文案生成） |
| 结果与用量 | `http_status=200`、`total_tokens`、`latency_ms` |
| 对应测试样本 | 你自己的用例编号（如 CASE-001） |
| 脱敏说明 | 不含密钥、个人信息、真实商业秘密；样例为自制/授权数据 |

## 重要边界（避免违规或被认定造假）

- `selftest`、`rulecheck` 输出带 `model_called: false`，**不能**当作平台模型调用证据；只有 `chat`/`models` 对真实网关的成功响应与平台侧记录才算。
- 不要把真实 API Key、账号 Token、客户文档提交到公开仓库或比赛网盘；`.env` 加入忽略，比赛材料只放 `.env.example`。
- 调用失败（429/额度/网络）如实记录并按官方降级方案处理，不得用缓存或本地脚本冒充实时模型结果。
- 若盐城社区是独立网关/一体机，以运营提供的 `BASE_URL`、模型清单和 Token 券说明为准；必要时在赛事群确认「公共 opencsg.com 调用是否满足赛事平台要求」并保留答复截图。
- 本脚本是参赛队自研工具，不是 OpenCSG 官方 SDK；接口字段以官方文档与实际返回为准。

## 后续可扩展（按 scope 克制，不要提前做大）

- 把 `chat` 输出按「差异/术语/待确认」三段 JSON 结构化（用系统提示词约束 + 解析校验，解析失败转人工）。
- 用 `cases.jsonl` 批量回放，统计命中率并生成测试记录；评测集先 20–50 条，标注样本量。
- 增加导出 Markdown/CSV 清单，作为 Demo 可见产物。
