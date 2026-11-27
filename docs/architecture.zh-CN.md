# 架构说明

本文将 nanobot 的运行行为对应到源码文件。排查内部问题、审查 PR、添加模型服务商、渠道或工具，以及追踪用户可见行为时，可以从这里查找入口。

如果想先了解产品层面的整体结构，请阅读[核心概念](./concepts.zh-CN.md)。

## 核心流程

```mermaid
flowchart LR
    Channel["渠道<br/>CLI、WebUI、聊天应用"] --> Bus["消息总线<br/>InboundMessage"]
    Bus --> Loop["AgentLoop<br/>会话、工作区、上下文"]
    Loop --> Runner["AgentRunner<br/>模型与工具循环"]
    Runner --> Provider["模型服务商<br/>LLM 后端"]
    Provider --> Runner
    Runner --> Tools["工具<br/>文件、Shell、网页、MCP、cron"]
    Tools --> Runner
    Runner --> Loop
    Loop --> Outbound["消息总线<br/>OutboundMessage"]
    Outbound --> Channel

    Loop -. 读写 .-> State["会话、记忆<br/>钩子、技能、模板"]
```

主要文件：

| 领域 | 文件 |
|---|---|
| 消息事件与队列 | `nanobot/bus/events.py`、`nanobot/bus/queue.py` |
| 单轮对话编排 | `nanobot/agent/loop.py` |
| 模型与工具调用循环 | `nanobot/agent/runner.py` |
| 上下文构建 | `nanobot/agent/context.py` |
| 会话存储与压缩 | `nanobot/session/manager.py` |
| 长期记忆与 Dream | `nanobot/agent/memory.py` |

## AgentLoop 与 AgentRunner 的分工

`AgentLoop` 负责面向渠道的一轮对话：

- 接收传入消息；
- 确定实际使用的会话和工作区范围；
- 构建上下文；
- 接入钩子、进度回报和渠道元数据；
- 发布传出消息。

`AgentRunner` 负责面向模型的运行循环：

- 向选定的模型服务商发送消息；
- 处理流式增量内容和推理块；
- 执行工具调用；
- 将工具结果送回模型；
- 在生成最终回答或达到运行限制时停止。

MCP 连接是由应用持有的基础设施。应用的组装入口创建 `MCPProvider`，与 `AgentLoop` 共享其 `ToolRegistry`，在使用前等待 `connect()` 完成，并保证关闭时调用 `aclose()`；`AgentLoop` 不管理这段生命周期。因此，`AgentLoop.from_config()` 要求调用者提供自己持有的 `ToolRegistry`；使用 MCP 的调用者还需将其与应用持有的 `MCPProvider` 共享。

排查问题时要区分这两个职责。如果问题涉及渠道路由、会话键、工作区选择或传出消息投递，从 `agent/loop.py` 开始；如果涉及模型请求、工具调用、流式输出或迭代上限，从 `agent/runner.py` 开始。

当工具迭代达到终止上限后，下一轮普通对话会收到一条简短的运行上下文提示：遵循当前请求，仅在用户要求时继续未完成的工作。`session/turn_continuation.py` 负责这条达到预算上限后的提示；排队中的 Goal 续跑不属于终止停止。该提示随输入一同保存，以便稳定重放模型历史，但不会出现在展示历史中。工具调用和结果会保留。新建或分叉的历史不会继承待处理提示。这只是对模型的引导，不会禁止工具执行，也不能解决 sudo 身份验证问题。

## 上下文预算

如果读取文件使请求超出上下文预算，Runner 会先总结模型已收到的历史。若新的文件结果仍然放不下，它只把必要的、模型尚未读取的文本结果替换为预算错误，提示模型缩小读取范围。这个错误会按原样保存供后续重放；下一轮不会重新放回过大的结果。源文件、已接受的历史、工具调用 ID 和工具 schema 均保持不变。此恢复机制不会绕过预算上限，也不会把 `read_file` 结果转存到更多文件中。

## 模型服务商

服务商元数据集中在 `nanobot/providers/registry.py`；配置字段位于 `nanobot/config/schema.py`。

