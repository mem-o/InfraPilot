# MAS 模型协议（T10）

范围：DeepSeek 原生 Chat Completions 工具协议及共享数据契约。不执行工具、不写业务库、不提供角色提示词或编排循环。默认模型仍由现有 `DeepSeekConfig` / `DEEPSEEK_MODEL` 配置决定；本次没有更换模型。

## 接口

- `DeepSeekClient.complete(messages, *, json_output=False, max_tokens=None) -> dict`：保留旧文本接口，返回 `content/model/usage`；只接受完整、非空文本响应。
- `DeepSeekClient.complete_tools(messages, tools, *, max_tokens=2048) -> dict`：返回 `content/tool_calls/usage/model/raw_message/request_id`。`request_id` 取响应 `id`，缺失时为 `None`；旧接口的返回字段未扩展。
- `AgentModel.reply(role, messages, tools) -> ModelReply`：可注入脚本模型的结构化 Protocol。
- `DeepSeekAgentModel(client, *, max_tokens=2048)`：原生协议适配器。验证 role 标识（leader/reasoning/sql/analysis/visualization/document），保持传入消息和工具定义。角色启用、权限及系统提示由后续编排代码负责。

共享契约位于 `services.mas.contracts`：

| 契约 | 字段 |
| --- | --- |
| ToolCall | id、name、arguments（解析后的 dict） |
| ToolResult | ok、data（默认 None）、artifacts（独立默认列表）、error（默认 None） |
| ModelReply | content（str 或 None）、tool_calls、usage、model、raw_message |
| StepProposal | title、member、tool_name、arguments、expected_result、rationale_summary、next_action |
| StepReview | accepted、confidence、feedback |

`StepProposal.from_dict` / `StepReview.from_dict` 要求字段恰好匹配契约，拒绝遗漏或未知字段。next_action 为 continue/final_answer/ask_user。confidence 必须是 0～1 的有限数；布尔值不能替代数值。`StepReview.approved` 仅表示 `accepted is True` 且 `confidence >= 0.8`。它不是授权：实际执行必须再通过代码侧角色权限、参数、来源和业务约束检查。

## 原生往返与消息保存

请求为非流式、非思考模式（`thinking.type=disabled`），使用正式 `/chat/completions`；不启用 Beta strict。content=null、文本加工具调用、多个 function 调用均可处理。只有 finish_reason=tool_calls 且至少有一个有效调用，或 finish_reason=stop 且有非空文本、没有工具调用，才接受响应。length、过滤、资源中断和矛盾的响应都安全失败，不执行部分调用。

必须将 `reply.raw_message` 原样追加到该角色消息历史，然后追加每个调用的结果消息：

```python
messages.append(reply.raw_message)
for call in reply.tool_calls:
    result = registry.invoke(role, call, context)
    messages.append({
        "role": "tool",
        "tool_call_id": call.id,
        "content": json.dumps(dataclasses.asdict(result), ensure_ascii=False),
    })
```

此片段只说明消息配对，执行计数、取消和权限由后续编排实现。不能用解析后的 ToolCall 重建 assistant 消息；原始 content/null、arguments 的 JSON 文本、调用顺序及其他响应字段均保留。工具结果可按不同顺序返回，但每个 tool_call_id 必须对应一个尚待处理的真实历史调用。遗漏、未知、重复或在全部结果返回前插入普通消息均在 HTTP 前拒绝。历史中调用 ID 不得复用。客户端不会制造模型未发出的调用，也不提供批准业务写入的工具。

## 本地 schema 检查

`validate_schema(schema)` 与 `validate_arguments(schema, arguments)` 供工具注册/执行复用；`parse_tool_arguments(text, schema)` 严格解析模型 JSON 文本。失败抛出固定、安全的 ToolValidationError（ValueError）。传输层转成固定 DeepSeekError。错误不拼接参数、响应正文、URL 或密钥。

支持的 JSON Schema 子集：

