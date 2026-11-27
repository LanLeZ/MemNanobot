# MVP-1.2 存储实现与检查记录

2026-11-27 人工验收补充：发现并修复 P-006（json_object 字段不匹配及 /dream 漏报 writer 失败），详情见 problem.md / solution.md。修复后本轮执行 worker/存储/Dream worker 30 项及主进程分组 5 项回归通过，真实模型恢复待重启确认。下方 145 项为此前基线检查，不计为本次重新全量运行结果。

日期：2026-11-27。代码实现及离线可行性检查已完成；本报告中的模型行为来自确定性替身，没有调用用户真实模型 API、修改正式 profile、运行真实数据迁移或宣告人工验收通过。

## 1. 改了什么

| 文件 | 职责 |
|---|---|
| nanobot/agent/flexamem/storage_worker.py | 完整回合按 token/范围/空闲/显式请求分组，持久 open 与 sealed pending，单调 UID，旧 Note 过渡，独立 writer 批量提取、按序链接提交及缺口重试 |
| nanobot/agent/flexamem/longterm_worker.py | 原文批量提取长期记录，证据位置/作者/引文校验，稳定 ID/版本，Wiki 及 episode 元数据，来源撤销、有限文件投影和持久补做 |
| nanobot/agent/flexamem/bridge.py | 新阈值、启动扫描、重启恢复、停机 flush、pending 原文/整段 Unit 上下文保留、投影失败时阻止过期画像注入 |
| nanobot/agent/flexamem/worker.py | 同一 worker/快照接入分组、状态、投影操作；复用原检索与来源清理；group Note 在 recent 排除时匹配其回合键 |
| nanobot/agent/flexamem/dream_worker.py、dream.py | 延续调度/有限批次/线程计算/原子提交/依赖复核；增加数量与等待触发、长期提取和独立游标、手动尾部封口；长期提取失败不回滚已完成关系任务 |
| nanobot/agent/loop.py | 只增加启动 Flex 后台扫描的生命周期调用，继续使用原关闭路径 |
| nanobot/templates/agent/flex_writer.md、flex_longterm.md | writer 工具行为概括规则；长期记录分类、证据及人工文件边界；仍复用上游 writer.py，不修改 Flex-A-Mem 检索算法 |
| change_record/start-mvp.ps1 | 开放 UnitTokens/UnitMaxTokens/UnitIdleSeconds/WriterWorkers/DreamNotes/DreamWaitSeconds，保留原启动方式及 Dream 开关 |
| change_record/inspect_storage.py | 标准库只读快照检查，按需查看指定 UID 原文、open/Unit 状态、长期证据、Wiki 接口与关系，不调用模型 |

主存储仍是原 Flex snapshot format=1，新状态分别位于 extra.storage/schema=2 和 extra.longterm/schema=1。Wiki 是该统一后端中的类型化记录，access_policy=linked_only，不伪装成用户对话 JSONL，也不加入普通 dense/hybrid Note 索引。episode 的新增属性位于 longterm.note_meta[uid]，未改上游 Note 类型。

## 2. 新功能专项测试

以下 15 项在 change_record/test_storage_worker.py，运行真实 Engine/NoteStore、writer 接口、链接及 gzip 原子持久化，仅模型、向量和 tokenizer 使用明示替身；不是检索质量或模型成本实验。

| 测试函数（省略 test_） | 保护的行为 |
|---|---|
| group_short_turns_keep_tools_and_exact_coverage | 短回合合并、原始工具链、覆盖范围、一 Unit 一 Note、幂等 |
| target_soft_max_and_oversize_do_not_split_turns | token 目标、软上限、超大完整回合不截断 |
| idle_tail_restart_explicit_scope_and_generation_boundaries | 持久尾部、重启、idle、显式请求、程序范围边界及 reset |
| mvp10_migration_keeps_old_uid_raw_and_starts_new_boundary | 旧 Note 的 UID/raw/摘要保留，从新增回合开始分组 |
| writer_failure_keeps_raw_and_cursor_cannot_skip_gap | provider 失败保留原文及重试状态，不越过缺口提交 |
| snapshot_write_failure_leaves_recoverable_sealed_queue | Note 保存失败后仍可恢复已落盘 Unit，不错误推进 |
| batch_writer_runs_independent_units_concurrently_in_source_order | 两个 writer 确实并发、输入不混合、提交顺序稳定 |
| longterm_profiles_wiki_versions_and_linked_only_storage | USER/SOUL/MEMORY/Wiki 分类输出、稳定 Wiki ID/版本及相关接口，不进入普通索引 |
| invalid_profile_evidence_is_rejected_and_can_retry | 不接受助手发言作为用户规则证据，失败保留长期游标，修复后重试 |
| repeated_behavior_is_not_a_permanent_preference | 非明确长期要求不强制写成永久偏好，允许无更新 |
| projection_preserves_human_blocks_retry_and_delete_cleans_derived_text | 保护人工块、文件错误后的补做、MEMORY/Wiki 分工、删除后的正文及旧版清理 |
| automatic_threshold_timer_and_empty_run_avoid_model_calls | 阈值之前不调用模型，最长等待触发，无任务不调用模型 |
| source_reset_while_model_runs_cannot_commit_old_derived_entries | 模型算完但提交前来源 reset 时，拒绝提交失效结果 |
| deleted_prior_wiki_context_invalidates_a_new_unit_calculation | 即使新 Unit 仍有效，作为模型参考的旧 Wiki 来源删除后，也拒绝旧计算并移除待提交输入中的失效文本 |
| overall_mvp10_to_cross_session_cards_profiles_and_source_cleanup | 整体离线场景：旧 Note→A 工具会话→B 会话→关系/画像/Wiki→重启→原检索→删除 A，保留独立来源 |

