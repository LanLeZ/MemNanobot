# FlexA-Mem × nanobot：第一版 MVP 使用与验收说明

## 最新验收：MVP-1.1 无工具真实回答对照

已核对用户生成的 14 条 deepseek-flash 回答：无工具调用，1000 token 记忆预算内完成。六个可答题经逐条语义审阅，dense 为 5/6，hybrid 为 6/6；负例两边均正确拒答。健康检查题的 hybrid 自动字符串失败是可选补充缺失，不是主答案错误，原自动字段未改。P-004 已在隔离 reader 对照范围验证通过；P-002 的排序/片段改善有实际回答支持，但无关详情和跨话题合并仍待解决；P-003 维持已解决。详见 [真实回答验收报告](RETRIEVAL_REPORT_MVP1_1.md)。以下保留前期状态与记录，以本节为最新进度；不将本小样本结论推广为全面解决。

## 最新增量：MVP-1.1 检索读取改进

2026-11-27：P-003 候选/预算诊断已接入；P-002 已实现混合排序和中英文会话片段恢复，离线小样本证据覆盖从 5/6 到 6/6，真实效果仍待验收；P-004 的无工具回答评估入口已提供，尚未执行真实模型答案测试。详见 [读取改进与对照报告](RETRIEVAL_REPORT_MVP1_1.md)。以下 A～E 是此前 MVP-1 的验收，不自动代表新读取算法已完成真实 WebUI 验收。重启原 profile 后生效，无需重建笔记。

更新日期：2026-11-27。当前工作区版本标记：MVP-1.1，包含近期窗口去重修复与读取改进；A～E 记录对应此前 MVP-1。这是本地实现标记，不是正式发布版本号。

第一版已经打通“nanobot 原始会话保存 → 历史单元 Unit → 历史笔记 Note → 回答前按预算检索和恢复 → 注入模型上下文 → 删除来源后的记忆清理”的基本链路。A～E 已有相应人工验收结果，但 D 只证明小预算集成流程可用，不能视为检索相关性或纯记忆问答能力已达标。Dream、Wiki 与新记忆后端的后台整理尚未融合，proposal 的事实提取、证据核查、冲突判定和事实撤回也未实现。

| 文档 | 用途 |
|---|---|
| 本 README | 当前配置、启动方式、实现范围、验收结论与下一步 |
| [TEST_GUIDE.md](TEST_GUIDE.md) | 详细测试操作；具体验收范围以本 README 和问题记录为准 |
| [problem.md](problem.md) | 固定问题编号、案例、相关代码、日志证据和待定位事项 |
| [solution.md](solution.md) | 按同一问题编号记录已实施修复、验证结果及计划 |
| [README_HISTORY_MVP1.md](README_HISTORY_MVP1.md) | 本次重整前的完整原文，包括 C 故障与修复、D/E 验收和早期验证记录；历史结论不代表全部当前状态 |

## 1. 环境与配置

### 两套 Python 环境

| 部分 | 当前路径与职责 |
|---|---|
| nanobot | `E:\HKUSchool\NLP\Project\nanobot\.venv`，运行 Gateway、WebUI、AgentLoop、原始会话存储及适配层 |
| Flex-Amem | `E:\HKUSchool\NLP\Project\Flex-Amem\.venv`，运行记忆 Worker、笔记模型客户端、嵌入模型与检索算法 |
| 通信方式 | nanobot 启动长驻 Flex Python 子进程，通过标准输入/输出 JSONL 通信；不额外部署记忆 HTTP 服务 |
| MVP profile | `E:\HKUSchool\NLP\Project\MemoryMVP`，保存这一组实验配置、会话和记忆 |

当前两套虚拟环境已安装并用于用户实测。nanobot 不直接导入 torch 或 Flex-Amem，避免把它们的模型依赖混入主进程。启动脚本会显式调用各自虚拟环境的 Python，不要求终端先切换到 Flex 环境。

### 模型与密钥

