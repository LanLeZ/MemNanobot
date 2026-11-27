# FlexA-Mem MVP 第一版变更记录

问题追踪入口：[problem.md](problem.md) 按版本、固定编号记录问题、案例、代码与证据；[solution.md](solution.md) 按相同编号记录实施方案和验证状态。本文继续保留按日期的变更历史。

## 2026-11-27：E 独立来源删除实测通过

用户反馈：采用独立标记、单一来源的 E 测试，删除源会话后重新询问，确实没有找到记录。本项按用户实测反馈记为通过；本次反馈未附新的 Show-Memory 或快照，因此不填报独立标记测试的具体 pruned 数量、Note UID，也不将此反馈等同于对所有底层存储副本的审计。

此前 Orion 测试删除源会话后仍能回答，用户提供的日志显示 pruned=9，但重新构建的合并摘要中仍有 Lumen 会话内助手复述的 Orion 端口 9237 及启动命令。该现象说明有其他有效来源保留了相同信息，不能据此判定源会话清理失败。之后改用单一来源的独立标记测试，避免后续问答产生事实副本，用户确认删除后没有记录。

验收范围：E 的按来源删除与后续查询行为实测通过。此功能清理被删除或 generation 失效的来源 Note，并重建受影响的合并视图；不是 proposal 的事实级撤回，不会自动删除其他有效会话中的转述、回答或引用副本，也不负责删除工作区文档及已有 requests.jsonl、ledger.jsonl 等日志记录。

## 2026-11-27：D 小预算读取与降级实测通过

验收结论：本轮 D 的小预算记忆渲染、历史合并、片段截取、近期排除及整请求预算检查通过；Atlas 三个测试值最终回答正确。证据来自用户提供的 Show-Memory 与回答截图，并只读核对本地 requests.jsonl、snapshot.json.gz。此次为允许文件工具参与的集成验收，不等同于纯记忆检索准确率测试；没有为本次记录重新调用模型或修改运行代码。

测试过程：以同一 MemoryMVP profile、MemoryTokens=1000、RecentTurns=4 运行。模型生成 Atlas 虚构运维手册，并通过文件工具保存到 workspace/atlas-ops-manual.md；随后完成 Java 接口、Redis、数据库索引、HTTP、单元测试共 5 个无关回合，再询问健康检查路径、备份保留天数及故障升级代号。保存的历史显示手册在第 1 回合，最终问题在第 7 回合，已超出最近 4 个完整回合的原文窗口。

| 验收项 | 本轮证据 | 判断 |
|---|---|---|
| 检索记忆预算 | allowance=1000，stats.tokens=931 | 记忆文本未超过配置预算；不是要求整个请求少于 1000 token |
| 整请求输入预算 | 最后一次请求 input_tokens=12172，input_budget=1039360 | 本次未超出输入预算；不代表已覆盖整请求超限失败分支 |
| 历史摘要合并 | merges=5，merge_depth=2，n_hist_shown=1；实际 memory 包含 u0–u15 condensed | 合并视图实际进入上下文；最后一次 merges_before=5，说明该请求复用了已有合并，不能说本次又新增 5 次合并 |
| 原文与片段 | expanded=[u15,u13]，raw_tokens=188；excerpted=[u5]，excerpt_tokens=480 | 实际 memory 同时含完整记录和截取片段；片段来自 u5，并非 Atlas 手册 |
| 近期上下文去重 | excluded_recent=4，excluded_recent_ids=[u16,u17,u18,u19]，notes_available=16 | 最近 4 个已完成回合从检索视图排除，实际输出未包含这些 UID |
| Atlas 测试值进入记忆 | 工具调用前的请求 memory 已含 /atlas-health-58、19 天、CEDAR-482 | Atlas 原始回合离开近期窗口后，测试值仍由合并摘要进入上下文 |
| 最终回答 | /atlas-health-58、19 天、CEDAR-482，与植入值一致 | 用户提供的回答截图显示三项正确 |
| 实际回答路径 | u20 原文记录了 read_file 调用，读取 workspace/atlas-ops-manual.md；本轮有工具调用前后两条请求日志 | 最终回答使用了记忆与文件工具；额外的健康检查细节、手册章节引文不能仅归因于 Flex 记忆 |

