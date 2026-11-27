# FlexA-Mem × nanobot 问题记录

## P-006：MVP-1.2 JSON-object 模式字段不匹配，writer 失败却显示无待处理笔记

状态：代码修复及离线回归通过，用户重启后的真实模型验收待确认。发现日期：2026-11-27。用户完成 Atlas-12 会话 A 三个回合并执行 /dream 后，u0 显示 failed / flush / turns=3，长期记录为空，命令却返回 No pending Flex notes。

证据：隔离验收快照有一个 836-token Unit，三条 turn_keys 完整保留，普通 Note 数量为 0；writer error=KeyError。只读检查模型缓存的字段名，输出包含 note/keywords/tags/retrieval_desc，缺少 writer.py 要求的 short。ledger 显示首次模型调用后，后续失败重试均命中同一缓存；未丢失原文，也不是用户漏发消息。

根因：json_object 仅保证 JSON 语法，原兼容层没有把完整 JSON schema 放进模型消息，也没有在缓存前校验字段；新 writer 提示词在真实模型上出现字段改名。Dream 只判断已有 Note 是否待整理，未展示上游 writer 的 failed 队列。模型替身总返回正确字段，所以原离线用例未覆盖这一真实协议风险。

修复与复测见 solution.md 的 P-006。保留原 Unit/UID/来源，不清空会话或缓存；重启相同 profile 后手动 /dream 可立即重试对应失败来源，并使用新结构约束的缓存键。

## 最新验收：MVP-1.1 无工具真实回答对照

已核对用户生成的 14 条 deepseek-flash 回答：无工具调用，1000 token 记忆预算内完成。六个可答题经逐条语义审阅，dense 为 5/6，hybrid 为 6/6；负例两边均正确拒答。健康检查题的 hybrid 自动字符串失败是可选补充缺失，不是主答案错误，原自动字段未改。P-004 已在隔离 reader 对照范围验证通过；P-002 的排序/片段改善有实际回答支持，但无关详情和跨话题合并仍待解决；P-003 维持已解决。详见 [真实回答验收报告](RETRIEVAL_REPORT_MVP1_1.md)。以下保留前期状态与记录，以本节为最新进度；不将本小样本结论推广为全面解决。

## 2026-11-27：MVP-1.1 读取改进进度

P-003 已在当前生产读取路径实现并完成离线回归；P-002 已加入混合排序和中文/解码片段恢复，小样本证据覆盖改善，仍待真实验收；P-004 已提供无工具的独立回答评估入口，但真实模型回答尚未执行。详见 [RETRIEVAL_REPORT_MVP1_1.md](RETRIEVAL_REPORT_MVP1_1.md) 与 solution 对应编号。下文保留 MVP-1 的原始问题、历史证据与预期方向；这些历史措辞不覆盖本节的新状态。

## 整体概述

当前处于 FlexA-Mem 适配 nanobot 的 MVP 第一版。适配正确性与检索效果分别验收：近期窗口去重的真实缺陷已经修复；Atlas 长文档案例证明了小预算渲染能够运行，但相关原文没有被单独展开，最终回答又有文件工具参与，因此不能据此宣称纯记忆检索已经通过。下一步先补齐定位证据、完成适配验收，再在固定基线上改进检索。

本文记录“发现了什么、用什么案例发现、代码如何实现、证据能证明什么、预计如何修改”。实施过程与验证结果统一写在 [solution.md](solution.md)，沿用相同问题编号。[README.md](README.md) 提供当前启动与验收总览，[README_HISTORY_MVP1.md](README_HISTORY_MVP1.md) 保留重整前按日期记录的历史，[TEST_GUIDE.md](TEST_GUIDE.md) 保留操作步骤。

## 版本与维护规则

