# 各成员独立部署 MemNanobot

每位成员 clone 同一代码，各自在电脑上运行一个 Compose 项目，用自己的 API key、WebUI 密码和独立数据卷。GitHub 共享代码与说明，不同步会话/卡片/偏好。以下是部署交付说明；当前已完成静态与启动配置测试，实际镜像构建/启动仍待有 Docker 引擎权限的环境验证。

## 启动

安装并启动 Docker Desktop，使用 Linux containers；Linux 上也可用 Docker Engine + Compose。首次构建会下载 Node/Python 依赖及 CPU 版 PyTorch，首次记忆写入会下载 tokenizer/embedding 模型，需联网及足够磁盘空间。镜像复用原 nanobot WebUI 构建，Flex 另用独立 Python 环境。

```powershell
git clone https://github.com/LanLeZ/MemNanobot.git
cd MemNanobot
Copy-Item deploy/mvp/.env.example deploy/mvp/.env
```

用编辑器打开 deploy/mvp/.env，填 ANSWER_API_KEY（回答模型）、FLEXAMEM_API_KEY（记忆模型）和 NANOBOT_WEB_TOKEN（你自行设定的 WebUI 登录密码）。默认提供 DeepSeek 的模型名、URL 和 JSON 参数，可按你的兼容服务修改。两把 key 可以相同，但变量职责独立。不要把真实 .env 提交或发给队友。

```powershell
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml config --quiet
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml up -d --build
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml logs -f --tail 100
```

alice 换为自己的名字。浏览器打开 http://localhost:8766，密码就是 .env 的 NANOBOT_WEB_TOKEN。端口冲突时改 MVP_WEB_PORT，再用新的端口访问。端口默认只绑定本机；本轮没有提供多人共享公网服务器方案。

若 docker version 只有 Client 信息、显示 pipe/permission denied 或 Cannot connect，先修复本机 Docker Desktop/引擎权限；Compose 配置通过不等于引擎已可用。构建或模型下载失败时，保留日志排查网络/依赖，不要直接清空数据卷重试。

## 查看记忆与验收

```powershell
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml exec memnanobot python /app/change_record/inspect_storage.py --workspace /home/nanobot/.nanobot/workspace
```

按 [人工验收文档](../../change_record/ACCEPTANCE_MVP1_2_STORAGE.md) 的 Atlas-12 A/B 场景测试，在 WebUI 任意普通会话输入框发送 /dream 手动整理。Docker 默认使用 1000/2000 tokens、60 秒尾部等待和 8 Notes/900 秒后台阈值；快速验收可临时调整 compose.mvp.yml 的 NANOBOT_FLEX_* 参数，再重建服务。容器不使用 Windows start-mvp.ps1，验收中的 Windows inspect 命令改用上面容器命令。

## 数据、停止和更新

整个 /home/nanobot/.nanobot 挂到命名卷：保存 SQLite 会话、workspace/.flexamem 快照/模型缓存、USER/SOUL/MEMORY/Wiki、网关状态等。不同 Compose 项目名产生不同卷；同一电脑多实例还需不同 MVP_WEB_PORT。不要多个容器共用一份记忆卷写入，也不要从正在写的实例直接复制 snapshot 当作完整备份。

```powershell
# 停止并保留数据：
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml down
# 更新代码，保留同一项目名及卷：
git pull --ff-only
docker compose --env-file deploy/mvp/.env -p memnanobot-alice -f compose.mvp.yml up -d --build
```

不要在普通停止时加 down -v，它会删除数据卷。迁移已有 Windows MVP 数据不是本轮自动操作；路径、模型指纹与完整实例数据均需核对，先备份再单独迁移。首次启动只生成带环境变量引用的配置，不把 API key 写入 JSON；已有回答配置保留，修改 .env 的 ANSWER_MODEL/ANSWER_BASE_URL 不会覆盖已生成配置。记忆模型配置若变化会拒绝混写旧卷，请使用独立项目/卷。

## 源码和构建范围

vendor/flexamem 是当前已修改 Flex-Amem 的源码快照，含 hybrid 检索所需改动，SOURCE_MANIFEST.json 记录上游提交及文件哈希。它只包含 src、许可证、上游 README/pyproject 和模型准备脚本，不包含 venv、实验数据或 API key。后续修改旁边 Flex-Amem 仓库时运行 python scripts/export_flex_runtime.py，再评审快照变化。上游完整 benchmark 依赖未安装；部署只安装当前记忆运行路径的依赖。直接依赖版本已固定，传递依赖与基础镜像尚非完整锁定环境。

原 Dockerfile 的默认构建仍是原生 nanobot；compose.mvp.yml 选择 flexamem-runtime 目标。WebUI、网关和 Flex worker 在同一容器不同进程中运行，不开放 worker 网络接口，不挂载宿主机 Docker socket。

## 当前交付检查

部署新增 3 项测试通过：首次配置有效且不写入密钥值、已有配置保留及记忆模型变更保护、缺少密钥时无半成品配置、导出依赖与 66 个源码文件哈希一致。Compose 使用 --no-env-resolution --quiet 完成结构校验；真实 .env 尚未填写，Docker 引擎访问被当前执行环境拒绝，实际构建/启动仍需执行上面的命令验证。原存储链路的 145 项检查属于前一轮证据，不等于本次已重新运行完整后端套件。

GitHub 当前连接写入返回 403（Resource not accessible by integration），未自动上传成功。当前源码另备为 E:\workspace\MemNanobot-share 独立 Git 仓库，原工程与官方 origin 不变。你可在原 nanobot 目录运行 .\deploy\mvp\publish-team.ps1，使用本机 Git 凭证把已准备的 main 推送到 https://github.com/LanLeZ/MemNanobot 。不使用 force push；若远端已有其他提交，先核对再合并，不覆盖队友内容。源码导出不包含 change_record/evidence 原始记录及上游 .github/workflows 自动发布工作流，保留源码测试和原许可证。
