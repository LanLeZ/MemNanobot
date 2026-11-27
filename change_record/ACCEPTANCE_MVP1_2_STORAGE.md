# MVP-1.2 存储阶段人工验收

本轮验收的是“原文覆盖、Unit/Note、长期条目、Wiki 接口、可靠整理”，真实模型生成内容还需要你核对。现有 Dream 报告可以看关系与证据；Unit 和长期条目的完整验收使用下方只读检查命令。不要把新会话的一次回答正确，或图上多了一条线，作为整个存储阶段通过的依据。

## 1. 启动与查看方式

停止旧网关后，在 nanobot 目录用原先的 MemoryModel、MemoryBaseUrl、JsonMode、TokenField 启动，沿用原 ProfilePath 可以直接升级。测试建议使用独立 ProfilePath，避免测试偏好进入日常 USER/SOUL；独立 profile 首次使用需准备相应模型缓存，按原步骤使用 -DownloadModels。本实现不会替你修改现有 profile 或会话数据。

以下参数加到你原来那条 start-mvp.ps1 命令后即可，其他模型/API 参数保持原值。快速验收把尾部等待缩短、分组阈值提高，方便观察几个小回合组成一个 Unit；生产默认仍为 1000/2000 tokens、60 秒 idle、8 Notes/900 秒 Dream。

```powershell
# 在原启动命令后追加这些参数，不要单独执行下面这一行：
-EnableDream -UnitTokens 4000 -UnitMaxTokens 6000 -UnitIdleSeconds 15 -DreamNotes 2 -DreamWaitSeconds 30 -RecentTurns 1
```

例如原先使用 DeepSeek 的 json_object/max_tokens 时，完整命令结构如下；将尖括号内容替换为你正在使用的值，不要照抄占位符：

```powershell
.\change_record\start-mvp.ps1 -MemoryModel '<原模型名>' -MemoryBaseUrl '<原地址>' -JsonMode json_object -TokenField max_tokens -ProfilePath 'E:\HKUSchool\NLP\Project\MemoryMVP12Acceptance' -EnableDream -UnitTokens 4000 -UnitMaxTokens 6000 -UnitIdleSeconds 15 -DreamNotes 2 -DreamWaitSeconds 30 -RecentTurns 1
```

打开原来的 WebUI 地址（启动器端口 8766）。以下命令在另一个 PowerShell 终端执行，workspace 必须对应你实际启动的 ProfilePath；inspect 是只读脚本，不会调用模型，也不要求安装 Flex 依赖。

```powershell
Set-Location 'E:\HKUSchool\NLP\Project\nanobot'
$testWorkspace = 'E:\HKUSchool\NLP\Project\MemoryMVP12Acceptance\workspace'
& '.\.venv\Scripts\python.exe' '.\change_record\inspect_storage.py' --workspace $testWorkspace
# 查看某张普通 Note 的原文、摘要和工具链；u0 换成上条输出实际 UID：
& '.\.venv\Scripts\python.exe' '.\change_record\inspect_storage.py' --workspace $testWorkspace --uid u0
```

inspect 输出是当前落盘快照；删除后先等待后台处理完成再检查。主要字段：sources.open_turns/open_turn_keys 是持久尾部；units.turn_keys 是封口覆盖；status=written 表示 Note 已成功落盘；writer_cursor 不能跳过失败缺口；records 包含长期正文、版本及 source_refs；note_meta 保存 relevant_wiki；longterm.projection.pending=false 且 applied=version 表示文件投影追上快照。可使用以下方式在 PowerShell 中筛选，中文输出如显示异常请在支持 UTF-8 的终端执行。

```powershell
$report = (& '.\.venv\Scripts\python.exe' '.\change_record\inspect_storage.py' --workspace $testWorkspace) | ConvertFrom-Json
$report.units | Format-Table uid,session,status,reason,tokens,attempts
$report.records | Format-Table target,scope,key,version,status
$report.longterm | ConvertTo-Json -Depth 10
```

## 2. 每项新增功能如何单独验收

每次发消息都等待回答完成；检查短回合分组时尽量让回答不超过一句话、快速连续发送，避免在两次消息间超过 15 秒，或先发送完后手动 /dream 封口。如果回答本身很长，提前达到 token 目标而分成多个 Unit 是正常行为。