选择服务商时会使用：

- 显式设置的 `agents.defaults.provider` 或模型预设中的服务商；
- 服务商注册信息中的关键词；
- API 密钥前缀和 API 基础 URL 提示；
- 配置了 `apiBase` 时的本地服务商回退；
- 能为多种模型系列提供路由的网关服务商回退。

服务商实现位于 `nanobot/providers/`。大多数云端服务商使用兼容 OpenAI 的实现；Anthropic、Azure OpenAI、AWS Bedrock、OpenAI Codex 和 GitHub Copilot 则有专门路径。

Responses API 路径共用 `nanobot/providers/openai_responses/backend.py`。该后端构建协议输入，发送 SDK 或 HTTP/SSE 请求，管理 WebSocket 会话，并推进重放与压缩状态。SDK、SSE 和 WebSocket 事件使用 `openai_responses/parsing.py` 中的同一个解析器。

服务商适配器提供认证方式、端点与模型规则、支持的请求字段、托管工具和错误映射。Codex 通过其 beta 请求头启用 WebSocket；其他适配器继续使用各自现有的 HTTP 传输方式。仅有协议兼容性不会自动启用 WebSocket 或持久续接。OpenAI 的 `extraBody.store` 覆盖项控制服务端存储；基于 response ID 的自动续接目前使用活动中的 WebSocket 连接。完整重放状态仍保存在本地，并限定于对应服务商端点和模型。

相关文档：