回答模型使用 `MemoryMVP/nanobot.json` 中的 nanobot 配置；记忆模型使用 `MemoryMVP/memory-models.json`。本次实测记忆模型为 `deepseek-flash`，Base URL 为 `https://api.deepseek.com`，协议参数显式设置为 `json_object` 和 `max_tokens`。这两项是本项目现有适配配置，不代表脚本会为其他模型自动选择协议。

Flex 只读取独立环境变量 `FLEXAMEM_API_KEY`，不回退到 `OPENAI_API_KEY`，也不借用 nanobot 的回答模型密钥。回答与记忆可以使用同一个模型名称，但使用不同密钥和配置。记忆生成与合并可能调用付费模型；本地嵌入使用 `sentence-transformers/all-MiniLM-L6-v2`，Flex 记忆计数器使用 `o200k_base`。

| 配置项 | 默认值/含义 |
|---|---|
| `-MemoryModel` | 必填，记忆模型名称；当前实测为 `deepseek-flash` |
| `-MemoryBaseUrl` | 记忆模型服务地址；当前实测为 `https://api.deepseek.com` |
| `-JsonMode` / `-TokenField` | 默认 `json_schema` / `max_completion_tokens`；当前 DeepSeek 启动命令显式改为 `json_object` / `max_tokens` |
| `-ProfilePath` | 默认相邻的 `Project/MemoryMVP`；决定本次实验的配置、会话与记忆位置 |
| `-ConfigPath` | 可选，首次创建 profile 时复制的原 nanobot 配置路径；省略时使用 nanobot 默认配置路径 |
| `-RecentTurns` | 默认 4，直接保留最近 4 个完整回合，并额外保留当前执行中的回合 |
| `-RetrievalMode` | 默认 `hybrid`，使用新的向量＋中英文词项排序和解码片段；`dense` 保留原读取作为对照 |
| `-MemoryTokens` | 默认 4000；D 实测使用 1000，只限制检索记忆，不是整个模型请求的 token 上限 |
| `-PrepareOnly` | 只准备 profile，不启动 WebUI，不调用记忆 LLM；配合下载开关仍会下载本地模型资源 |
| `-DownloadModels` | 下载/检查 tokenizer 和本地嵌入模型，缓存到当前 profile 工作区 |

首次准备时复制原 nanobot 配置，设置独立 workspace 并关闭 Dream；后续启动复用已存在的 profile 配置，不会重新覆盖为原配置。原 nanobot 配置保持不变，但 profile 配置可能包含复制的凭据，不要共享整个配置文件。变更记忆模型、Base URL、嵌入模型或协议配置时，当前脚本要求改用独立 profile；只改 RecentTurns 或 MemoryTokens 可以使用原 profile。不同 profile 的会话与 Flex 快照隔离，工作区内的缓存也各自保存。

## 2. 如何启动、重启与停止

### 首次启动或需要下载模型

在 PowerShell 执行。Read-Host 引号内是提示文字，执行后在输入提示中填写密钥，不要将提示文字替换成真实密钥。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot

$secret = Read-Host '请输入 Flex-Amem API Key' -AsSecureString
$env:FLEXAMEM_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password

powershell -ExecutionPolicy Bypass -File .\change_record\start-mvp.ps1 `
  -MemoryModel 'deepseek-flash' `
  -MemoryBaseUrl 'https://api.deepseek.com' `
  -JsonMode json_object `
  -TokenField max_tokens `
  -ProfilePath 'E:\HKUSchool\NLP\Project\MemoryMVP' `
  -RecentTurns 4 `
  -MemoryTokens 4000 `
  -DownloadModels