| 功能 | 操作 | 通过标准 |
|---|---|---|
| 短回合分组 | 新建一个测试会话，连续发 3 条普通短问题，要求每次一句话回答，未使用“请记住”等词；完成后发 /dream | 一个 written Unit 的 turn_keys 可包含 3 个键；普通 Note 数量等于 written Unit 数量；没有把 3 个 Unit 压成一张 Note |
| 不活跃尾部 | 另建会话，只问一个普通小问题；等回答完成后不再发言，等待约 15 秒加至多 10 秒扫描时间及 writer 用时 | 即使不回到该会话，open_turns 最终为 0，新增 written Unit，reason=idle |
| 停机/重启 | 普通短回合完成、尚在 open 时正常停止网关，再启动相同 profile；也可在隔离测试进程上关闭进程模拟异常退出 | 正常关闭会尝试 flush；异常退出后由已提交 SQLite 历史/open 状态恢复；相同回合不重复写，原 UID 不变 |
| 工具链与提示词 | 让 AI 写一个测试文件再读取，确认回答完成；/dream 后 inspect 对应 UID | raw 内工具调用、参数、tool_call_id、结果、最终回答均保留；short/desc 应说明有意义的动作与结果，失败不得写成成功；摘要措辞需要人工核对 |
| 前台 pending 保留 | RecentTurns=1，连续发几条短问答形成 open Unit，在下一条问题中追问第一条细节 | requests.jsonl 显示旧原文范围仍随前台发送、没有未归档缺口；若总预算容不下，明确报错而不是悄悄丢弃。此项也有确定性代码测试，不必靠答案猜测 |
| USER/SOUL 分工 | 明确说“请记住，今后所有对话请用中文回答”；另说“长期规则：以后都先核对工具结果，再宣告操作成功”；执行 /dream | USER 是沟通偏好，SOUL 是明确跨任务行为规则，分别有用户原文引用；“这次用英文”不会被无条件固化为长期偏好 |
| MEMORY/Wiki 分工 | 提供跨任务共享服务事实，再提供明确项目 A/B 接口知识；/dream | 全局稳定服务事实可写 memory 条目；项目接口写 Wiki，MEMORY.md 不变成项目全文；有 Wiki 时 MEMORY 仅含短索引入口 |
| Wiki 更新与接口 | 提供同项目同接口的新版本并明确纠正旧值；/dream | 同主题复用 wiki_id、version 增加，普通 Note 全部保留；note_meta.relevant_wiki 指向稳定 ID 并保存链接时版本和证据 |
| 定时/数量/手动 | 不发 /dream，积累 2 张新 Note，或让最早待处理内容等待 30 秒；也可手动发送 /dream | 出现 committed 批次及对应游标/条目；无新范围时不持续调用模型。手动 /dream 会先封口尾部；有限批次不是一次处理全库 |
| 来源删除/reset | 通过 WebUI 删除一个测试来源会话，或用界面的重置操作 | 等后台完成后，旧 generation 的普通 Note/队列/关系被清理；依赖其证据的自动记录撤销、相关 Wiki 接口移除；独立来源仍在，块外人工文字仍在 |
| 有界 writer、失败重试、投影恢复 | 查看 units 的 attempts/error 与 longterm.projection 状态；不要为手工验收改真实密钥或故意损坏正式快照 | 这几个故障路径已由 test_storage_worker.py/test_flexamem_storage.py 注入 provider、落盘、文件错误验证；失败保留范围/游标，恢复后补做且不重复写 |

程序显式范围由 session.metadata.memory_scope 提供，本轮没有新增设置界面，也不会仅凭“我换个话题”做语义切分。自然语言分组合理性和 Wiki 同主题 key 的模型稳定性需要记录实际输出，不能只看测试通过数量。

## 3. 整体场景：Atlas-12 项目 A/B 模块

这一组同时验收跨会话卡片、工具证据、长期偏好、Wiki 版本和清理。只使用测试项目名与测试文件，每条等回答完成。A/B 的关系是否成立，必须回到原文核对；本轮不要求回答中点亮证据图。

