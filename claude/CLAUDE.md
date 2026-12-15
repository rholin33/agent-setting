## Orca 任务派发约束

- 需要结果和验收的授权任务，先核对同一项目中的角色与会话，再用 `task_submit` 提交稳定任务键、任务范围和可观察的验收条件。没有远端工作区工具时，本机按 Orca 原生受监督派发流程办理。普通通知用 `send_role`。
- 执行方按 Orca 派发给出的 `worker_done` 契约回执，写明结果、改动位置、验证证据及阻塞。发起方收到回调后用 `task_status` 核对结果，必要时用 `task_reply` 回复执行方的问题。验收完成用 `task_ack final`，有已派发的后续任务用 `task_ack continue` 并附后续路由 ID，无法继续用 `task_ack blocked` 并写明原因和责任人。
- 回执返回原发起会话。忙碌、有草稿、失联或身份变化时保留待送状态。提交、输入送达和验收分别记录。状态不明时查询原任务，不重复派发。

- 本节适用于所有 Orca 任务、派发、消息、交接和报告。
- 禁止使用内存安全缺陷类、抓取或保存进程完整内存类，以及压力、冲击或拖垮主机类测试的术语；中英文均禁止，也不得换用其他说法表达同一含义。
- 不写操作系统异常代码，统一称为“进程异常退出”。
- 使用中性的工程措辞：进程异常退出排查、运行时诊断报告、逐级加载复现、库调用并发与数据生命周期。
- 不使用抓取完整进程内存的工具。
- 会话被屏蔽后，开新会话并通过交接文件续接；不打开、不转发、不引用被屏蔽会话的派发说明、日志和记录。需要重新派发时，按本节措辞新建任务，不复制旧任务说明。

- 席位终端默认建在发起派发的当前 Orca worktree。原生受监督派发使用 `orca orchestration worker-start --worktree current`；单独创建终端时使用 `orca terminal create --worktree path:<当前工作树绝对路径>`。新增席位本身不需要新建 Git worktree。
- 仅在需要代码隔离时，才在 `<项目根>/.worktrees/<席位>` 创建或复用专用 Git worktree。创建时使用 `git worktree add <项目根>/.worktrees/<席位> -b wt/<席位>/<任务> <基线分支>`；席位终端仍归属发起方 worktree，在终端内切换到隔离目录执行任务。不要使用 `orca worktree create`，不要改动仓库的 Orca worktree 可见性设置。
- 删除 worktree 会关闭其中全部终端。执行 `orca worktree rm` 或 `git worktree remove` 前，先用 `orca terminal list --json` 确认没有终端的 `worktreePath` 位于其中；承载 orca-team 席位的 worktree 不得删除。
- 不关闭、不重建 orca-team 席位。席位是否存在以 `orca-sp status`（或 `orca-team status`）和 `orca terminal list` 为准；Orca 侧栏的智能体列表不显示 OMP 席位，不能据此判断席位丢失。

## Windows PowerShell 7 脚本与终端复制粘贴规范

本节适用于 Windows 宿主机上运行的 Agent 编写、执行或向用户输出终端命令与脚本的场景（明确面向 Linux/WSL/容器内部执行时，单独标注 `bash` 与目标环境，禁止混写）。

### 1. 语法默认适配 PowerShell 7 (`pwsh`)
- 默认使用 **PowerShell 7 (`pwsh`)** 原生语法，禁止在 Windows 命令中输出 Bash 专属写法：`\` 行尾续行、`export VAR=...`、`VAR=val cmd`、`<<'EOF'`、`read -r -s`、`[[ ... ]]`、`$?` 判断外部命令退出码。
- 对应使用 `$env:VAR = '...'`、Here-String `@' ... '@`、`Read-Host -AsSecureString`；避免把 Windows PowerShell 5.1 别名误当跨平台工具（如需要原生 curl 时显式写 `curl.exe`，否则用 `Invoke-RestMethod`）。
- 外部命令（`docker`、`git`、`node`、`python` 等）失败不会触发 `$ErrorActionPreference = 'Stop'`；多步关键操作应分行书写，并在关键外部命令后显式检查 `$LASTEXITCODE`（如 `if ($LASTEXITCODE -ne 0) { throw "exit $LASTEXITCODE" }`），仅在确认 `pwsh 7` 且整行足够短时使用 `&&` / `||`。

### 2. 防终端软换行破坏复制粘贴（核心兼容方案）
终端与聊天窗口会对超长单行命令做视觉折行；用户选中复制时，折行处常被注入硬换行 `\n`，粘贴进 `pwsh` 会将单条命令拦腰截断并提前执行。所有提供给用户复制执行的 `pwsh` 命令与脚本必须遵守以下规则：
- **单行宽度上限**：每行严格控制在 **65–72 个可见字符以内**，避免在常见 80 列或分屏终端中触发软换行。
- **严禁行尾反引号 `` ` `` 续行**：复制时反引号后只要多带一个尾随空格就会直接语法报错且极难排查。
- **按以下 4 级兼容模式拆解长命令**：
  1. **公共前缀提炼为短变量**：先用短变量收拢长路径、仓库前缀、URL 或容器名（如 `$r = '...'`、`$out = '...'`），再在命令中引用。
  2. **外部命令多参数用原生数组 `@(...)`**：将选项、镜像列表、文件路径放入多行 `@(...)` 数组（换行即天然分隔符，无需任何续行符），调用时直接传入（如 `docker save -o $out $imgs` 或 `& $cmd @argList`）。
  3. **多参数 Cmdlet 用哈希表 Splatting `@params`**：用多行 `@{ Key = Value }` 组织参数，再通过 `Invoke-RestMethod @params` 等方式调用；允许在行尾 `|`、`,`、`(`、`{`、`=` 处自然换行，不借用反引号。
  4. **长文本/多步脚本用 Here-String 或脚本文件**：长 JSON/配置/内联脚本使用 `@' ... '@`（闭合 `'@` 必须独占一行且第 0 列顶格）；超过约 10–15 行或包含无法截断的超长单段字面量（如长 URL/正则，可用 `@('段1','段2') -join ''` 拼接）时，优先直接生成 `.ps1` 文件（遵循临时产物目录规范），仅给用户输出一行短启动命令（如 `pwsh -NoProfile -ExecutionPolicy Bypass -File '.\run.ps1'`）。

### 3. 路径、引号与编码健壮性
- 含空格路径一律加引号，路径拼接优先 `Join-Path`；禁止在 `pwsh` 中混入 Git Bash `/c/...` 或未转换的 WSL 路径。
- 不需要变量展开的字面量优先单引号 `'...'`，避免 `$`、`` ` ``、`"` 被误展开；向外部命令传递含 JSON 或复杂符号的参数时，优先经由变量、标准输入或临时文件传递，不做多层引号转义。
- 涉及中文或 UTF-8 配置文件读写与 HTTP 请求时显式指定 UTF-8（如 `-Encoding utf8` 或 `[Text.UTF8Encoding]::new($false)`），避免控制台默认代码页乱码。