```

浏览器打开 <http://localhost:8766>。脚本使用 WebUI 端口 8766、Gateway 端口 18767，并指定 `--no-open`，所以需要手动打开网页。若出现 WebUI 密码框，登录密码来自当前 profile 的 `nanobot.json → channels.websocket.tokenIssueSecret`，为空时看同级 `token`；它不是 Flex 的 API Key。使用同一浏览器地址和同一 profile 检查历史会话；不要用普通 native 启动命令替代上述 MVP 命令。

### 后续重启

在运行 MVP 的终端按 Ctrl+C，等待 Gateway 和记忆子进程退出，再执行上面的命令；已有缓存时可以去掉 `-DownloadModels`。同一个终端保留密钥变量时无需重新输入；新 PowerShell 窗口需要重新设置 `FLEXAMEM_API_KEY`。为避免进入隔离测试实例，始终明确写出原 `-ProfilePath`。不要删除 profile、sessions 或 `.flexamem` 目录来完成重启。

复现 D 的小预算配置时，将 `-MemoryTokens 4000` 改为 `-MemoryTokens 1000`，其余参数保持一致。需要隔离实验时换成新的绝对路径，例如 `E:\HKUSchool\NLP\Project\MemoryMVP_Isolation`，并为新 profile 准备本地模型缓存。当前脚本端口固定，测试不同 profile 时先停止上一个实例。

### 回到原生模式

停止 MVP，在新的 PowerShell 中按原先方式启动 nanobot，并使用原配置/原工作区。若在同一终端手动设置过 `NANOBOT_MEMORY_MODE`，先设置 `$env:NANOBOT_MEMORY_MODE='native'`。不要让 native 和 Flex 的对照实验共用同一份实验数据。

## 3. 第一版完成了什么，接上了哪段链路

### 原始会话、Unit 与 Note 的关系

nanobot 的 SQLite 会话记录仍负责保存真实交互，Flex 不替代这部分持久化。适配层将一个完整的可见用户回合切为一个 Unit：用户输入、中间助手/工具调用及结果、助手最终回答合在一起；不是每一句话一个 Unit。每轮对话结束都会形成新回合，即使只是再次问同一端口，也会生成新的单元。

Unit 是写入过程中构造的对象；Note 保存该 Unit 的规范化原文 `raw`，以及 LLM 生成的 `short`、`keywords`、`tags`、`desc`、来源/范围、关联与嵌入。当前不另存一个 units.json，也没有 proposal 的独立事实表。原文保留不等于笔记内容已经过事实核查。

| 链路位置 | MVP-1 接入情况 |
|---|---|
| 原始会话保存/恢复 | 继续由 nanobot 的 Session/SQLite 管理，不用检索文本覆盖原始记录 |
| 写入触发 | 回答前补同步当前会话已完成回合；回合提交后再同步新回合；未闭合工具调用不生成笔记 |
| Unit/Note 构建 | 清理带标记的运行时附加内容，保留文本与工具结构，调用 Flex 写入算法生成 Note |
| 写入幂等 | 按会话、generation、回合序号与内容哈希识别已同步单元，重复同步旧回合不重复生成；不同回合的同义事实不合并 |
| 历史检索与恢复 | 在每次模型请求前运行 Flex reader/render，结合历史短记录、向量检索、关联候选、原文或片段恢复、预算内合并视图 |
| 近期上下文 | 最近 N 个完整回合直接保留；其对应 Note 从本次检索视图排除；当前执行中的工具过程保留 |
| 上下文注入 | 组成“系统说明 + 检索记忆 + 近期原文/当前输入”，再检查整个请求输入预算；检索结果只进入请求副本 |
| 持久化 | 保存 NoteStore、来源映射、合并视图状态到原子 gzip JSON 快照，使用文件锁避免多 Worker 并发写 |
| 跨会话/隔离 | 同一 profile 的已进入 Flex 快照的有效笔记可跨会话读取，不同 profile 隔离 |
| 来源失效清理 | 下一次读取前按存活会话及 generation 清理失效 Note，重建受影响的合并视图 |
| 写入失败恢复 | 已提交会话保留；记录失败并在该会话下一次请求前补同步，不静默切回旧摘要 |
| 生命周期 | 复用子进程；超时、取消、协议异常时回收，AgentLoop 关闭时关闭 Worker |

当前复用 Flex 的 `FlowMethod(evolve=False, zoom=300, split=0.3, link_discount=0.5)`。已经使用写入、关联和读取/合并流程；没有启用 LLM 驱动的笔记演化。并非必须开启全部 Flex 可选特性才算完成适配，后续按项目目标和对照结果选择。

### 与 nanobot 原生记忆路径的关系

| 原生链路部分 | Flex 模式下当前行为 | 后续融合点 |
|---|---|---|
| 上下文压力触发的摘要压缩 | 禁用旧摘要路径，不再将旧 summary 拼回请求；通过近期窗口与 Flex 渲染控制历史输入 |
| 压缩摘要 → history journal | 新记忆不依赖摘要日志生成 Note，而是使用保存的完整回合 |
| Dream 后台读取日志并整理 | 手动和定时 Dream 均禁用，不推进旧 Dream 游标；尚无新的后台整理任务 |
| `MEMORY.md` | 不再作为 Flex 模式的自动历史记忆注入来源 |
| Wiki | 尚未迁移/索引为 Flex Note，也未与 Flex reader 统一检索；工作区文件工具仍可读取允许访问的文档，不能视为已接入 Flex |
| `SOUL.md` / `USER.md` | 保留原有身份与用户说明，不把它们等同于对话历史 |
| 工具调用 | 保留 nanobot 工具机制；工具结果可进入已完成回合，文件读取仍可能参与最终回答 |

因此第一版补全的是会话记忆的写入、存储、读取和来源清理闭环，不是“只把旧摘要改成另一种格式”，也不是“将所有旧记忆能力和 Dream 原样搬进 Flex”。旧 journal、MEMORY.md、Wiki 和从未同步的历史会话不会自动全量导入。

## 4. 验收结果：通过范围与证据边界

以下复用用户已完成的真实 WebUI 验收与此前本地核对记录，本次文档整理没有重新调用 API 或重跑人工测试。

| 场景 | 当前结论 | 证据与已通过部分 | 尚未证明的部分 |
|---|---|---|---|
| A 同会话历史恢复 | 基础验收通过 | 用户报告完成；快照曾核对到 7 条 Note，Orion 配置保存在 u0，历史检索请求包含相关信息 | 单个案例不能代表整体准确率，也不是 native/Flex 效果对比 |
| B 跨会话与 profile 隔离 | 用户实测通过 | 同 profile 新会话能找回 Orion，不同 profile 找不到 | 重启测试曾遇登录/历史列表问题；尚无单独明确反馈证明“重启后新会话恢复”已验收，不将其自动计为通过 |
| C 近期窗口去重 | 修复后实测通过 | `excluded_recent=1`、`excluded_recent_ids=[u12]`，memory 不含 u12/测试标记；D 又观察到排除 4 条近期 Note | 近期窗口移出后恢复、全部工具回合组合仍需更完整实测；写入幂等另有离线测试，不能只看 Note 总数判断 |
| D 小预算渲染 | 机制与集成验收通过，检索效果待改进 | 记忆 `931/1000` tokens；有合并、完整原文和片段；整个请求 `12172/1039360`；Atlas 三值进入摘要，最终回答正确 | 模型调用 read_file；未单独验证纯记忆问答、Atlas 原文/片段优先恢复或整请求本身超限分支 |
| E 删除来源 | 独立标记单一来源测试按用户反馈通过 | 删除源会话后再问确实无记录；之前 Orion 案例 `pruned=9`，仍能回答源于 Lumen 等会话副本 | 没有事实级连带撤回；独立标记未提供新日志/快照，不虚构 UID、清理数量或物理删除审计 |

### D 的关键发现

Atlas 手册回合离开最近 4 个完整回合窗口后，memory 的 `u0–u15 condensed` 仍包含 `/atlas-health-58`、19 天、`CEDAR-482`，因此不是“完全没检索到 Atlas”。但有限预算展开的是旧端口回答 u13、Java 接口解释 u15，片段来自测试学习话题 u5，未优先恢复 Atlas 原文。u5 的片段用了 480 tokens，约占 1000 token 预算的一半。最终回合 u20 随后调用 `read_file` 读取 `workspace/atlas-ops-manual.md`，不能把最终答案及额外手册细节全部归功于记忆检索。

历史合并压缩的是读取视图，不是删除底层 Unit 原文。当前按时间组织的合并可以把不同话题聚合起来，并可能复用已保存的合并状态；提高 MemoryTokens 不等于自动撤销所有旧合并。`merges_before=5, merges=5` 表示最后一次请求复用了已有的 5 次合并状态，不能解释为该请求新发生 5 次合并。相关性差的根因尚未定位，不能断言只是 1000 token 导致，也不能断言所有预算下都会出现。

### E 的边界

来源删除与事实撤回不同。删除 Orion 原会话后，Lumen 会话中的助手仍复述过“Orion 9237 / python serve.py --port 9237”，这是另一个有效来源；删除原会话不会自动撤回它。独立标记测试避免了这种转述副本，用户反馈删除后无记录。来源清理也不删除已经写出的工作区文件、requests.jsonl 或 ledger.jsonl 历史日志；这不是完整的数据擦除功能。

### 离线验证与实测的区别

此前 C 修复阶段，nanobot 环境 7 项和 Flex 环境 7 项离线回归及 import-boundary 检查通过，覆盖持久化/重载、历史投影、近期排除、重复同步、窗口移动及工具回合等适配行为。模型、嵌入及 token fixture 使用确定性替身，不能据此判断真实检索质量。用户后续 A～E 实测补充了真实配置下的运行证据；本次仅整理文档，未新执行这些测试。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
& .\.venv\Scripts\python.exe -m unittest discover -s tests/agent -p test_flexamem_mvp.py -v
& ..\Flex-Amem\.venv\Scripts\python.exe -m unittest discover -s change_record -p test_worker.py -v
& .\.venv\Scripts\python.exe -m scripts.check_import_boundaries
```

