# P-002～P-004：第一轮检索诊断、改进与对照报告

## 后续真实回答验收：1000 token、无工具对照

用户运行了 evaluate_retrieval.py --floor index --budgets 1000 --modes dense hybrid --answer，共生成 14 条 deepseek-flash 真实回答记录。已逐条核对 retrieval-index-answers.json：14 条调用均 status=ok、finish_reason=stop；回答请求只包含行为说明、检索记忆和问题，工具列表为空、tool_calls 为空，未调用手册文件读取。原 JSON 的 SHA-256 为 `a93ca375b2679163cc1caf531e828b47ab81e8c2417c1bd7c0dcb47373ac0d45`，本次审阅没有修改原文件，也没有重新调用模型。

| 案例 | dense 原读取 | hybrid 新读取 | 审阅结论 |
|---|---|---|---|
| Atlas 三配置（中文） | 正确，目标排名 3 | 正确，目标排名 1 | 排序改善，原方案在这个冻结视图中也能回答 |
| Atlas HTTP 200 是否足够、应检查哪个字段 | 正确，说明 state=ok/degraded | 正确，明确检查 state=ok | 新回答没有重复 degraded，但题目不要求这一额外值；不能因字符串规则而判错 |
| Atlas 数据库迁移失败可否自动回滚 | 回答不知道，注入证据不含回滚规则 | 正确回答只前滚、不自动回滚，并引用 u14 | 本轮最明确的检索证据与最终答案改善；DROP/人工 SQL 补充也可在注入片段核对 |
| Atlas 三配置（英文） | 正确 | 正确 | 未见回退 |
| Lumen 端口及命令 | 正确，引用 u10/u11 | 正确，引用 u10/u11 | u9 不是唯一有效来源，不能只按 u9 是否选中判错 |
| C_DEDUP_1127 端口 | 正确，9731 | 正确，9731 | 未见回退 |
| 未记录的 Atlas 保险柜编号 | 拒答 | 拒答 | 两边均未编造编号 |

六个可回答问题中，语义审阅结果由 5/6 到 6/6；一个负例两种方式均正确拒答（1/1）。合并这组七题计为 6/7 到 7/7，仅适用于本小样本，不宣称整体准确率 100%。这里的“语义审阅”是对现有问答及证据逐条检查，不是独立人工盲评、LLM judge 或正式 benchmark。dense 的迁移题“没有证据就拒答”遵守了回答约束，问题在读取没有送入已有证据，不应称为模型胡编或模型推理失败。

自动严格字符串匹配在六个可答题上两边均为 5/6：dense 漏掉迁移证据，hybrid 的健康检查答案则遗漏并非必答的 state=degraded。原始自动字段保持不变，另存 answer-review.json 解释语义复核，避免为了提高分数修改历史结果。若以后作为正式评估，应先明确必要答案要点与可选补充，再使用更大的独立保留题集。

新方式六题均有预期字符串进入 memory（6/6），旧方式为 5/6。所有记忆文本都不超过 1000 token；七题平均记忆长度约从 964 到 912 token，这一均值下降主要来自 Lumen 案例（979 → 675），不能据此声称普遍省 token 或降低总费用。无关详情条目总数仅从 32 到 30，Atlas 中文两题仍分别带入 5 条无关详情，说明排序改善没有解决“剩余预算继续填入无关内容”的问题。

状态更新：P-003 已解决（当前生产读取路径）；P-004 在本无工具 reader 对照范围内验证通过，不再是“尚未执行真实回答”；P-002 初步改进得到真实回答支持，但无关详情、相关性停止条件、跨话题合并仍待解决。此对照使用固定、无答案的历史索引且已删除部分原始旧笔记，不能当作原 D 场景 16-note 全流程重现，也未覆盖完整 WebUI Agent、动态合并或更大规模记忆。

本轮只新增复核记录与状态说明，不继续改排序、切分、预算策略或运行配置。以下为先前实施/离线阶段记录，当时的“真实答案待验证”“尚无密钥”等状态由上面的真实结果更新，但保留原阶段证据和限制。