证据边界：本轮验证了小预算条件下的正确运行与信息恢复，没有证明所有问题都能检索准确。Atlas 三个值此次通过合并摘要恢复，未证明 Atlas 长原文展开或针对 Atlas 的片段检索有效；检索结果还展开了无关旧回合 u13、u15，并截取了测试学习话题 u5，说明检索相关性仍有改进空间。最终答案正确有 read_file 参与，若要衡量纯记忆能力，应另做禁用文件读取工具的对照。整请求系统提示及近期输入本身超预算时明确失败、进一步收紧预算后的行为，仍未在本次实测中覆盖。当前 Flex 模式禁用 native 摘要与 Dream 的实现不因本次验收改变；这些禁用分支未在本轮重新单独验证。

## 2026-11-27：C 近期窗口去重实测通过

用户按修复后的 C 流程执行测试，并提供 PowerShell 读取 requests.jsonl 最新记录的结果。该次请求 excluded_recent=1，excluded_recent_ids=[u12]，notes_available=12；说明当前会话的近期笔记 u12 已成功匹配并从此次记忆视图中排除。

| 验收证据 | 实测结果 |
|---|---|
| 成功排除的近期 Note 数 | 1 |
| 被排除的 Note UID | u12 |
| 排除后仍可参与渲染的 Note 数 | 12 |
| 实际注入的 memory | 未出现 u12 的历史记录，也未出现本次测试标记 C_DEDUP_1127 或端口 9731 |
| 其他来源历史 | 仍能显示 Orion、Lumen 等旧记录，说明近期排除未清空其他可用记忆 |

验收结论：C 的“当前会话近期回合不再经记忆视图重复注入”子项实测通过，修复前 excluded_recent 始终为 0 的问题已在本次真实运行中得到纠正。输出中合并时间线与其下相关旧记录的原文/片段同时出现，是当前 Flex 的渲染行为，不代表被排除的 u12 再次进入上下文。

本次用户提供的证据为排除统计和注入 memory，未包含模型答案、窗口移出后的恢复结果或本轮跨会话复验，因此这些项目不在本次新增验收结论内。此前 B 的同 profile 跨会话读取及不同 profile 隔离结果保留；C 的窗口移动复验步骤仍见 [TEST_GUIDE.md](TEST_GUIDE.md)。

## 2026-11-27：修复 C 的近期上下文去重

Session._history 在构建模型历史时保留原有运行上下文标记，放入现有 _meta.runtime_context 字段，并深拷贝以免请求处理修改持久化记录。bridge 的 clean_message 据此精确剥离系统附加文本，读写两侧重新得到相同的来源回合键。使用现有来源映射和快照，不改变 Unit 切分、写入键格式或笔记内容，也不需要清空 profile 或重新生成笔记。没有按字符串标签截断用户原文。

诊断日志新增 excluded_unit_keys，Worker 统计新增 excluded_recent_ids，分别表示本次请求排除的来源键与实际匹配的 Note UID。排除发生在 Flex 视图构建之前，因此被排除的 Note 不参与本次短记录、展开、片段或合并渲染。新会话第一轮没有本会话近期笔记时，excluded_recent=0 属于正常情况。

验证结果：现有 MemoryMVP 的 12 个回合来源键全部恢复一致；nanobot 与 Flex 环境各 7 项离线回归通过，import-boundary 检查通过。新增回归覆盖文本/文本块运行上下文、SQLite 保存与恢复、Session.get_history、真实 bridge 请求、真实 Worker 渲染、带工具回合、重复同步、窗口移动、重启和跨会话读取。模型、向量及测试 token 计数使用明确的确定性替身，不代表真实模型检索质量。

执行环境限制：修复阶段的异步测试在临时测试进程中以 IOCP 短轮询替代被沙箱阻断的 socketpair 唤醒，生产事件循环未改动。缺少且离线缓存中没有 pytest/ruff/basedpyright，未执行完整 pytest、lint、类型检查或全量 CI；修复阶段未用真实 API 重跑 WebUI。随后用户的 C 近期窗口去重实测结果见本文首节，其他复验步骤见 [TEST_GUIDE.md](TEST_GUIDE.md)。

## 2026-11-27：C 验收失败——修复前的故障记录

修复前验收状态：用户已验证 B 的同 profile 跨会话读取和不同 profile 隔离；C 的近期窗口去重未通过。以下保留当时的失败现象、定位证据和修复分析，当前修复见上一节。

预期：同一会话最近 4 个完整回合继续以原始消息进入上下文；这些回合对应的 Note 应从此次 Flex 记忆视图中排除，包括短记录、原文展开、片段和合并视图。排除只影响本次读取，不删除持久化记忆。重复同步同一历史回合的写入幂等与此读取去重是两个独立要求；用户再次发问形成新回合，正常生成新 Unit/Note，不属于重复同步。

