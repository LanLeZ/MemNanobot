# 核心概念

本文用直白的语言说明 nanobot 的主要组成部分如何协作，帮助你理解模型、工作区、记忆和自动化的配置。

如果想了解源码结构和贡献开发，请阅读[架构说明](./architecture.zh-CN.md)。

## 主要组成部分

```mermaid
flowchart LR
    U["WebUI / 终端 / 聊天应用"] --> G["Gateway 网关"]
    G --> A["Agent 智能体"]
    A --> P["模型服务商"]
    A --> T["工具：文件、Shell、网页、MCP"]
    A --> M["工作区与记忆"]
```

| 部分 | 作用 |
|---|---|
| 智能体 | 读取你的消息和对话上下文，在需要时调用已启用的工具，并生成回复 |
| 模型服务商 | 提供 AI 模型的云端或本地服务，例如 OpenRouter、Anthropic、OpenAI、Bedrock、Ollama、vLLM 等 |
| 渠道 | 与 nanobot 对话的入口，包括 WebUI、终端（CLI/TUI）、Telegram、Discord、Slack、飞书、微信、Email、Mattermost、Linear 等 |
| 工具 | 智能体可使用的能力，例如文件操作、Shell 命令、网页搜索、MCP 服务、图像生成、自动化和子智能体 |
| 记忆 | 保存的对话历史和长期工作区笔记，用于在后续对话中延续上下文 |
| 网关 | 在后台运行 WebUI、聊天应用接入和自动化任务的服务 |

发送一条测试消息可以运行 `nanobot agent -m "Hello!"`。日常使用 WebUI、聊天应用或定时任务时，nanobot 会在后台运行网关。

## 配置与工作区

默认情况下，相关文件都位于 `~/.nanobot/`：

| 路径 | 保存的内容 |
|---|---|
| `~/.nanobot/config.json` | 模型服务商、模型预设、渠道、工具和安全选项等设置 |
| `~/.nanobot/workspace/` | 智能体的持久状态，包括长期记忆、技能、`HEARTBEAT.md`、自动化任务和生成的文件 |
| `~/.nanobot/sessions/` | 已保存的对话历史，与工作区分开存放 |

**配置文件**决定 nanobot 可以使用哪些能力；**工作区**保存智能体的持久状态。你可以通过 `--config` 和 `--workspace`（或 `--home`）为命令指定其他配置或工作区，详见[多个实例](./multiple-instances.md)。

### 智能体工作区与项目工作区

配置中指定的工作区是**智能体工作区**。在 WebUI 中，你还可以为某个话题选择另一个**项目工作区**，例如代码仓库；这不会改变智能体的身份或记忆。

| 内容 | 来源 |
|---|---|
| 项目指令（`AGENTS.md`） | 选中的项目目录 |
| 智能体个性和用户资料（`SOUL.md`、`USER.md`） | 智能体工作区 |
| 长期记忆和自定义技能（`memory/`、`skills/`） | 智能体工作区 |
| 相对文件路径和 Shell 命令 | 选中的项目目录 |

如果没有另选项目，这两个工作区就是同一个目录。选择项目只会改变该话题中智能体处理文件的位置，不会创建新的智能体或独立记忆。

## 使用入口：CLI、WebUI 与网关

| 入口 | 命令 | 适用场景 |
|---|---|---|
| 单次 CLI 调用 | `nanobot agent -m "..."` | 快速检查、脚本和故障排查 |
| 交互式 CLI / TUI | `nanobot`（或 `nanobot agent`） | 在终端中使用有会话历史的聊天 |
| WebUI | `nanobot webui` | 日常浏览器工作台；会自动启动网关 |
| 网关 | `nanobot gateway` | 无图形界面的服务器、聊天应用和后台自动化 |

WebUI 默认使用端口 `8765`（`http://127.0.0.1:8765`）。网关健康检查默认使用端口 `18790`（`http://127.0.0.1:18790/health`）。

## 模型服务商与模型预设

在 **Settings → Models** 中配置模型服务商和模型，然后在聊天输入框中选择预设。