日期：2026-11-27。工作区版本标记：MVP-1.1（读取改进），尚未发布或提交正式版本。本轮未调用付费 API，没有修改正在使用的会话、Note 原文或实验配置。运行中的 Gateway/Worker 不会自动载入这些 Python 改动，需要停止后重启。

## 结论与问题状态

| 问题 | 本轮结果 | 当前状态 |
|---|---|---|
| P-003 缺少读取诊断 | 已给生产 Worker 接入查询、排序、向量/词项分数、候选成本、选择/跳过原因及片段索引；离线证明启用诊断不改变输出 | 当前 MVP 单次 fit-or-degrade 读取路径已解决；重启后可从 requests.jsonl 查看 |
| P-002 排序与片段质量 | 增加混合排序和中文片段匹配；小样本证据覆盖改善；保留旧排序作对照 | 已实现初步改进、待真实验收；未宣布相关性问题全面解决 |
| P-004 工具混入评估 | 已提供只使用冻结记忆文本、无工具定义/执行器的独立回答入口，并完成离线结构回归 | 评估入口已完成，真实模型答案仍待验证；本轮进程没有 FLEXAMEM_API_KEY |

## 冻结数据与边界

输入快照为 `evidence/P002-P004/source_snapshot.json.gz`，SHA-256 为 `d1917d002ba6c161204643815ccc5d31073f3f0f544d6885a24388b134b93302`。它是用户执行删除测试后的当前快照，不是历史 D 场景最初的 16 条笔记快照。u0～u8 等已删除内容不恢复。只使用 order < 20 的记录，并排除近期 u16～u19；最终视图为 u9～u15。u20 是 Atlas 问题及其工具读取/回答，u21 之后为后续问答，都不进入回放，避免拿答案回合回答同一个问题。

笔记元数据、原始 JSONL、嵌入均来自已有快照；查询和片段嵌入使用已下载的真实 MiniLM，计数使用已缓存的真实 o200k_base。模型配置与嵌入 revision、快照/缓存哈希记录在 JSON 报告中。复制 LLM 缓存只用于读取现有合并回复，不创建付费客户端；缺失回复明确返回 merge_cache_miss，不伪造摘要、不回退到真实 API。

问题集固定为 7 个：Atlas 三配置的中英文问法、健康检查状态、数据库迁移回滚、Lumen 配置、独立端口标记，以及一个不存在的 Atlas 保险柜编号。其中前 6 个有预期证据；负例不计入证据覆盖分母，尚未通过真实回答验证拒答。此小样本是工程诊断，不是 benchmark，也不是独立保留测试集；部分案例参与定位与实现选择，不能用来估计泛化准确率。

## 定位结果

| 发现 | 本地证据 | 处理 |
|---|---|---|
| 中文问题下密集向量排序不符合目标 | Atlas 配置问题：u15 Java 接口候选分数约 0.31007，第 1；u13 旧端口约 0.20278，第 2；u14 Atlas 候选约 0.15504，第 3，其中部分分数由链接/时间邻居提升，并非笔记自身余弦分数 | 保留向量/关联召回，增加词项通道，用加权 reciprocal-rank fusion 排序；同一问题 Atlas 升至第 1 |
| 原文大于小预算 | u14 完整展开约 6330 token；原有片段约 449 token，查询下新片段约 483 token | 优先恢复高相关候选片段；不会因大原文放不下而删掉 Note |
| 原词项匹配忽略中文 | views.words 仅使用 `[a-z0-9]+`；中文健康、迁移、回滚等没有参与 BM25 | 会话读取新增中文相邻二字词，英文/数字/标识符保留；不修改默认上游词表 |
| JSON 转义影响片段结构 | 原始记录是每条消息一行 JSON，消息内部换行被转义，不是自然段 | 阅读时解码 content，按真实消息/自然行分块，保留 Note UID、消息序号与角色；快照原文不改 |
| 仅看最终 memory 无法解释落选 | 缺少 Atlas 在候选中的位置及尝试时剩余预算 | 每次实际选择记录 raw/excerpt 成本、room_before、decision；精确预算裁剪单独记 exact_budget_dropped |