- 当前记录版本：`MVP-1`（沿用现有“第一版”称谓，不虚构发布版本号），首次整理日期：2026-11-27。
- nanobot 基线 HEAD：`b65c3ac7f`；Flex-Amem 基线 HEAD：`1687045e65c32783cc1bf5535ea8076833e2ac47`。发现问题时工作树包含未提交的适配代码，HEAD 不能单独代表完整实验版本。
- 问题使用永久编号 `P-001`、`P-002`……，不得因排序、版本变化而重编。跨版本延续同一编号，并追加版本跟踪；再次出现时记“重新打开”。
- 状态使用：待定位、待修复、待验证、已解决、已澄清。只有实际修改并有相应验证，才记“已解决”；预期行为或测试误判记“已澄清”。
- 每项新增问题先给概述，再记录案例、实现与代码、证据、结论边界、预计修改方向和验收条件。未知内容明确标“未记录/未验证”，不得把推测写成根因。
- 原始失败现象不得被修复结论覆盖。记录发现版本、修复版本、验证日期、证据来源；无提交号时写明“工作树修改”，不要填写计划中的版本作为已发布修复版本。
- Show-Memory 是 requests.jsonl 的展示。Note UID、JSONL 行号仅定位对应实验记录，后续清理或换 profile 后不保证继续相同。不要依赖 `-Tail 1` 永久定位旧案例。

## MVP-1 问题总表