此前受执行环境限制，异步离线测试曾通过临时测试运行方式绕过沙箱 socket 限制，生产事件循环没有改动；完整 pytest、lint、类型检查与全量 CI 尚未完成。上述命令供用户本机复现，不意味着本次已经重新运行。

## 5. 已解决、待解决及尚未实现的能力

详细案例、代码和冻结证据以 [problem.md](problem.md) 与 [solution.md](solution.md) 为准，问题编号保持不变。

| 编号/事项 | 当前状态 | 结论或处理方向 |
|---|---|---|
| P-001 近期窗口排除失效 | 已修复并实测通过 | 历史投影丢失运行时标记，使读写指纹不同；保留标记后精确清理，记录排除键及 UID；无需重建旧 profile |
| P-002 Atlas 恢复相关性与跨话题合并 | 第一轮改进已实施，待验收 | 已加入混合排序及中文/解码片段，仍需真实效果验收与控制无关详情占用 |
| P-003 缺少检索选择诊断 | MVP-1.1 已实现并回归通过 | stats.retrieval_trace 已包含候选、分数、增量成本和选择原因；历史 D 日志仍没有这些字段 |
| P-004 纯记忆评估被文件工具混入 | 本轮隔离 reader 对照通过 | 14 条真实回答均无工具；更大保留题集和完整 WebUI 流程仍待评估 |
| P-005 删除后仍答出 Orion | 已澄清；来源删除验收通过 | 其他有效会话的转述副本仍可检索，不应误判为原来源未清理；事实级撤回应另设需求 |
| Windows PowerShell 内联 Python 引号错误 | 已修复；后续成功启动 | 用 Flex-Amem/prepare_models.py 文件入口替代下载阶段 python -c，避免 PS 5.1 引号丢失 |
| 独立记忆密钥 | 已实现 | 使用 FLEXAMEM_API_KEY，不回退至回答模型密钥；原 OPENAI_API_KEY 变量名配置有受控迁移 |
| 一个完整回合一个 Unit | 当前设计限制 | 不是缺陷修复；长工具回合较大，后续可研究按长度/语义分块，必须保留原文证据位置 |
| Dream/Wiki 后台整理 | 尚未融合 | 当前关闭 Dream，不自动迁移 Wiki；先定义统一读写接口与来源，再接后台任务 |
| proposal 的事实 CRUD | 尚未实现 | 候选事实、原文核查、冲突/有效时间/状态、版本和事实撤回均需单独实现 |