实际：C 测试两次 Show-Memory 对应的 requests.jsonl 记录均为 excluded_recent=0，近期回合仍被放入记忆视图。已直接核对 Project/MemoryMVP/workspace/.flexamem/requests.jsonl 与 snapshot.json.gz，指标如下；requests.jsonl 记录的 memory 是聊天链路此次准备注入的记忆文本。

| 指标 | 第一次 | 第二次 |
|---|---|---|
| n_notes / notes_available | 10 / 10 | 11 / 11 |
| n_hist_shown | 4 | 5 |
| expanded | u5、u4、u9 | u5、u10、u4 |
| tokens | 3950 | 3990 |
| room_left | 44 | 3 |
| merges | 2 | 2 |
| excluded_recent | 0 | 0 |

定位证据：bridge.py 的 sync 从 session.messages 经 completed_units/clean_message 生成写入键；该键为回合序号加规范化消息的 SHA-256。持久化消息携带 _runtime_context 标记，public_history_message 能据此精确剥离附加环境文本。读取侧则经过 Session._history/get_history：保留了用户 content 中的环境文本，却在重建 entry 时没有保留对应的 _runtime_context 标记，也没有转换为 clean_message 支持的 _meta.runtime_context。render_request 对这份模型历史重新计算排除键时，clean_message 无法去掉该后缀，哈希与写入键不一致；worker.render 因而匹配不到当前来源映射中的 UID。

只读复核结果：现有快照共有 12 个 Note，分布于 4 个来源会话；将 SQLite 原始消息与 Session.get_history() 输出分别交给 completed_units 后，12 个回合的写入键与读取键全部不同。差异均来自 user.content 中多出的 235 字符 Runtime Context 后缀。C 会话现有 3 个回合对应 u9、u10、u11，也全部出现该差异。此复核不调用模型、不修改会话或快照。

修复方向（尚未实施）：让近期排除依据持久化来源身份定位 Unit，避免从已经转换过的模型输入文本反推身份；若继续使用内容键，则必须在历史投影中保留可精确剥离运行上下文的元数据，并统一写入与读取规范化。不要根据 Runtime Context 字样粗暴截断用户文本。需要覆盖真实的持久化消息→Session.get_history→render_request→worker UID 排除链路，包含环境后缀、近期窗口移动和带工具回合；既有测试只检查排除键数量，未验证该键能命中真实写入映射。

修复后验收：同会话有已写入且仍在近期窗口的回合时，excluded_recent 应与成功匹配的近期 Note 数一致；这些 UID 不得出现在此次记忆视图的短记录、展开、片段或合并来源中；离开近期窗口后仍可从记忆恢复；跨会话读取与不同 profile 隔离继续有效。应联合检查实际近期消息、排除 UID 和注入 memory，不能只看回答是否正确或 Note 总数是否增加。

## 2026-11-27：修复 Windows PowerShell 下载入口

Windows PowerShell 5.1 向 python -c 传递包含双引号的代码时，可能去掉内部引号，导致下载入口出现 SyntaxError。改为执行相邻 Flex-Amem/prepare_models.py 独立文件，缓存目录通过普通参数传递。MVP 启动脚本和 Flex-Amem 独立安装脚本均使用这一入口；同时保留 set_ledger 初始化。已验证 Windows PowerShell 5.1 下包含空格和中文的缓存路径可以正确传给该文件。没有在受限执行环境中完成真实模型下载。

## 2026-11-27：记忆模型使用独立密钥变量

MVP 的 api_key_env 和启动检查改为 FLEXAMEM_API_KEY，不再回退读取 OPENAI_API_KEY。nanobot 继续使用自己的原配置。新建 profile 默认使用新变量；旧 profile 仅变量名不同且其他模型配置相同时会迁移，已有快照也允许这项变量名迁移。Flex-Amem 的本地配置示例和说明已同步，上游原始默认配置保持不变。已验证两个变量同时存在时只选择记忆专用密钥，专用变量缺失时明确报错；测试使用虚构密钥，没有调用真实 API。

本版将 FlexA-Mem 接入 nanobot 的请求准备与会话保存流程。默认仍为 native；只有显式设置 NANOBOT_MEMORY_MODE=flexamem 才启用新模式。你的原有中文阅读注释和其他未提交修改均保留，没有替换原有个人配置或工作区。

## 解决的问题与目标