- [`providers.md`](./providers.md)：实际配置方法；
- [`configuration.md#providers`](./configuration.md#providers)：精确的服务商配置参考。

## 渠道

渠道将外部平台的消息转换为 `InboundMessage` 事件，并将 `OutboundMessage` 事件发回对应平台。

主要文件：

| 领域 | 文件 |
|---|---|
| 渠道基础契约 | `nanobot/channels/base.py` |
| 渠道包 | `nanobot/channels/<channel>/` |
| 发现与生命周期 | `nanobot/channels/manager.py` |
| WebSocket/WebUI 渠道 | `nanobot/channels/websocket/` |

系统通过扫描 `nanobot/channels/` 下各自独立的包来发现渠道。添加渠道时，应按照[渠道包指南](./channel-package-guide.md)贡献一个独立包。

## WebUI 与网关

`nanobot gateway` 会启动：

- 已启用的聊天渠道；
- 已配置的 WebSocket 渠道；
- 按工作区划分的 cron 服务；
- Dream 和 heartbeat 等系统任务；
- 位于 `gateway.port` 的健康检查端点。

打包后的 WebUI 由 WebSocket 渠道提供，而不是由健康检查端点提供：

| 服务 | 默认地址 |
|---|---|
| 健康检查端点 | `http://127.0.0.1:18790/health` |
| WebUI/WebSocket | `http://127.0.0.1:8765` |

WebUI 源码位于 `webui/`。生产构建写入 `nanobot/web/dist/`，并打包进 wheel。

相关文档：

- [`webui.md`](./webui.md)：WebUI 使用指南；
- [`../webui/README.md`](../webui/README.md)：前端源码开发；
- [`websocket.md`](./websocket.md)：协议详情。

## 工具

工具从 `nanobot/agent/tools/` 和插件入口点中发现。

重要文件：

| 工具领域 | 文件 |
|---|---|
| 工具基类与 schema | `nanobot/agent/tools/base.py`、`nanobot/agent/tools/schema.py` |
| 发现机制 | `nanobot/agent/tools/registry.py` |
| Shell 执行 | `nanobot/agent/tools/shell.py` |
| 文件系统工具 | `nanobot/agent/tools/filesystem.py` |
| 网页搜索与抓取 | `nanobot/agent/tools/web.py` |
| MCP 工具 | `nanobot/agent/tools/mcp.py` |
| Cron | `nanobot/agent/tools/cron.py`、`nanobot/cron/` |
| 图像生成 | `nanobot/agent/tools/image_generation.py` |
| 运行时自检 | `nanobot/agent/tools/self.py` |

工具行为属于模型契约的一部分。除非有意修改，否则应保持用户可见的工具名称、schema 和错误消息稳定。

执行工具前，系统会按 JSON Schema 验证参数，且不会进行类型转换。如果 JSON 类型与 schema 不符，数字字符串或序列化的嵌套对象、数组都会被拒绝；可操作的工具错误可让模型修正调用。MCP 验证使用服务端原始输入 schema，与面向模型服务商的适配互相独立。验证默认使用 draft 2020-12，遵循受支持的显式方言，但不会获取外部引用。历史中的原始工具调用参数不会改变。JSON Schema 的整数包含 `2.0` 这样的数值；内置工具会在需要索引时把通过验证的值转换为 Python 整数。

## 配置与路径

配置 schema 位于 `nanobot/config/schema.py`；读取和保存配置的逻辑位于 `nanobot/config/loader.py`；运行时路径辅助函数位于 `nanobot/config/paths.py`。

默认位置：

| 内容 | 默认路径 |
|---|---|
| 配置 | `~/.nanobot/config.json` |
| 工作区 | `~/.nanobot/workspace/` |
| 会话 | `<config-dir>/sessions/<workspace-id>/sessions.sqlite3`（默认位于 `~/.nanobot/sessions/...`） |
| 记忆 | `<workspace>/memory/` |
| Cron 存储 | `<workspace>/cron/jobs.json` |
| WebUI、媒体和日志运行数据 | 配置目录下的 `webui/`、`media/`、`logs/` 等子目录 |

配置 schema 同时接受 camelCase 和 snake_case 键，但保存时使用 camelCase 别名。

### 智能体持有的状态与实际项目上下文

运行时代码会区分配置中的智能体工作区和会话范围所携带的实际项目工作区。两者通常指向同一路径，但 WebUI 聊天可以选择另一个项目：

| 事项 | 路径归属 |
|---|---|
| 会话命名空间、`SOUL.md`、`USER.md`、记忆和自定义技能 | 配置中的智能体工作区 |
| 项目 `AGENTS.md`、工具相对路径和 Shell 工作目录 | 实际项目工作区 |
| 工作区访问模式和项目元数据 | 会话工作区范围 |

`ContextBuilder` 将项目指令与智能体持有的资料和记忆组合起来。文件系统工具和搜索工具通常以项目目录为边界；它们仅获得针对内置技能、智能体技能和确切智能体历史文件的特定只读能力。跨根目录能力应保持只读且明确，不应将整个智能体工作区视作允许访问的根目录。

## 记忆与会话

会话历史用于近期对话重放；记忆是工作区中更长期的状态。

`nanobot/session/history.py` 为 `search_sessions` 和 `read_session` 读取完整的持久化模型历史，包括摘要 checkpoint 之前的消息。工具结果包含公开的用户和助手文本，以及指向原始会话消息的索引。展示用记录与这些消息分开存放在同一个 SQLite 数据库中；它们不会进入模型上下文或会话工具的历史。

`SessionState` 持有两类逻辑历史。`history_entries` 保存与传输方式无关的输入、已完成的回答和推理片段、活动记录、历史文件差异、响应来源，以及完成统计与结果；`history_turns` 和 `history_heads` 提供有界分页、修订记录和侧边栏视图。WebUI 在由状态持有者管理的读取快照中，把这些记录转换为现有的对话记录协议。增量帧只是临时数据。一轮对话进行期间就可能提交记录；系统不会在模型请求或网络投递期间一直持有一个事务。

每次追加都携带执行准入前确定的 generation；内部轮次向其他聊天报告时，也会携带展示目标。如果会话已不存在或已被替换，追加会被拒绝，而不会创建新行。删除或重置会级联处理两类逻辑历史；分叉会在同一个 SQLite 事务中复制规范历史和展示历史的前缀。将来若要原地替换历史，也应使用同一状态持有者的事务，而不是文件日志或重放缓存写入。

`nanobot/webui/history.py` 识别旧版 `<stem>.jsonl` 文件和 `<stem>.segments/` 目录中带编号的 JSONL 文件，并在恢复或传输准入前通过 `SessionState` 导入。已记录的聊天身份决定目标会话；没有记录身份的历史必须能明确对应唯一一个现存规范会话。只含展示记录且带有身份的历史会导入起始工作区命名空间。若历史恰好属于另一个命名空间，则会延后交由该命名空间处理；出现重复归属或格式错误的记录时，启动会失败。

`SqliteSessionStore.migrate_history()` 在一个事务中提交导入的记录和完成标记。`storage_meta` 中按会话保存的归属凭据在删除会话后仍保留，因此其他命名空间无法重新导入未修改的旧版备份，从而恢复已删除的聊天。

| 存储内容 | 文件区域 |
|---|---|
| SQLite 对话状态 | `<config-dir>/sessions/<workspace-id>/sessions.sqlite3` |
| 长期记忆 | `<workspace>/memory/MEMORY.md` |
| 用于整理记忆的历史摘要 | `<workspace>/memory/history.jsonl` |
| 初始身份文件 | `<workspace>/SOUL.md`、`<workspace>/USER.md`，以及 `nanobot/templates/` 下的模板 |

Dream 的核心实现在 `nanobot/agent/memory.py`，启用时由运行时调度。

## 安全边界

对安全敏感的代码路径包括：

| 边界 | 文件 |
|---|---|
| 工作区范围 | `nanobot/security/workspace_access.py`、`nanobot/security/workspace_policy.py` |
| Shell 沙箱 | `nanobot/agent/tools/shell.py` |
| SSRF 与网络检查 | `nanobot/security/network.py`、`nanobot/agent/tools/web.py` |
| PTH 防护与 CLI 启动安全 | `nanobot/security/` 和 CLI 入口 |
| 渠道访问控制 | `nanobot/channels/*.py` 中的渠道配置 |

修改工具、渠道、文件访问、WebUI 工作区行为或网页抓取时，应将安全约束视为功能行为的一部分；如果用户可见的边界发生变化，也要更新文档。

## 扩展点

| 扩展类型 | 方法 |
|---|---|
| 模型服务商 | 在 `providers/registry.py` 添加 `ProviderSpec`，在 `config/schema.py` 添加 schema 字段；只有通用后端不够用时才另写实现 |
| 渠道 | 导出 `ChannelPlugin` 描述符，把运行时和可选的设置界面放在一个包内，并遵循[渠道包指南](./channel-package-guide.md) |
| 工具 | 在 `agent/tools/` 下实现工具，或通过插件入口点暴露工具 |
| Agent Plugin | 在 `<workspace>/plugins/` 下添加 v1 包，并从 Apps 启用 |
| MCP | 配置 `tools.mcpServers`，或将服务打包进 Agent Plugin |
| Skill | 在 `<workspace>/skills/` 添加工作区技能，将其打包进 Agent Plugin，或在 `nanobot/skills/` 添加内置技能 |
| CLI App | 将其加入 CLI Apps 目录；安装器负责可执行文件的生命周期，并写入仅包含技能的 Agent Plugin |

优先沿用现有的注册与发现机制，避免另建临时接线逻辑。

## 测试与验证

常用检查：

```bash
pytest tests/test_openai_api.py::test_function -v
ruff check nanobot/
cd webui && bun run test
cd webui && bun run build
```

根据修改范围选择测试：

| 修改内容 | 最小的有效验证 |
|---|---|
| 服务商行为 | 服务商单元测试或模拟 API 路径；条件允许时用安全配置运行 `nanobot agent -m "Hello!"` |
| 渠道行为 | 渠道测试，以及 `nanobot gateway` 启动路径 |
| WebUI 行为 | WebUI 测试和构建；路由、设置或聊天修改还应通过网关做浏览器级验证 |
| 工具行为 | 工具单元测试；如果 schema 或面向模型的行为变化，还需验证智能体运行路径 |
| 文档 | 检查链接、对照 CLI/schema 核对命令，并运行 `git diff --check` |

对于用户可见的流程，最好至少通过用户实际使用的公开入口验证一次，例如 CLI 命令、HTTP 端点、WebSocket/WebUI、聊天渠道或打包后的导入路径。
