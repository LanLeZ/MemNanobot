# 第一版 MVP 检查与测试步骤

## 1. 无 API 的自动测试

在 nanobot 目录执行。两套环境分开使用，均不需要密钥，不调用付费模型。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
& .\.venv\Scripts\python.exe -m unittest discover -s tests/agent -p test_flexamem_mvp.py -v
& ..\Flex-Amem\.venv\Scripts\python.exe -m unittest discover -s change_record -p test_worker.py -v
& .\.venv\Scripts\python.exe -m scripts.check_import_boundaries
```

nanobot 环境测试 7 项，Flex 环境测试 7 项。前者会临时启动真实 Flex Python 子进程执行 ping，但不会加载嵌入模型或调用模型 API。新增跨环境回归通过 JSON 串接真实 SQLite 保存/恢复、Session.get_history、bridge 请求与 Worker 渲染，模型与向量均使用确定性替身。

## 2. 准备独立运行 profile

先填入你的记忆模型 ID 和 OpenAI-compatible 服务地址。默认回答模型沿用复制的 nanobot 配置，记忆模型则由这里指定。模型必须能够根据提示词返回 JSON。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
powershell -ExecutionPolicy Bypass -File .\change_record\start-mvp.ps1 -MemoryModel 'YOUR_MODEL_ID' -MemoryBaseUrl 'https://YOUR_PROVIDER_ENDPOINT/v1' -PrepareOnly
```

如果找不到原配置，再增加 -ConfigPath '实际的配置文件路径'。脚本不修改原配置；输出 Project/MemoryMVP/nanobot.json、memory-models.json 及 workspace。

默认沿用上游的 response_format=json_schema 和 max_completion_tokens。若你的服务只支持 JSON Object 与 max_tokens，请在每一次准备/启动命令中显式增加 -JsonMode json_object -TokenField max_tokens；这是明确配置，不会收到错误后自动猜测切换。已有 profile 的模型或协议配置变化时，使用另一个 -ProfilePath。

## 3. 下载 tokenizer 与嵌入模型

这一步需要联网，会下载上游固定的 all-MiniLM-L6-v2 与 o200k_base，不调用付费 LLM。它们缓存到测试工作区的 .flexamem/cache。

```powershell
powershell -ExecutionPolicy Bypass -File .\change_record\start-mvp.ps1 -MemoryModel 'YOUR_MODEL_ID' -MemoryBaseUrl 'https://YOUR_PROVIDER_ENDPOINT/v1' -PrepareOnly -DownloadModels
```

如果下载失败，先解决网络问题；不要把后续测试失败误认为检索算法错误。

## 4. 启动真实对话

在同一个 PowerShell 中设置记忆模型的密钥。下面用隐藏输入，避免把密钥直接写进命令历史。

```powershell
$memorySecret = Read-Host 'Memory model API key' -AsSecureString
$env:FLEXAMEM_API_KEY = [System.Net.NetworkCredential]::new('', $memorySecret).Password
powershell -ExecutionPolicy Bypass -File .\change_record\start-mvp.ps1 -MemoryModel 'YOUR_MODEL_ID' -MemoryBaseUrl 'https://YOUR_PROVIDER_ENDPOINT/v1'
```

Read-Host 后引号内只是提示文字，不要替换为密钥。执行第一行后，在新出现的输入提示处粘贴密钥并回车，再执行第二行；输入内容会隐藏。

按 WebUI 启动输出进入页面，默认端口 8766；若页面需要认证，使用该测试 profile 的本地登录流程。开始对话后，回答和笔记构建都会产生真实模型调用费用。终止测试时正常停止对应 Gateway，确保记忆子进程随之关闭。

## 5. 验收场景

### A. 同一会话恢复较早细节

第一轮说明：“测试项目 Orion 的部署端口是 9237，启动命令是 python serve.py --port 9237。请简短确认。”接着聊至少 5 个不包含这些数值的普通回合，再询问：“Orion 的部署端口和完整启动命令是什么？”预期答案包含 9237 和命令；还必须检查 requests.jsonl 中确实有相关原文/片段进入上下文，不能只看模型碰巧回答正确。

### B. 新会话与重启

同一 profile 新开会话，问同样的问题，检查相关笔记被恢复。正常停止并重新启动同一个 profile 后再测一次，确认不是仅靠内存缓存。新开另一个 -ProfilePath 目录不应自动拥有 Orion 记忆。

### C. 检查近期窗口与去重

同一会话短期连续提问，观察 requests.jsonl 的 stats.excluded_recent 和实际 memory，近期回合不应同时以原文消息和展开笔记重复出现。重复询问或重启不应为已同步的旧回合重复生成笔记；用户真的新增的一轮对话仍应成为新单元。

#### C 修复复验流程（默认 RecentTurns=4）

先在运行 MVP 的终端按 Ctrl+C，等 Gateway 和 Worker 退出，再使用上次相同的启动命令、profile、模型和协议参数重新启动。浏览器刷新不会加载新的 Python 代码。保留现有 MemoryMVP 目录及其快照，无需清空、重新下载模型或重新构建笔记。新终端需按第 4 节重新设置 FLEXAMEM_API_KEY。