原有本地压缩路径用摘要替代旧上下文，Dream 再从日志整理长期记忆，精确细节可能在摘要时丢失。本版直接从保存的交互构建 Unit/Note，保留规范化文本原文，回答前使用历史时间线和按预算恢复的原文或片段。目标是验证新记忆真实接入请求、与近期消息不重复、能够持久化并跨会话使用，以及 native 模式仍可工作。

本版不包含 proposal 的候选事实核查、事实版本表、有效时间判定、撤回或冲突表。原文和短记录并存不等于生成内容已被证据核查。也不声称完整复现论文 benchmark。

## 实现范围

| 能力 | 实现 |
|---|---|
| 两个虚拟环境 | nanobot 进程使用原环境；长期运行的标准输入/输出子进程使用 Flex-Amem 环境，无 HTTP 端口 |
| 写入 | 一个完整可见用户回合及工具执行作为 Unit；排除隐藏消息、命令、运行时注入文本及二进制图片；保留文本和工具调用结构 |
| 幂等 | 来源会话、generation、回合序号、内容散列定位单元；重复同步不重复生成笔记 |
| 算法 | 调用上游 FlowMethod，evolve=False、zoom=300、split=0.3、link_discount=0.5，对应会话主方法方向 |
| 读取 | 每次模型请求前从原始运行记录重建；默认保留 4 个完整历史回合及当前回合，其余由记忆渲染替代 |
| 去重 | 当前会话仍在近期窗口内的笔记不在记忆视图重复显示 |
| 预算 | 预留系统说明、工具、近期输入；上游在额度内渲染，nanobot 再按自身计数器检查完整请求，必要时降低额度重渲染 |
| 压缩回退 | flexamem 模式阻断旧摘要压缩与 Dream；不会把错误悄悄变为旧摘要。近期内容单独过大时明确失败 |
| 持久化 | 单个原子 gzip JSON 快照包含 NoteStore、处理映射和合并状态；提交成功后才确认写入；子进程使用快照锁防止多个写者 |
| 失败恢复 | 回合已经保存但笔记写入失败时记录 pending 日志，下一次该会话请求前重试；写入失败不替换已提交快照 |
| 生命周期 | 子进程复用，超时、取消或协议错误关闭子进程；AgentLoop.aclose 回收子进程 |
| 记忆隔离 | 每个工作区独立快照；同一工作区跨会话共享；读取前检查会话 generation，剔除已重置或删除来源 |
| 可观察性 | requests.jsonl 记录实际记忆文本、预算、完整请求计数和展开/片段/合并统计；worker.stderr.log 记录子进程诊断 |

## 关键数据流

1. nanobot 从自己的会话存储加载消息，在 flex 模式下不因旧摘要边界隐藏历史，也不注入旧摘要。
2. 模型运行前，同步当前会话已完成回合。尚未完成的工具调用不生成笔记。
3. ContextGovernor 在每一次模型请求前调用可选 request_renderer；Flex 模式不依赖上一轮已经渲染的 provider 消息作为原文。
4. 适配层保留近期完整回合和当前执行过程，将查询、排除单元和预算发给子进程。
5. 子进程使用上游 write/render，按相关性展开原文，放不下时用片段；笔记时间线过长时使用合并节点。
6. 适配层组合系统说明、记忆证据和近期消息，核对完整请求预算后再发给回答模型。渲染文本只存在于请求副本，不追加到原始 transcript。
7. 回合结束，nanobot 先提交会话，再同步新增完整回合。新开会话可读取同工作区已有笔记。

## 代码位置

| 文件 | 职责 |
|---|---|
| nanobot/agent/flexamem/bridge.py | 配置、子进程协议、单元适配、同步、近期窗口和预算检查 |
| nanobot/agent/flexamem/worker.py | 在 Flex-Amem 环境执行真实算法与原子快照保存 |
| nanobot/agent/loop.py | 启用后端、传入请求渲染器、回合保存后同步、关闭回收、关闭自动归档 |
| nanobot/agent/context_governance.py | 可选请求渲染接口；外部模式绕过旧摘要和服务商压缩续接路径 |
| nanobot/agent/runner.py | 将可选接口传给请求管理；原始消息列表仍独立保留 |
| nanobot/agent/context.py、templates/agent/identity.md | Flex 模式不加载旧 MEMORY.md、摘要或 memory 技能；保留身份和用户配置 |
| nanobot/agent/memory.py | 显式禁止 Flex 模式下的旧摘要和空闲归档入口 |
| nanobot/agent/dream.py、cli/gateway_runtime.py | 阻断手动与定时 Dream；不移动旧 Dream 游标 |
| tests/agent/test_flexamem_mvp.py | nanobot 环境下的单元与完整循环测试 |
| change_record/test_worker.py | Flex 环境下真实存储/渲染代码的离线测试 |