这些发现解释了可复现的排序和片段问题，但不能完整还原历史 D 中 Atlas 是在哪一次选择被放弃，因为原快照已改变、历史请求当时也没有候选诊断。特别是 u5 在原 D 中占用 480 token 的情况，不能拿删除后的 7-note 新视图当作同一实验。

## 离线对照结果

两种读取方式：`dense` 保持原向量/关联排序与原片段结构；`hybrid` 使用向量＋词项融合，以及解码的中英文会话片段。由于排序和片段一起改变，本轮测量的是组合改进，不把全部提升归因于某一项。历史合并策略、近期排除及模型配置保持不变。

| 对照 | 预算 | 原读取：预期字符串全部进入 memory | 新读取：预期字符串全部进入 memory | 解释 |
|---|---|---|---|---|
| 相同、无答案的固定历史索引 | 1000 | 5/6 | 6/6 | 控制合并摘要影响，只比较详情读取；不是线上原始 floor 的完整复现 |
| 相同、无答案的固定历史索引 | 4000 | 5/6 | 6/6 | 更大预算也未修复旧片段错选，问题并非只存在于 1000 token |
| 正常历史渲染＋只读合并缓存 | 4000 | 5/6 | 6/6 | 六个有答案样本完成正常 render_flow；本轮没有新合并 API 调用 |
| 正常历史渲染＋只读合并缓存 | 1000 | 未评估 | 未评估 | 所需合并回复不在缓存中，全部明确跳过，不能记作成功或算法失败 |

改善最明确的例子是“Atlas 数据库迁移失败后可以自动回滚吗”：旧片段在两种预算下都没有同时恢复“只前滚”“不自动回滚”，新片段恢复了这两个原文表达。原中文 Atlas 配置问题在新的 7-note 视图中，旧读取也可放入 Atlas 片段，因此本轮没有声称重现了历史 D 的“Atlas 未展开”。

每个成功完成的渲染都执行了真实 token 断言，未超过各自 allowance。统计只判断预期字符串是否出现在记忆文本中，不能等同于答案正确，也不检验其事实有效性。仍有无关详情被选中：当前策略继续尝试用剩余预算展开其他候选，故 P-002 保留待验收状态；相关性阈值、停止填充以及跨话题合并策略仍有改进空间。

原始结果：`evidence/P002-P004/retrieval-index.json` 与 `retrieval-cached.json`。详细内容含测试原文和记忆，仅供本地检查，不公开上传。固定索引明确标记为 ablation；它只显示 UID，不包含手册答案或完整摘要，避免摘要提前提供预期值掩盖片段检索失败。

## 代码改动

| 文件 | 改动 |
|---|---|
| Flex-Amem/src/flexamem/render/conversation.py | 会话 JSONL 解码、中英文词项、按最佳片段/元数据的词项打分、加权 RRF、会话片段索引 |
| Flex-Amem/src/flexamem/render/renderer.py | 可选外部候选顺序和读取诊断，不改变默认选择策略 |
| Flex-Amem/src/flexamem/methods/flow.py | 可选候选排序器、片段索引和诊断开关；未传入时保留原方法默认行为 |
| nanobot/agent/flexamem/worker.py | 默认接入 hybrid，dense 对照可切换；将诊断合入已有 stats |
| change_record/start-mvp.ps1 | 新增 RetrievalMode，默认 hybrid，dense 为原读取对照 |
| change_record/evaluate_retrieval.py | 固定数据、预算对照、只读缓存、无文件工具的可选真实回答测试 |
| change_record/test_retrieval.py / test_worker.py | 新增读取质量、诊断不改输出、精确裁剪、无文件读取、回答入口无工具和 Worker JSON 序列化回归 |