其他限制：当前主要处理文本，多模态内容以占位方式处理；既有会话按使用时同步，不做所有旧会话的自动全量迁移；历史顺序以稳定首次写入顺序为主；尚无正式 benchmark、真实成本/延迟统计或 native/Flex 公平对照。

## 6. 下一步如何融合

下面是建议路线，不是已经实现的功能，也不要求按顺序启用所有 Flex 特性。已固定现有 MVP-1 基线与案例，补齐第一轮诊断和评估入口；接下来完成新读取的真实验收，再开展后台整理融合，避免同时改检索、切分和 Dream 后无法判断效果来源。

| 阶段 | Flex-Amem 侧 | nanobot 侧 | 目标与验收 |
|---|---|---|---|
| 1 记录与诊断 | 给 reader/renderer 增加候选、成本和选择原因，保留原文与合并状态证据 | bridge/worker 传递诊断信息，requests.jsonl 可定位具体请求；维持近期排除 | 完成 P-003，能解释 Atlas 是未召回、排名低、放不下还是被视图/后续裁剪影响 |
| 2 固定读取效果基线 | 在同一初始状态比较 1000 与较大预算，按证据选择混合检索/重排/片段分配等改进 | 对当前回答准备链路做纯记忆与工具集成两组隔离测试 | 处理 P-002/P-004，记录相关证据进入率、无关占用、答案、延迟和成本；不以增大预算冒充算法改进 |
| 3 接后台记忆整理 | 将 Note 写入、关联及可选演化封装成统一整理操作；变更须保留来源与证据 | 复用 Dream 的调度、锁、待处理范围/游标和失败恢复思想，输入改为有来源的原始回合/Unit，输出进入统一 Flex 后端 | 后台整理与前台同步不会重复生成 Note；成功提交后才推进新任务游标；删除/重置后不复活失效来源 |
| 4 接 Wiki/长期知识来源 | 增加文档来源、版本与原文位置的索引和更新/失效处理；需要时作为区别于会话的 Note 类型 | 连接 Wiki/指定长期文档的创建、编辑、读取路径，统一回答前的检索入口 | Wiki 更新可重建索引，旧版本不当作当前事实；文档引用可追溯，与普通文件工具读取区分统计 |
| 5 实现 proposal 事实层 | 在历史笔记与原文证据之上生成候选事实并核查，建立事实状态/版本/有效时间及冲突记录 | 将 Create/Update/Delete/Query 接入统一记忆服务；回答时区分事实与历史证据 | 原文不支持的候选丢弃，冲突不明不写有效事实；测试覆盖覆盖/并存/作废/不确定和转述副本撤回边界 |