## 环境变量

| 名称 | 默认值/用途 |
|---|---|
| NANOBOT_MEMORY_MODE | native 或 flexamem |
| NANOBOT_FLEX_PYTHON | 相邻 Flex-Amem/.venv 中的 Python |
| NANOBOT_FLEX_RECENT_TURNS | 4；此外保留当前执行中的回合 |
| NANOBOT_FLEX_MEMORY_TOKENS | 4000；实际还受完整请求剩余预算限制 |
| NANOBOT_FLEX_TIMEOUT | 600 秒；不是无限等待 |
| FLEXAMEM_MODELS | 记忆角色模型配置文件，支持 JSON/YAML |
| FLEXAMEM_API_KEY | 记忆模型密钥；不自动复制 nanobot 的密钥到环境变量 |

子进程的嵌入模型、tokenizer 和 LLM 缓存放在工作区 .flexamem/cache。记忆模型配置变化时要求换一个测试 profile，避免混用旧笔记和缓存。

模型协议可显式配置：默认使用上游 JSON Schema/max_completion_tokens，也可通过启动参数 -JsonMode json_object -TokenField max_tokens 使用相应兼容接口。后者仍复用上游调用缓存、费用日志和 JSON 解析，不会按报错自动切换协议；结构化输出与原文事实正确性不是同一项验证。

## 启动和人工验收

完整命令见 [TEST_GUIDE.md](TEST_GUIDE.md)。脚本在 Project/MemoryMVP 创建独立配置和 workspace，WebUI 使用 8766，Gateway 健康端口使用 18767。原始配置只读取；测试配置可能复制其中已有的凭据，因此不要分享该运行目录。

## 当前测试证据与边界

两套新增离线测试合计 12 项通过，另通过 Python 源码语法、PowerShell 语法和仓库 import-boundary 检查。nanobot 完整循环测试执行两个模型轮次和一次真实文件工具读取，确认记忆只进入模型请求副本、工具结果仍被保存，native 模式仍加载原记忆。跨环境真实子进程 ping、复用和回收也已验证。另验证了显式 JSON Object/max_tokens 协议配置的实际请求参数。

模型调用和嵌入使用确定性替身；Worker 测试使用 tiktoken 的字节级测试编码，未下载真实 o200k_base。这些测试验证控制流、预算处理与持久化，不代表真实检索质量或费用结果。当前执行环境禁止本地套接字，Windows asyncio 默认唤醒 socket 无法建立；异步测试在临时测试驱动中用轮询替代自唤醒 socket，在后台线程执行，未修改生产事件循环。你自己的 PowerShell 可直接按测试指南执行常规命令。

没有运行真实模型 API、真实嵌入模型下载、浏览器端 WebUI 联调、完整上游 benchmark 或全量 CI。原环境缺少 pytest/ruff/basedpyright，且受限网络无法安装，本次使用标准库 unittest 运行新增测试，并实际执行 import-boundary 检查。真实服务的结构化输出兼容性仍需人工启动后确认。

启动脚本的 PrepareOnly 路径已用临时配置实际执行，验证生成独立 workspace/config、关闭旧 Dream、原配置字节不变且输出不包含凭据。全仓 git diff --check 仍指出 loop.py 原有中文阅读注释的一处行末空白，该空白在本次开始前已存在，未为通过检查而修改你的注释。

## MVP 限制

- 当前聚焦文本交互，二进制媒体使用占位；不保证图像或完整多模态证据恢复。
- 按完成的用户回合切分，超长回合未进一步细分；这与论文的 benchmark 分段规则不同。
- 不自动批量导入所有原有会话；某个会话被使用时会同步它，同 profile 新产生的会话则在保存后同步。
- 历史顺序是稳定的首次写入顺序，另保留来源时间；不是对所有迟到历史进行全局时间重排。
- 剔除近期笔记、删除或重置来源后，相关视图的合并层可能重建；底层原文仍在有效笔记中。
- 尚未提供删除单条事实、事实失效判定等 proposal 能力；新值和旧值可能同时被恢复，仍由回答模型判断。
- 正式比较不同方法时还需统一模型、预算、工具访问和数据；当前运行日志仅是后续实验基础。