1. 会话 A 连续发送以下三条，要求每次最多一句话回复。之后在这个会话发送 `/dream`，或保持不活跃等尾部封口。

   - “验收项目 Atlas-12：A 模块是库存服务，确认端口 9237。请只用一句话确认，不调用工具。”
   - “Atlas-12 补充：A 模块只提供 GET /stock，返回字段 available 是整数。请只用一句话确认。”
   - “请把 Atlas-12 的上述 A 模块接口写入工作区 atlas12-a-test.txt，再读取该文件核对；最终只报告核对结果。”

2. inspect 找到会话 A 的 Unit/Note，记录 UID 和 turn_keys。它们应保存所有实际消息和工具链；短回合若未触发 token/idle 边界应能合在一个 Unit。若因等待工具或回答过长产生多个 Unit，核对分界 reason，不以“必须恰好一张”掩盖真实边界。

3. 新建会话 B，分别发送：“Atlas-12：B 模块是下单服务，需要调用 A 模块 9237 端口的 GET /stock，并检查 available 大于 0。请只用一句话确认。”、“Atlas-12：B 必须在扣减库存前检查 A 的结果，失败时不能说订单成功。这个接口依赖已经确认，请只用一句话确认。”。随后在会话 B 发 `/dream`。

4. 查看 Dream 报告及 inspect：A/B 的普通 Note 都还在；关系审查若标记 related，双侧证据必须指向 Atlas-12 的 A/B 接口，而非仅因“都是编程”连线；长期 records 应出现有 Atlas-12 范围和原文证据的 Wiki；A/B 对应的 note_meta.relevant_wiki 有稳定 Wiki ID。Wiki 不应作为多出来的普通 Note 进入 notes 计数。有限批次未覆盖全部时，再执行 /dream 或等待下一轮，记录游标而非反复制造新消息。

5. 在任一会话依次发送：“请记住：今后所有对话请用中文回答，这是长期沟通偏好。”、“请记住这条长期规则：以后都先核对工具返回，确认成功才能宣告操作完成。”、“全局共用的档案服务名为 RecordHub，服务协议版本固定为 v3。这是各项目共用的服务事实，不是我的个人资料或你的行为规则，请长期保留。”。发 `/dream`，查看 USER/SOUL/MEMORY 各自 target 和 source_refs；查看工作区对应 Markdown 的自动块。人工原有文字必须仍在；没有支持的新内容时允许不更新，但有明显声明却一直遗漏需要记录为提取问题。

6. 在 B 会话发送：“Atlas-12 接口确认更新：A 模块端口由 9237 改为 9240，GET /stock 和 available 字段不变。请纠正这个项目的 Wiki 知识。”。发 `/dream`，核对同主题 wiki_id 和 version；旧普通 Note 的 raw/short 不改，新普通 Note 有新端口原文，Wiki 当前正文与旧版历史可区分。若模型另起 key 造成重复，记录原输出，这是本轮真实模型稳定性待验项。

7. 正常停止并重新启动相同 profile，再 inspect。旧 UID、Unit 覆盖、Wiki ID/版本不变；没有再次生成相同普通 Note；未完成投影继续补做。新建会话 C 可以询问 A/B 关系来观察现有检索，但回答质量与回答证据图不属于这轮存储验收通过条件。

8. 在 WebUI 删除会话 A，保持 B。等待后台完成后 inspect：A 的普通 Note 和关联边消失，依赖 A 证据的自动内容撤销；B 的原文、独立规则/偏好和其他旧来源保留。若同一 Wiki 依赖多来源，其中一个失效会保守撤销整个自动条目，后续可由 B 的存活原文重新提取，这种短暂撤销属于预期。不要期待系统自动删除人工块外曾手写的内容。

整体通过标准：每个完成回合有且只有一个有效归属；written Unit 与新增普通 Note 一一对应；原文/工具证据能回查；USER/SOUL/MEMORY/Wiki 职责合理；Wiki 接口稳定且普通 Note 不被覆盖；重启和删除不会重复提交或保留失效自动证据。本轮不要求图扩展召回、Wiki reader 展开或回答中的证据高亮。

## 4. 记录结果

请记录实际 ProfilePath、模型名/API 格式、启动阈值、会话键/UID、Unit reason 和回合数、Wiki ID/版本、投影状态、原文与提取差异、删除前后截图或 inspect 输出。涉及不合理摘要、错误长期偏好、Wiki 重复 key 或不恰当关联时，把具体原文和 UID 补充到 problem.md；本轮自动测试不代表这些真实模型语义问题已经解决。