Dream 融合不是重新打开旧 Dream，让它继续从摘要日志写 MEMORY.md/Wiki，同时让 Flex 维护另一套记忆。需要先确定唯一后端、输入范围、写入幂等和数据归属，再重用调度机制；不应把旧 last_dream_cursor 直接解释成新 Unit 游标。现有 writer 与前台 request renderer 已经接入，下一段缺口是统一的后台整理与长期文档来源管理。

## 7. 如何查看记忆与日志

| 文件 | 内容 |
|---|---|
| `MemoryMVP/nanobot.json` | 回答模型、WebUI 登录与 nanobot 配置，可能含凭据 |
| `MemoryMVP/memory-models.json` | Flex 模型、嵌入、tokenizer 与协议配置，保存密钥变量名 |
| `MemoryMVP/sessions/<namespace>/sessions.sqlite3` | nanobot 原始会话；namespace 由运行时决定，不手工固定哈希目录 |
| `MemoryMVP/workspace/.flexamem/snapshot.json.gz` | Note、规范化原文、来源映射、合并视图状态 |
| `MemoryMVP/workspace/.flexamem/requests.jsonl` | 每次请求实际注入的 memory、预算、排除键与读取统计 |
| `MemoryMVP/workspace/.flexamem/ledger.jsonl` | 笔记/合并模型及嵌入调用的用量记录；不等于整个 nanobot 回答流程的总费用 |
| `MemoryMVP/workspace/.flexamem/worker.stderr.log` | 记忆子进程错误及诊断 |
| `MemoryMVP/workspace/.flexamem/cache` | 本地嵌入、tokenizer 与记忆模型客户端缓存 |

