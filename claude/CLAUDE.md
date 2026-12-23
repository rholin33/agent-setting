## Orca 任务派发约束

- 需要结果和验收的授权任务，先核对同一项目中的角色与会话，再用 `task_submit` 提交稳定任务键、任务范围和可观察的验收条件。没有远端工作区工具时，本机按 Orca 原生受监督派发流程办理。普通通知用 `send_role`。
- 执行方按 Orca 派发给出的 `worker_done` 契约回执，写明结果、改动位置、验证证据及阻塞。发起方收到回调后用 `task_status` 核对结果，必要时用 `task_reply` 回复执行方的问题。验收完成用 `task_ack final`，有已派发的后续任务用 `task_ack continue` 并附后续路由 ID，无法继续用 `task_ack blocked` 并写明原因和责任人。
- 回执返回原发起会话。忙碌、有草稿、失联或身份变化时保留待送状态。提交、输入送达和验收分别记录。状态不明时查询原任务，不重复派发。
- 设计、调研、清单、评估或复核等篇幅超过一屏的结果，由执行方写入项目内文档（沿用项目 docs/ 目录惯例），`worker_done` 只写文档相对路径、三到五行结论、验证证据与阻塞；只读任务也可写这一份文档。发起方派发时在验收条件中写明文档路径，向用户汇报时同样只给路径、结论与待决事项，不复述全文。
- 语言规范：聊天对话、Orca 承载的会话及其派发任务、终端汇报、ask、escalation、worker_done 正文与角色报告一律使用简体中文；协调者写给任何角色的任务说明都必须明确写上该要求。代码、标识符、文件路径、命令、日志和用户明确要求保留的原文不翻译。

- 本节适用于所有 Orca 任务、派发、消息、交接和报告。
- 禁止使用内存安全缺陷类、抓取或保存进程完整内存类，以及压力、冲击或拖垮主机类测试的术语；中英文均禁止，也不得换用其他说法表达同一含义。
- 不写操作系统异常代码，统一称为“进程异常退出”。
- 使用中性的工程措辞：进程异常退出排查、运行时诊断报告、逐级加载复现、库调用并发与数据生命周期。
- 不使用抓取完整进程内存的工具。
- 会话被屏蔽后，开新会话并通过交接文件续接；不打开、不转发、不引用被屏蔽会话的派发说明、日志和记录。需要重新派发时，按本节措辞新建任务，不复制旧任务说明。

- 席位终端默认建在发起派发的当前 Orca worktree。原生受监督派发使用 `orca orchestration worker-start --worktree current`；单独创建终端时使用 `orca terminal create --worktree path:<当前工作树绝对路径>`。新增席位本身不需要新建 Git worktree。
- 新增席位（含 `orca-sp add-seat`）默认使用本地 agy，不再使用 OMP；固定席位（master、archi、reviewer）按各自策略不变。新增后用 `orca-sp status` 核对该席位的 CLI，不是 agy 时先切换为 agy，再派发任务。
- 仅在需要代码隔离时，才在 `<项目根>/.worktrees/<席位>` 创建或复用专用 Git worktree。创建时使用 `git worktree add <项目根>/.worktrees/<席位> -b wt/<席位>/<任务> <基线分支>`；席位终端仍归属发起方 worktree，在终端内切换到隔离目录执行任务。不要使用 `orca worktree create`，不要改动仓库的 Orca worktree 可见性设置。
- 删除 worktree 会关闭其中全部终端。执行 `orca worktree rm` 或 `git worktree remove` 前，先用 `orca terminal list --json` 确认没有终端的 `worktreePath` 位于其中；承载 orca-team 席位的 worktree 不得删除。
- 不关闭、不重建 orca-team 席位。席位是否存在以 `orca-sp status`（或 `orca-team status`）和 `orca terminal list` 为准；Orca 侧栏的智能体列表不显示 OMP 席位，不能据此判断席位丢失。