不重新生成笔记、不修改既有原文或向量，不需要删除 profile。历史合并状态仍可能被复用；若需严格比较不同读取模式，使用独立冻结回放，不要先后在已变化的对话中提问后把结果当作公平对照。

## 验证

本轮 nanobot 原有 7 项、Flex Worker 7 项以及新读取测试 3 项通过，import-boundary 检查通过（18 条规则，234 个文件）。默认 Windows asyncio self-pipe 在此沙箱会卡住，首次原样运行 Worker 跨环境测试超时；随后使用临时、测试进程专用的 IOCP 轮询替代自唤醒 socket 后，17 项相关测试通过，生产事件循环没有改变。这与之前验证时的环境限制一致。未运行完整 CI、全量 pytest/lint/类型检查，也未重启用户正在运行的 WebUI。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
& .\.venv\Scripts\python.exe -m unittest discover -s tests/agent -p test_flexamem_mvp.py -v
& ..\Flex-Amem\.venv\Scripts\python.exe -m unittest discover -s change_record -p test_worker.py -v
& ..\Flex-Amem\.venv\Scripts\python.exe -m unittest discover -s change_record -p test_retrieval.py -v
& .\.venv\Scripts\python.exe -m scripts.check_import_boundaries
```

## 用户接下来怎样验证

先停止原 MVP 再用原命令启动，增加 `-RetrievalMode hybrid`（已经是默认值），可以继续用原 profile、密钥、缓存和 1000 token 设置；无需重新下载或重建笔记。日志新增内容可这样查看：

```powershell
$r = Get-Content 'E:\HKUSchool\NLP\Project\MemoryMVP\workspace\.flexamem\requests.jsonl' -Encoding UTF8 -Tail 1 | ConvertFrom-Json
$r.stats.retrieval_trace.policy
$r.stats.retrieval_trace.ranking | Format-Table uid,dense_rank,dense_score,lexical_rank,lexical_score
$r.stats.retrieval_trace.candidates | Format-Table uid,rank,room_before,raw_cost,excerpt_cost,decision
$r.memory
```

`raw_cost/excerpt_cost` 是候选当时对历史视图的增量成本，可能扣除了被替换的短记录，不是原文独立 token 数。`score` 为当前排序分数，hybrid 的 RRF 分数不能直接与旧余弦分数比较。decision 的 `raw/excerpt` 表示最终保留的详情，`budget_skipped` 表示放不下，`history_hidden` 表示所属历史节点被隐藏，`exact_budget_dropped` 表示最后精确计数时撤销了展开。诊断不包含 API Key。

离线重新生成证据，无付费调用：

```powershell
& ..\Flex-Amem\.venv\Scripts\python.exe .\change_record\evaluate_retrieval.py --floor index
& ..\Flex-Amem\.venv\Scripts\python.exe .\change_record\evaluate_retrieval.py --floor cached
```

P-004 的真实纯记忆回答对照需在已设置 FLEXAMEM_API_KEY 的终端执行；此进程无法继承另一个用户终端中的变量，不要把密钥发到聊天。下面命令会运行 7 个问题 × 2 种读取方式，共 14 次回答 API 调用，使用 memory-models.json 的模型，每次最大输出 600 token。不会启动文件工具或执行器，不读取 atlas-ops-manual.md；使用的是同一份冻结数据、同一无答案索引。它是隔离 reader 实验，不是完整 WebUI Agent 的答案评测。

```powershell
& ..\Flex-Amem\.venv\Scripts\python.exe .\change_record\evaluate_retrieval.py `
  --floor index --budgets 1000 --modes dense hybrid --answer
```

结果写到 `evidence/P002-P004/retrieval-index-answers.json`，记录真实 request_messages、空工具列表、答案、usage、finish_reason 和字符串核对辅助指标；预期答案只用于报告核对，不传给回答模型。负例也需检查是否拒答。字符串匹配不是语义评分，需要人工检查回复与引用。完成这一步后再决定是否将 P-004 标为已验证，并继续检查实际小预算下的新合并行为和无关详情占用。