1. 在同一 profile 新建普通会话，发送“仅记住：C_DEDUP_1127 的测试端口是 9731。请只回复已记录。”，等待本轮完成。
2. 在该会话发送“上一条测试端口是多少？只回答数字。”，等待回复，然后在另一个 PowerShell 终端执行下面的日志检查。为了结果明确，测试期间不要同时在其他会话发送消息。

```powershell
cd E:\HKUSchool\NLP\Project\nanobot
$requestLog = '..\MemoryMVP\workspace\.flexamem\requests.jsonl'
$r = Get-Content -LiteralPath $requestLog -Encoding UTF8 -Tail 1 | ConvertFrom-Json
$r.session
$r.stats | Select-Object excluded_recent, excluded_recent_ids, notes_available
@($r.excluded_unit_keys).Count
$r.memory
```

此时 excluded_recent 应为 1，excluded_recent_ids 给出第一回合的 Note UID，排除键数量也应为 1。memory 中不应出现该回合的测试标记、端口或该 UID 的历史记录；当前问题不重复端口，因此答案 9731 应来自仍保留的近期消息。其他来源的旧记忆仍可能出现在 memory 中。只检查本次新追加的日志，旧日志不会被追溯修改。

3. 继续在该会话依次发送四轮“无关占位第 1/2/3/4 轮，请只回复 OK”（分四次发送），每轮等待完成。再问“C_DEDUP_1127 的测试端口是多少？只回答数字。”，重新运行上面的日志检查。默认窗口已保留最近 4 个历史回合，excluded_recent 应为 4；第一回合的 UID 已离开排除列表，并可在本次 memory 中恢复为原文、片段或短记录。检查记忆文本中是否恢复了 9731，同时核对回答；小预算或真实检索失败需要另行分析，不能只凭回答推断去重失败。
4. 同 profile 新建另一个会话，第一轮问同一问题。此时 excluded_recent=0 正常，因为新会话没有自身的近期笔记；之前会话的测试记录应仍可被检索。原来 B 的不同 profile 隔离测试继续适用。

每个正常完成的新用户回合仍会新增一条 Note；C 不要求 Note 总数不增长。C 验证的是近期内容在本次模型输入中的重复注入，以及离开窗口后的可恢复性。

### D. 预算与降级

使用较长的项目说明再询问其中细节。重新启动时传 -MemoryTokens 1000 或更小的额度。检查 stats.expanded、stats.excerpted、合并统计和 input_tokens <= input_budget。小额度下不保证能恢复所有细节，但不应静默切回 native 摘要。若系统说明和近期输入本身已超过预算，应明确失败，可降低 -RecentTurns 或缩短输入。

### E. 重置或删除来源

删除包含 Orion 记录的源会话，再从其他会话提问。下一次渲染前会按存活会话和 generation 过滤记忆；检查 pruned 统计和实际 memory 不再恢复已删除来源。注意：如果模型曾在另一个仍存活会话中重复说出该事实，它已经成为另一条有效来源，删除最初来源不会自动删除所有副本；这属于后续事实撤回机制的范围。

## 6. 查看快照和日志

```powershell
& .\.venv\Scripts\python.exe .\change_record\inspect_mvp.py ..\MemoryMVP\workspace\.flexamem\snapshot.json.gz
# 加 --raw 查看规范化原文；请避免分享含个人信息的输出。
```

| 文件 | 检查内容 |
|---|---|
| workspace/.flexamem/snapshot.json.gz | 笔记、原文、处理映射、合并状态 |
| workspace/.flexamem/requests.jsonl | 实际注入的记忆文本、预算与恢复统计 |
| workspace/.flexamem/worker.stderr.log | 子进程报错，例如下载失败、模型 JSON 无效 |
| workspace/.flexamem/ledger.jsonl | 上游记录的笔记/合并模型调用费用与嵌入批次 |
| profile/sessions 下的 sessions.sqlite3 | nanobot 原始会话，独立于记忆快照；命名空间子目录由原程序管理 |

## 7. 回到原版

关闭 MVP 使用的 Gateway。在新的 PowerShell 中按你原来启动 nanobot 的方式启动，使用原来的配置和工作区；默认 NANOBOT_MEMORY_MODE=native。若当前终端手动设置过该变量，可先设置 $env:NANOBOT_MEMORY_MODE='native'。不要把原版测试和 Flex 测试指向同一份旧实验数据来声称公平对比。

## 故障定位

- 没有 snapshot：还没有完成可写入的回合，或写入失败；看 worker.stderr.log 和 nanobot 日志。
- 原始对话成功但记忆写入失败：会话已经保存，下一次该会话请求前会重试；不会自动使用旧摘要。
- 配置变化错误：换一个 -ProfilePath，避免把不同记忆模型的结果混在一起。
- 模型输出缺字段或无效 JSON：核对模型能力和服务端结构化输出支持；当前版本不把不完整输出当作成功。
- 找不到 Python：设置 NANOBOT_FLEX_PYTHON，或保持两个项目位于同一个 Project 目录。