**模型预设**由一个服务商和一个模型 ID（以及可选设置）组成。在每个预设中明确指定服务商，最容易避免配置错误。使用 OAuth 的服务商（例如 OpenAI Codex、xAI Grok 和 GitHub Copilot）要求先登录，再在预设中选择对应服务商。

<details>
<summary>手动配置示例</summary>

```json
{
  "modelPresets": {
    "primary": {
      "provider": "openrouter",
      "model": "anthropic/claude-opus-4.5"
    }
  },
  "agents": {
    "defaults": {
      "modelPreset": "primary"
    }
  }
}
```

</details>

具体配置可参考[模型服务商与模型](./providers.md)和[模型服务商配置指南](./provider-cookbook.md)。

## 会话、记忆与 Dream

nanobot 将短期对话历史与长期记忆分开保存：

- **会话**保存每段对话的消息。默认情况下，WebUI 中的每个话题和聊天应用中的每个线程都有自己的会话。
- **长期记忆**位于智能体工作区，包括 `SOUL.md`、`USER.md`、`memory/MEMORY.md`，以及可选的 `memory/wiki/` 页面。
- **Dream** 是定期运行的后台任务。它检查已总结的对话，并更新长期记忆，使重要偏好和事实能够跨话题使用。

如何查看、修改或恢复记忆，请参阅[记忆说明](./memory.md)。

## 应用、插件与技能

你可以在 WebUI 的 **Apps** 和 **Skills** 页面扩展 nanobot：

| 概念 | 作用 |
|---|---|
| Agent Plugin | 可安装的扩展包，包含技能、MCP 服务或两者 |
| Skill | 可重复使用的指令，在相关任务中加载，或通过 `$skill-name` 调用 |
| MCP server | 通过 Model Context Protocol 向智能体提供外部工具的服务 |
| CLI App | 在 **Apps** 中管理的本地命令行工具适配器 |

管理方法见 [WebUI 应用](./webui.md#apps)和[技能](./webui.md#skills)。

## 工具与安全

nanobot 内置文件、Shell、网页搜索和抓取、图像生成、自动化以及子智能体工具，还可以使用通过 **Apps** 添加的工具。

- 在 WebUI 中使用 **Restricted** 模式，可以将文件和 Shell 操作限制在选中的工作区内。
- 对聊天应用使用配对机制或 `allowFrom` 允许名单，只让获准的用户与你的机器人对话。
- 更严格的限制、沙箱和网络规则见[配置：安全](./configuration.md#security)。

## 子智能体

nanobot 可以将复杂请求的一部分交给子智能体，同时仍负责给出最终回答。在同一段对话中，你可以询问进度、发送后续指令、等待结果或取消某个子任务。

- 后台子任务会向发起它的对话报告结果。
- `/stop` 会停止当前会话及其子智能体，不影响其他会话；它不会撤销已经完成的文件修改。
- 子智能体属于其父对话：删除该对话会停止并移除这些子智能体；分叉对话不会复制它们。
- 如果网关在子任务运行期间重启，未完成的子任务会标记为中断，并保存已有的部分结果；若想继续，需要让 nanobot 启动新任务。
- WebUI 临时聊天中不能使用子智能体。

如何在 WebUI 中查看子任务，见[委派工作](./webui.md#delegated-work)。

## 自动化与后台任务

网关运行时，nanobot 可以通过以下三种方式自行工作：

- **定时自动化：**按你指定的时间或周期运行任务，并在同一聊天中回复。
- **本地触发器：**使用 `/trigger <name>` 创建，使本地脚本或 webhook 能通过 `nanobot trigger <id> "<message>"` 唤醒该聊天中的 nanobot。
- **Heartbeat：**由 `<workspace>/HEARTBEAT.md` 驱动的定期静默检查，仅在有需要关注的事项时发送消息。

完整说明见[自动化](./automations.md)。

## 接下来读什么

| 需求 | 文档 |
|---|---|
| 首次安装并运行 | [安装与快速开始](./quick-start.md) |
| 浏览器工作台 | [WebUI](./webui.md) |
| 配置模型服务商和模型 | [模型服务商与模型](./providers.md) |
| 配置聊天应用 | [聊天应用](./chat-apps.md) |
| 完整配置参考 | [配置](./configuration.md) |
| 排查运行问题 | [故障排查](./troubleshooting.md) |