以下 4 项在 tests/agent/test_flexamem_storage.py，运行主进程真实 adapter，worker 回复使用替身：

| 测试函数（省略 test_） | 保护的行为 |
|---|---|
| pending_and_partially_recent_units_keep_entire_raw_range | pending 原文和重叠近期 Unit 不消失，recent 排除匹配，无法容纳时明确报错 |
| inactive_session_scanner_and_shutdown_flush_read_committed_history | 扫描不活跃会话、读取已提交历史，停机封口并关闭任务 |
| stale_profile_projection_failure_blocks_context_use | 文件仍未清理完成时，禁止继续使用过期自动画像 |
| threshold_and_timer_pass_through_shared_dream_lock | 定时/手动共用锁，参数下传，手动 Dream 先 flush |

## 3. 执行结果与复现

新增专项测试 19 项通过。连同原 worker 7 项、原 Dream worker 7 项、检索诊断 3 项、主进程原 Flex/Dream 11 项、原生 Dream/命令/配置/WebUI 合约 98 项，本轮相关后端检查共 145 项通过。Python 语法编译及 import boundary 检查通过。启动器由 PowerShell 解析器检查，未启动真实网关。前端本轮没有代码改动，不把之前 11 项前端测试当作本轮新增功能的验证。

正常安装测试依赖的环境可在仓库根目录运行：

```powershell
$env:PYTHONPATH = (Get-Location).Path
& '..\Flex-Amem\.venv\Scripts\python.exe' -m unittest discover -s change_record -p 'test_*worker.py' -v
& '..\Flex-Amem\.venv\Scripts\python.exe' change_record\test_retrieval.py -v
& '.venv\Scripts\python.exe' -m unittest discover -s tests\agent -p 'test_flexamem*.py' -v
& '.venv\Scripts\python.exe' -m pytest -q tests\agent\test_dream_run.py tests\command\test_builtin_dream.py tests\agent\test_dream.py tests\agent\test_dream_tools.py tests\config\test_dream_config.py tests\webui\test_client_contract.py
& '.venv\Scripts\python.exe' -m scripts.check_import_boundaries
& '.venv\Scripts\python.exe' -m compileall -q nanobot\agent\flexamem nanobot\agent\loop.py change_record\inspect_storage.py change_record\test_storage_worker.py tests\agent\test_flexamem_storage.py
```

本地受限环境的实际执行沿用此前验证方法：Flex 与 nanobot 各用自己的 venv；该环境的 Windows asyncio 自管道受限，通过 E:\workspace\dream-verify\sitecustomize.py 的仅测试适配运行，不写入产品或启动器；pytest 从现有 Conda 安装加载，并用同目录 pytest_runner.py 执行所选协程测试。没有联网安装依赖，没有改项目 venv，也没有运行完整 CI 的多平台矩阵、完整类型检查和 lint。因此这里的结论是上述选定行为的可行性及回归通过，不能替代仓库完整 CI。

git diff --check 仍报告 loop.py 中原先已有的中文注释行尾空格，本轮保留用户改动，没有顺手格式化该行；本轮新增文件的行尾空格另行检查。

## 4. 实际边界与待验内容

默认 Unit 目标/软上限 1000/2000 tokens、idle 60 秒、writer 2 线程；自动 Dream 默认 8 Notes 或最早待处理内容等待 900 秒。普通 writer 每批最多 8 Unit，关系每批 4 个目标，长期提取最多 8 Unit/12000 原文 tokens，旧条目及人工文件上下文合计 2400 tokens。特殊长回合完整写 Note；超出长期原文预算时长期游标保留并显示 oversize_raw_unit_requires_review，需要明确处理，不能称为成功整理。

Wiki 同主题 key 的准确复用、摘要是否保留关键工具行为、自然语言长期偏好分类和关系是否有实际帮助，必须用真实模型执行人工场景核对。校验器只核对引用位置、作者和原文子串，不代表完成 proposal 的事实正确性/冲突核查。USER/SOUL 第一版只接纳明确用户事实/偏好/采纳规则，不根据反复行为自动推断；与人工已有规则矛盾时提示词要求不自动覆盖。

快照与多个 Markdown 文件不构成原子事务；投影有独立 pending/version/applied/error。后台会补做，前台如无法清理过期自动画像就明确报错。失效记录采用保守整条撤销，再由存活来源重新提取；不会删除人工块外文字。USER/SOUL 的原加载保持，Flex 模式不恢复旧 MEMORY.md 常驻注入或旧摘要 Dream。Wiki reader、图扩展检索、回答证据高亮、独立 Dream 管理页均未实现。

后台关系/长期计算复用 Dream 线程，期间已有 sync/render 并发测试继续通过；writer 保持同步存储阶段，调用模型期间可能阻塞同一 worker 连接。按 token 分组解决碎片与覆盖，不承诺消除模型延迟或解决 P-002 等检索质量问题。

完整人工操作及 A/B 模块整体场景见 [ACCEPTANCE_MVP1_2_STORAGE.md](ACCEPTANCE_MVP1_2_STORAGE.md)。