- type：object、array、string、integer、number、boolean、null，及 type 列表联合
- object：properties、required、additionalProperties（布尔或 schema）
- array：items、minItems、maxItems
- string：minLength、maxLength
- number/integer：minimum、maximum、exclusiveMinimum、exclusiveMaximum
- enum、const、anyOf、oneOf
- title、description、default、examples 为注释；default 不填充参数

不支持的关键字一律拒绝，包括 `$ref`、pattern、format。required 字段必须在 properties 中声明。为减少猜测参数，注册工具宜使用 `additionalProperties: false`。省略 parameters 的函数只接受空对象。重复 JSON 键、NaN/Infinity、非对象 arguments、非字符串 JSON 字段、元组等 Python 专属值、过深 JSON 都拒绝。JSON 数字 0/1 与布尔值区分；integer 允许数学上为整数的 JSON 数字。

保护上限：原生请求 max_tokens=1～2048；每次响应最多20个调用；工具定义最多128个、名称为1～128个字母/数字/下划线/横线；调用 ID 非空且最多256字符；参数/schema 最多64 KiB；JSON 嵌套最多16层；整个请求最多1 MiB、响应最多4 MiB。工程级跨角色/重试/恢复计数由后续编排处理。客户端没有自动重试，429/超时由调用者决定下一步，不能无条件重放。

## 累计真实联调预算（显式启用）

日常旧功能默认不启用联调账本。验收脚本必须为整个批次选择同一个独立、持久化文件，并把同一个预算注入所有客户端（包含连接测试）。不得按会话或进程建立新文件来刷新预算；不要使用业务库或临时目录作为账本。

```python
budget = LiveAcceptanceBudget(persistent_budget_path, max_http_calls=40, max_tokens=2048)
client = DeepSeekClient(config, request_budget=budget)
client.test_connection()  # 与 complete / complete_tools 共用累计额度
```

账本用独立 SQLite 事务，在每次发送前先持久化预留1次 HTTP 请求。429、超时、格式错误响应、进程在发送边界退出均保留已预留次数，宁可多计不漏计。配置/消息在发送前校验失败不消耗次数。重开进程保留 used 和既有上限，改变既有上限失败；并发预留不会超额。账本无法读取/保存或耗尽时，HTTP 不发送。单次最多2048输出 token，整个账本最多40次；较小批次可设置更小上限。账本只保存上限和已用次数，不保存密钥或请求正文。验收日志的 request_id/usage 来自 `complete_tools` 响应，失败也应如实记录。更高层若安排人工重试，仍需遵守设计每个失败请求最多2次重试并继续使用该账本。

## 验证与边界

最初冻结点离线验证：30个 `test_mas_model_client` 测试、11个未修改的 `test_deepseek_client` 测试、8个 `test_ai_analysis` 测试全部通过；`test_ai_integration` 3个测试中2个通过、1个因缺 Tk display 跳过。30个新测试覆盖真实协议消息形状、多调用配对、本地校验、截断、429/超时、有限资源、预算并发与独立进程重开。

全量回归曾在新增测试数为19时运行：291个测试，11个缺 Tk display 错误，1个现有跳过。日志完整保存，不将缺显示环境算成通过。后续独立审查又补4个回归测试并修复历史调用ID复用和指数数值溢出。最终34个模型协议测试＋11个旧客户端＋8个AI分析测试全部通过。协调者最终全量运行306个测试：294通过、11个既有无DISPLAY错误、1个原有跳过，exit 1；全套不是绿色。详见 t10-coordinator-final-full.log 与 t10-coordinator-final-results.json。

本次没有读取 API 密钥，没有发送真实 API 请求。live_api 保持待验收，模型账户可用性、真实工具往返、request_id/usage 均未真实验证。单次原生协议实现不等于三角色协作或完整 MAS 验收通过。

证据：`docs/infra/evidence/t10-*.log`。官方协议核对（2026-10-14）：[Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/)、[Chat Completion](https://api-docs.deepseek.com/api/create-chat-completion)。官方文档说明原生 assistant/tool_call_id 往返、nullable content、多 function 调用及调用前验证模型 arguments；本实现遵守这些协议。没有因为文档示例而切换项目模型。