查看 Note 的摘要、关键词、标签、检索说明及来源：

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
& .\.venv\Scripts\python.exe .\change_record\inspect_mvp.py `
  'E:\HKUSchool\NLP\Project\MemoryMVP\workspace\.flexamem\snapshot.json.gz'
# 命令末尾加 --raw 可同时显示规范化原文。
```

定义或重新定义 Show-Memory：

```powershell
function Show-Memory {
    $path = 'E:\HKUSchool\NLP\Project\MemoryMVP\workspace\.flexamem\requests.jsonl'
    $r = Get-Content -LiteralPath $path -Encoding UTF8 -Tail 1 | ConvertFrom-Json
    "会话：$($r.session)"
    $r.stats | Format-List
    "记忆预算：$($r.allowance)"
    "整个请求输入 token：$($r.input_tokens) / $($r.input_budget)"
    $r.memory
}
Show-Memory
```

Show-Memory 展示的是一次请求的记忆渲染结果，不是 Note 数据库全文：普通条目为短记录，`full record` 为展开原文，`excerpt` 为截取片段，`condensed` 为合并摘要。一个用户回合可能包含多次工具调用和多次模型请求，Tail 1 只看到最后一次；多个会话并发时也可能属于其他会话，须看 session 并按具体请求定位证据。换 profile 后同时修改查询路径，不要用旧日志判断新 profile。

## 8. 关键代码入口

| 文件/函数 | 职责 |
|---|---|
| [bridge.py](../nanobot/agent/flexamem/bridge.py) 的 completed_units/sync/render_request | 切分、清理、幂等键、子进程通信、近期窗口、请求组合及预算 |
| [worker.py](../nanobot/agent/flexamem/worker.py) 的 Engine.sync/render | 调用 Flex writer/reader、来源过滤、快照和合并状态管理 |
| [manager.py](../nanobot/session/manager.py) 的 Session._history | 保存模型历史投影所需运行时标记，确保读写指纹一致 |
| [loop.py](../nanobot/agent/loop.py) | 创建后端、会话提交前后同步、绑定 renderer、关闭 Worker |
| [context_governance.py](../nanobot/agent/context_governance.py) / [runner.py](../nanobot/agent/runner.py) | 请求准备时接入 renderer、保留原始 transcript、跳过旧压缩分支 |
| [context.py](../nanobot/agent/context.py) / identity 模板 | 控制 Flex 模式上下文来源，保留身份/用户说明 |
| [memory.py](../nanobot/agent/memory.py) / [dream.py](../nanobot/agent/dream.py) / gateway_runtime.py | 阻断旧归档与 Dream，避免双写 |
| [prepare_mvp.py](prepare_mvp.py) / [start-mvp.ps1](start-mvp.ps1) | 创建隔离配置、环境变量、下载入口与启动参数 |
| [test_flexamem_mvp.py](../tests/agent/test_flexamem_mvp.py) / [test_worker.py](test_worker.py) | 两环境离线回归 |

原 README 重整阶段只更新文档；后续 MVP-1.1 读取改动及验证独立记录在新报告，problem/solution 固定编号和原始历史继续保留。