| 编号 | 问题概述 | 类型 | 当前状态 | 处理顺序 | 解决记录 |
|---|---|---|---|---|---|
| P-001 | 近期回合排除键与写入键不一致，近期内容重复进入记忆视图 | 适配缺陷 | 已解决（C 子项实测） | 已处理 | [P-001](solution.md#p-001) |
| P-002 | Atlas 未被单独展开，无关记录占据展开预算；跨主题历史被合并 | 检索质量/设计限制 | 已初步改进，待验收 | 完成真实对照与剩余无关占用检查 | [P-002](solution.md#p-002) |
| P-003 | 日志缺少候选排名和跳过原因，无法解释展开选择 | 可观察性缺口 | 已解决（MVP-1.1 生产读取路径） | 已实施并回归 | [P-003](solution.md#p-003) |
| P-004 | Atlas 最终答案有 read_file 参与，纯记忆能力尚未独立验证 | 评估缺口 | 已解决（本轮隔离 reader 评估） | 后续扩大保留题集与 WebUI 验收 | [P-004](solution.md#p-004) |
| P-005 | 删除源会话后仍能回答，被误判为清理失败；其他会话存在事实副本 | 语义/验收澄清 | 已澄清（E 独立标记实测） | 已澄清；事实撤回另立问题 | [P-005](solution.md#p-005) |

## P-001

### 概述与版本

近期窗口内的原始消息已经直接进入模型输入，其对应 Note 应从本次记忆视图排除。MVP-1 修复前，排除键虽然被计算出来，却无法命中写入映射，导致近期回合再次通过记忆注入。当前状态为已解决，修复及用户 C 子项实测均发生于 2026-11-27，修复属于当前 MVP-1 工作树，尚未在本文对应到独立提交。

### 案例与实现

同一 profile、同一会话，默认 `RecentTurns=4`。先发送“请记住：C_DEDUP_1127 的测试端口是 9731，请只回复已记录”，再问“上一条测试端口是多少，只回答数字”。第一回合仍在近期窗口，应该以近期原文提供，而不经 memory 再提供一次。修复前的两次 C 失败日志是另一组历史观测，不与后续独立标记测试强行对应同一 UID。

写入链路为 `session.messages → completed_units → clean_message → unit_key`；读取链路经过 `Session.get_history()` 后，再计算排除键。键包含回合序号与规范化消息的 SHA-256。

相关代码：[bridge.py](../nanobot/agent/flexamem/bridge.py) 的 `clean_message/unit_key/completed_units/render_request`、[manager.py](../nanobot/session/manager.py) 的 `Session._history`、[worker.py](../nanobot/agent/flexamem/worker.py) 的 `Engine.render`。

```python
# bridge.py：当前键生成规则
data = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
return f"{ordinal}:" + hashlib.sha256(data.encode("utf-8")).hexdigest()

# worker.py：排除键必须真正命中来源映射
excluded_ids = {uid for key, uid in current.get("units", {}).items() if key in exclude}
view = self._subset(store, set(store.order) - excluded_ids)
```

修复前的 `Session._history` 丢失运行上下文元数据，content 中却仍有 Runtime Context 后缀。读取侧无法精确剥离后缀，导致哈希不同。这是已定位的适配错误，不是向量检索质量问题。

### 证据

证据来源为 README 已保存的 C 故障定位与修复验收记录；本次只迁移结论，没有重跑模型。

| 观测项 | 修复前第 1 次 | 修复前第 2 次 | 修复后独立标记实测 |
|---|---|---|---|
| notes_available | 10 | 11 | 12 |
| excluded_recent | 0 | 0 | 1 |
| excluded_recent_ids | 当时未记录该字段 | 当时未记录该字段 | `[u12]` |
| memory | 近期记录仍进入视图 | 近期记录仍进入视图 | 不含 u12、C_DEDUP_1127、9731 |

当时只读定位还发现现有 12 个回合的读写键全部不同，差异来自用户文本中多出的 235 字符 Runtime Context 后缀。修复后的具体代码和离线/实测验证见 solution。

### 修改方向与验收条件

保留历史投影中的运行上下文元数据，统一读写规范化，避免按字符串标签粗暴截断用户文本。验收必须同时检查“排除键命中 UID”和实际注入 memory。窗口移出后恢复、重启与跨会话行为分别记录证据，不能从这一项实测自动推定全部通过。

## P-002

### 概述与版本

MVP-1 的 D 案例中，Atlas 完整手册保存于历史原文，但相关原文/片段没有被单独展开。memory 展开了与问题无关的 u13、u15，并截取 u5 的学习测试内容；Atlas 仅以短事实出现在跨主题合并摘要。该现象已确认，候选排名与最终跳过原因仍待定位，状态为待定位。

### 案例如何实现

1. 使用 `MemoryMVP` profile，启动参数 `MemoryTokens=1000`、`RecentTurns=4`，其余模型配置沿用当时 profile。
2. 要求生成约 2500 字的虚构 Atlas 运维手册，包含部署、日志、备份、监控和排障，并植入 `/atlas-health-58`、备份保留 19 天、升级代号 `CEDAR-482`。这是生成要求，不表示最终文档已被验收到 2500 字。
3. 助手调用文件工具写入 `workspace/atlas-ops-manual.md`；工具调用及其正文作为该完整对话回合的一部分保存。之前只读检查对应 Note 为 u14，原始记录约 6296 tokens，数字包含对话/工具结构，并非纯手册正文 token 数。
4. 依次完成 Java 接口、Redis、数据库索引、HTTP、单元测试共 5 个无关回合，每轮等待完成。
5. 第 7 回合询问三个植入值，此时生成手册的回合已移出最近 4 个完整历史回合窗口。完整提问逐字文本未另行冻结，不将此流程视为可逐 token 重放的 benchmark。
6. 对照工具调用前后的请求 memory、Show-Memory、工具执行和最终答案，分别判断记忆命中与外部文件取证。

### 相关实现与代码

[worker.py](../nanobot/agent/flexamem/worker.py) 当前构造：

```python
method = FlowMethod(store=view, evolve=False, zoom=300, split=0.3,
                    link_discount=0.5, workers=2)
```

[renderer.py](../../Flex-Amem/src/flexamem/render/renderer.py) 先为历史概览分配额度并按需合并，再按候选顺序尝试放入完整原文，放不下则尝试片段。以下为实际逻辑摘录，省略中间上下文：

```python
while hc > h_perm and ms.merge_step(store):
    hc = hist_cost()

for u, s in cands:
    if u not in visible:
        continue
    d = delta(u)
    if not fixed and d <= room:
        chosen.append((u, 2))
        room -= d
    elif excerpt is not None and (d := ex_delta(u)) <= room:
        chosen.append((u, 1))
        room -= d
```

[merge.py](../../Flex-Amem/src/flexamem/memory/merge.py) 的 `_pick` 从时间顺序中选择同层的相邻节点，每组最多 4 个，不按项目或文档主题划分。`merge_step` 保留 children 引用，所以合并历史概览不等于删除底层原文。合并状态可在视图签名一致时复用，后续增大预算不会自动还原原来的顶层结构。

[writer.py](../../Flex-Amem/src/flexamem/memory/writer.py) 的 `flow_embed_text` 使用 short、desc、keywords、tags 构造笔记检索表示；当前适配没有启用 full_embed。全文片段恢复是另一阶段，不等于每个文档章节已经独立参与第一阶段候选召回。

### Show-Memory 证据

以下摘录自已存在的 D 请求，非本次重新运行结果。日志的最后一条会随实验变化，因此后附冻结的原始请求摘录。

```text
allowance           : 1000
merges_before       : 5
overflow_dropped    : 0
dip                 : False
room_left           : 65
tokens              : 931
n_expanded          : 3
n_hist_shown        : 1
merges              : 5
merge_depth         : 2
n_top               : 1
expanded            : [u15, u13]
n_notes             : 16
excerpted           : [u5]
raw_tokens          : 188
excerpt_tokens      : 480
notes_available     : 16
excluded_recent     : 4
excluded_recent_ids : [u16, u17, u18, u19]
pruned              : 0
latency_s           : 4.031
input_tokens        : 12172
input_budget        : 1039360
```

实际 memory 的合并段同时包含 Orion、学习测试建议、Lumen、C_DEDUP 和 Atlas；Atlas 相关英文原文摘录为：

```text
Atlas ops manual saved to `E:\HKUSchool\NLP\Project\MemoryMVP\workspace\atlas-ops-manual.md`; planted values: health path `/atlas-health-58`, backup retention 19 days, escalation codename `CEDAR-482`.
```

| 证据 | 可以得出的结论 | 不能得出的结论 |
|---|---|---|
| allowance=1000，tokens=931 | memory 满足配置预算 | 模型总上下文已满 |
| expanded 不含 u14，excerpted 仅含 u5 | Atlas 没有单独展开，u5 片段并非手册 | Atlas 必然没进入候选集 |
| 合并段含三个植入值 | 三个值已经通过 memory 进入上下文 | 三个值完全靠 read_file 才获得 |
| merges_before=5，merges=5 | 该请求复用了已有合并 | 该请求新做了 5 次合并 |
| overflow_dropped=0 | 没有额外丢弃顶层历史块 | 所有相关证据都被恢复 |
| 原文约 6296 tokens | 1000 预算下无法完整展开该记录 | 相关证据片段一定也放不下 |

### 预计修改方向与验收条件

先完成 P-003 诊断，确认是召回、排序、片段生成、可见性过滤还是成本选择导致。然后分别评估长文档章节子索引、关键词与向量混合召回、重排、高相关证据优先分配预算；跨主题合并策略作为单独实验变量。保留完整历史单元，子块携带父记录及原文位置，避免为分块破坏来源溯源。

使用相同初始数据分别运行 1000 token 与较大预算，不能连续复用已变更的合并状态作为公平对照。验收看相关章节/证据是否进入 memory、无关展开是否减少、预算是否满足，并与未修改基线比较；算法尚未修改，不预填改善结果。

## P-003

### 概述、案例与证据

发现于 MVP-1 的 Atlas D 案例，状态为待修复。当前 Show-Memory 能展示最终 expanded/excerpted 和预算，但不能解释为什么选择这些记录；因此 P-002 还无法精确归因。

实现位置：[bridge.py](../nanobot/agent/flexamem/bridge.py) 的请求日志、[worker.py](../nanobot/agent/flexamem/worker.py) 的 render 返回值、[renderer.py](../../Flex-Amem/src/flexamem/render/renderer.py) 的 `candidates/select/_finalize`。

```python
# renderer.py：当前候选分数只在内部计算
ranked = sorted(sims, key=lambda u: -sims[u])
score = {u: sims[u] for u in ranked[:TOP_K]}

# bridge.py：现有日志保存预算、排除键、memory 和最终 stats
"excluded_unit_keys": excluded,
"memory": text, "stats": result.get("stats", {})
```

Atlas 日志最终只有 `[u15,u13]` 和 `[u5]`，缺少 query、完整候选排序、直接命中/关联来源、候选成本及跳过原因。不能从结果反推出 u14 的原始分数或排名。本项是诊断缺口，不等同于算法根因。

### 预计修改方向与验收条件

增加可选诊断输出：请求标识、用于检索的 query、候选 UID/排名/分数/来源、full/excerpt 增量成本、访问候选时的剩余额度、选择级别、未选择原因，以及最终预算校正移除的候选。query 默认可能含用户文本，应仅在明确的实验诊断配置下记录，不复制密钥或完整模型配置。

先独立增加日志，不改变候选顺序、预算和最终 memory。验收要求能完整解释 Atlas 的选择路径，并在固定输入及确定性外部依赖下核对诊断开启前后的结果一致。具体实现尚未开始。

## P-004

### 概述、案例与证据

发现于 MVP-1 的 D 验收，状态为待验证。Atlas 三个值最终回答正确，但该回合同时调用 `read_file` 读取手册。现有测试证明的是允许工具参与的集成行为，纯记忆恢复能力尚未独立验收。

相关实现：[bridge.py](../nanobot/agent/flexamem/bridge.py) 的 `render_request` 在每次模型请求前组合 `prefix + memory + recent`；工具返回结果属于当前执行过程，因此工具前与工具后的完整请求不同。README 的 D 记录确认 u20 含 `read_file`；本次保存的两个请求输入量分别为 8037 与 12172，memory 均为 931 tokens，不能只根据输入量增加就反推具体工具执行，工具类型证据来自此前对 u20 的核对。

```python
prepared = prefix + memory + recent
measured, source = estimate_prompt_tokens_chain(provider, model, prepared, tools)
```

### 预计验证方向与通过条件

从相同初始状态做两组：正常工具集成测试；限制外部取证的纯记忆测试。后者必须限制 read_file、exec、子代理等所有能够重新读取手册的路径，而不仅在提示词里要求“只靠记忆”。问题中不重复答案；读取阶段近期窗口和其他来源中不能意外携带目标答案。每组使用隔离副本，避免前一组答案回写成为后一组的新证据。

联合记录问题、实际 memory、证据来源、工具调用、回答和预算。允许摘要正确提供三个值，但若验收目标是“长文档片段恢复”，需另问未在原始提示或短摘要中出现、只能从正文定位的细节。最终答案正确、摘要恢复、片段恢复分别计分。未完成该对照前，不标纯记忆通过。

## P-005

### 概述与案例

MVP-1 E 测试中，删除 Orion 源会话后仍能回答端口，曾被怀疑是来源清理失败。现有记录确认另一个存活的 Lumen 会话中，助手也复述了 Orion 配置。后来用户采用单一来源的独立标记，确认删除后没有记录。本项状态为已澄清，不作为已修复的算法缺陷。

### 相关代码与证据

[worker.py](../nanobot/agent/flexamem/worker.py) 的清理依据来源会话及 generation，不依据事实内容匹配所有副本：

```python
for session, source in list(extra["sources"].items()):
    if live.get(session) != source["generation"]:
        removed.update(source["units"].values())
        del extra["sources"][session]
store = self._subset(self.store, set(self.store.order) - removed)
```

用户当时 Show-Memory：`pruned=9`、`notes_available=12`、`excluded_recent=0`、`tokens=942`、`expanded=[u17,u19]`、`excerpted=[u20]`。这证明有 9 个来源 Note 被清理，并不证明所有同内容副本消失。README 已记录重新构建的摘要仍含其他有效会话复述的 Orion 信息。

独立标记 E 测试的通过依据为用户反馈“删除后确实没有记录”，没有附该次新的 Show-Memory/快照，因此不虚构其 pruned 数量、UID、标记原文或底层全量审计结果。

### 后续方向与验收边界

适配验收继续使用独立标记、单一来源，从干净查询会话检查来源清理。proposal 的事实级撤回、派生副本失效和证据依赖传播超出当前来源删除语义；真正实施时另立编号，关联本项，不将本项的澄清冒充事实撤回已经实现。现有日志和工作区文件不属于此次会话来源 Note 的删除范围。

## 附录：证据保存与后续新增格式

Atlas 历史请求摘录见下方冻结证据；C/E 的历史结果引用本目录 README，当时未保留的原始输出不补造。本次仅新增问题追踪与证据摘录，不运行模型，不改变记忆算法或实验 profile。

新增问题使用以下字段，并同步更新总表和 solution：

```text
P-下一编号：标题
发现版本/日期；当前状态；类型；修复版本或工作树；关联问题
概述：预期行为、实际行为、影响
案例：profile、配置、输入、操作顺序、预期结果
实现：数据流、文件、函数、实际代码摘录
证据：原始日志/Show-Memory/快照定位、关键数值、观测日期
结论边界：已确认事实、待验证假设
预计修改方向：候选方案、优先级、依赖
验收条件：如何复现旧问题、如何验证改善及回归
版本跟踪：版本、状态变化、证据及对应 solution
```

## Atlas D 冻结证据（2026-11-27 整理）

来源：`Project/MemoryMVP/workspace/.flexamem/requests.jsonl`。以下直接提取既有 JSONL 记录，未重新调用模型。SHA-256 对原始行文本的 UTF-8 字节计算，不含行末换行，用于识别该历史记录。此处不复制密钥、模型配置或完整会话数据库。

### 原始第 23 行：input_tokens=8037

行 SHA-256：`030c120789a95c059f8db7fc21528e1e9313dc824a79682b096e26c8be26d620`。

```json
{
  "session": "websocket:cd45fc80-352d-4e4a-96ab-6bb80e147b55",
  "allowance": 1000,
  "input_tokens": 8037,
  "input_budget": 1039360,
  "counter": "tiktoken",
  "excluded_unit_keys": [
    "2:6a41b61d72c6e71d516634f40feb46b62280ae555871fc7f7e14ee0e6aa0c289",
    "3:b81beb802d312a7278f1640a8fd931295814b33c206fd762b05af2d94f8928d5",
    "4:f96e2377fd669d2f57fb805c915e41b8cf19bddd2e918029f03697c5148fab5f",
    "5:7adb34e80c007e0cead18da861645fe195240618034f78ce3a5d8145d28a63dd"
  ],
  "stats": {
    "merges_before": 0,
    "overflow_dropped": 0,
    "dip": false,
    "excerpt_raw_fits": 0,
    "room_left": 65,
    "tokens": 931,
    "n_expanded": 3,
    "n_hist_shown": 1,
    "merges": 5,
    "merge_depth": 2,
    "n_top": 1,
    "expanded": [
      "u15",
      "u13"
    ],
    "n_notes": 16,
    "excerpted": [
      "u5"
    ],
    "raw_tokens": 188,
    "excerpt_tokens": 480,
    "notes_available": 16,
    "excluded_recent": 4,
    "excluded_recent_ids": [
      "u16",
      "u17",
      "u18",
      "u19"
    ],
    "pruned": 0,
    "latency_s": 15.5
  }
}
```

该行的实际 memory 原文（完整保留，无人工改写）：

````text
[u0–u15 · 2026-11-27T10:04:41.225873 … 2026-11-27T11:19:48.101770 · condensed] 2026-11-27: Orion deployment confirmed at port 9237 via `python serve.py --port 9237`; health check `curl http://localhost:9237/health`; busy-port checks `netstat -ano | findstr 9237` (Windows) or `lsof -i :9237` (macOS/Linux); deps/DB/env unknown. User chose zero-basis testing: follow project first, add one happy-path test per feature, 5 min/day; after it runs, test 3 interfaces within a week else copy-paste; avoid early Mock and Orion+Spring Boot simultaneously. Lumen confirmed at port 8462, `python lumen.py --port 8462`; no conflict with Orion. C_DEDUP_1127 test port recorded as 9731. Atlas ops manual saved to `E:\HKUSchool\NLP\Project\MemoryMVP\workspace\atlas-ops-manual.md`; planted values: health path `/atlas-health-58`, backup retention 19 days, escalation codename `CEDAR-482`.

[u5 · 2026-11-27T10:11:24.498526 · turn 6, starts at message 10 · excerpt] 用户问能否先跟跑项目、学到测试再补测试。助手同意，主张并行极轻量：每跑通一个功能点补 1 条 happy path 测试（如用户注册 curl 验证转测试），每天 5 分钟；项目跑通后一周内必须给 3 个接口补测试，否则是复制粘贴。跟跑期练可见输出、读报错日志、记 TODO（重复邮箱、负数订单、并发超卖）；有 src/test 先读 XxxTest.java 仿写。忌追覆盖率、早上 Mock、同时跟 Orion 与 Spring Boot。
[... 1 turn omitted]
{"content": "可以，而且对你现在的情况来说，**这可能是更合适的顺序**。\n\n测试脱离真实代码是学不会的。你去看 JUnit 文档，全是 `assertEquals(4, calculator.add(2,2))` 
[...]
Mock，就是把**你已经手动做过一遍的验证**固化成代码。\n\n## 前提二：设一个明确的截止点\n\n“学到测试了再补”的真实结局是“永远不补”，因为项目永远有下一个模块。给自己一个硬性规则：\n\n> **项目跑通后一周内，必须回头给 3 个接口补测试。补不出来，说明前面的跟跑是复制粘贴，不是学习。**\n\n这条规则本身就是一种自检。\n\n## 跟跑期间，这三件事你其实已经在“学测试”了\n\n不用写代码，但都是测试的前置能力，而且现在就能练：\n\n**1. 每一步都要有可见的输出。** 不要“代码贴完 → 直接跑下一个模块”。改完一处就 `curl` 一次、看一次返回、查一次数据库。这个动作和写 `assertEquals` 是同一件事，只是手工版。\n\n**2.
[...]

[u13 · 2026-11-27T11:09:55.334216 · turn 2, starts at message 2 · full record]
{"content": "上一条测试端口是多少？只回答数字。", "role": "user"}
{"content": "9731", "role": "assistant"}

[u15 · 2026-11-27T11:19:48.101770 · turn 2, starts at message 6 · full record]
{"content": "用一句话解释 Java 接口。", "role": "user"}
{"content": "Java 接口是一份“能力契约”：它只声明“能做什么”（方法签名、常量），不规定“怎么做”，让不同实现类各自提供具体逻辑，调用方只依赖契约而不依赖实现。", "role": "assistant"}
````

### 原始第 24 行：input_tokens=12172

行 SHA-256：`ed346cf69764676c1d17537be89d2b704b788a732c3cbea1f4ba9a8072aa8295`。

```json
{
  "session": "websocket:cd45fc80-352d-4e4a-96ab-6bb80e147b55",
  "allowance": 1000,
  "input_tokens": 12172,
  "input_budget": 1039360,
  "counter": "tiktoken",
  "excluded_unit_keys": [
    "2:6a41b61d72c6e71d516634f40feb46b62280ae555871fc7f7e14ee0e6aa0c289",
    "3:b81beb802d312a7278f1640a8fd931295814b33c206fd762b05af2d94f8928d5",
    "4:f96e2377fd669d2f57fb805c915e41b8cf19bddd2e918029f03697c5148fab5f",
    "5:7adb34e80c007e0cead18da861645fe195240618034f78ce3a5d8145d28a63dd"
  ],
  "stats": {
    "merges_before": 5,
    "overflow_dropped": 0,
    "dip": false,
    "excerpt_raw_fits": 0,
    "room_left": 65,
    "tokens": 931,
    "n_expanded": 3,
    "n_hist_shown": 1,
    "merges": 5,
    "merge_depth": 2,
    "n_top": 1,
    "expanded": [
      "u15",
      "u13"
    ],
    "n_notes": 16,
    "excerpted": [
      "u5"
    ],
    "raw_tokens": 188,
    "excerpt_tokens": 480,
    "notes_available": 16,
    "excluded_recent": 4,
    "excluded_recent_ids": [
      "u16",
      "u17",
      "u18",
      "u19"
    ],
    "pruned": 0,
    "latency_s": 4.031
  }
}
```

该行 memory 与上一条完全相同，不重复贴出。两个请求的展开结果和 memory 相同，但完整输入量、合并前计数及耗时不同，具体以各自 stats 为准；工具调用的归因另见 P-004 的来源边界。
