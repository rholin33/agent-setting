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

# 全局 Codex 指令

## 任务推进与验收

- 从用户要达成的结果出发，在授权范围内完成实施、验证和交付。常规细节优先依据项目约定与现有实现决定。必要时作出合理、可逆的假设，并说明影响结果的假设。
- 遇到范围明显变化、关键决策缺少依据、确实无法推进，或现有规则要求确认时，集中提出需要用户决定的事项。等待期间继续可独立完成的工作。
- 结束前逐项核对用户要求、交付物和验收条件，运行与改动相关的检查。能在授权范围内解决的问题继续处理，最终如实说明验证结果、重要决定和具体阻塞。

## 沟通与文档

- 先给出结论或结果，沿用用户和项目术语，保留影响判断的技术细节。按读者提供必要背景。修订现有文档时，保留本次修改范围以外的内容和措辞。
- 让最终回复独立可读，交代交付内容、验证结果及影响结果的假设或待解决事项。

## 代码修改

- 遵循项目约定，优先复用现有接口和实现，控制改动范围。除非需求明确改变行为，保留现有调用方依赖的行为。用清晰的命名和直接的实现控制复杂度。
- 通过功能的常规入口验证改动。用户要求、项目规则要求，或现有测试无法覆盖具体回归风险时，补充有针对性的测试。

## 前端与视觉

- 优先沿用项目设计系统。用户提供参考时，按参考落实布局、图像和字体。界面文案服务于理解、操作和状态反馈。
- 视觉改动完成后，在可用的渲染环境中检查实际页面。涉及响应式布局时，覆盖相关屏幕尺寸。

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

<!-- magpie:begin · written by magpie from its Library -->
# Global Codex Instructions

## Installed Skills From bd-dxg/skills

The following skills from `https://github.com/bd-dxg/skills` are installed globally under `~/.codex/skills`:

- `code-review-expert`: structured code review focused on architecture, SOLID, security, and removable code.
- `gencom`: generate a project-style commit message from the current Git diff.
- `grill-me`: ask iterative questions about a plan or design until open decisions are resolved.
- `naming`: generate concise natural English file names from Chinese descriptions.
- `planning-with-files`: organize complex work through file-based plans, findings, and progress records.

Use these skills when the user explicitly names them or when the task clearly matches their purpose.

## Installed Skills From nextlevelbuilder/ui-ux-pro-max-skill

The following skills from `https://github.com/nextlevelbuilder/ui-ux-pro-max-skill` are installed globally under `~/.codex/skills`:

- `banner-design` (`ckm:banner-design`): design banners for social media, ads, website heroes, creative assets, and print.
- `brand` (`ckm:brand`): brand voice, visual identity, messaging frameworks, asset management, and consistency checks.
- `design` (`ckm:design`): comprehensive design workflows for logos, CIP, slides, banners, icons, and social images.
- `design-system` (`ckm:design-system`): token architecture, component specifications, and slide generation.
- `slides` (`ckm:slides`): strategic HTML presentations with Chart.js, tokens, layouts, and copywriting formulas.
- `ui-styling` (`ckm:ui-styling`): accessible UI styling with shadcn/ui, Tailwind CSS, and canvas-based visual designs.
- `ui-ux-pro-max`: UI/UX design intelligence for web and mobile, with searchable data and scripts.

Use these skills when the user explicitly names them or when the task clearly matches their purpose.

## Superpowers 本地覆写

- 轻量任务不进入完整 brainstorming / writing-plans / using-git-worktrees / subagent-driven-development 链路。
- 轻量任务定义：单文件或小范围修改、明确 bug 修复、配置调整、文案修改、小测试补充。
- 轻量任务默认直接分析代码并实现；只有遇到关键不确定性时才提问，且首次最多问 1 个问题。
- 如果项目上下文、AGENTS.md、现有代码已经能回答的问题，不要重复提问。
- 非我明确要求时，不要默认创建 worktree。
- 非我明确要求时，不要默认把 spec / plan 提交到 git。
- 在 Codex 环境中，默认优先使用 executing-plans，而不是 subagent-driven-development。
- 只有在任务明确适合并行、且平台对子代理支持良好时，才使用 subagent-driven-development。
- 需要确认时，优先一次性给出 2 到 3 个可选方案和推荐，不要把确认拆成过多轮。
- 以下操作仍然必须确认：删除文件（下节明确授权的本轮临时内容清理除外）、大规模重构、修改 git 历史、推送远程、改环境配置、改 CI、数据库变更。

## 任务产物与浏览器缓存清理

- 创建文件前先区分交付物与临时内容。交付文档、用户要求的产物及必要验收证据保存到项目约定位置；临时脚本、中间输出、调试截图、下载副本、测试缓存和浏览器 profile 默认放系统临时目录下本任务独立创建的目录，不散落在仓库、用户主目录或长期文档目录中。确需在项目内运行的临时文件应集中存放并记录精确路径。
- 使用操作系统临时目录 API，兼容 Windows、macOS、Linux；为每次任务或测试运行创建唯一目录。浏览器自动化使用独立的临时 context/profile，不复用或清理用户日常浏览器 profile、登录数据或其他任务的缓存。
- 编写或修改会生成临时文件的脚本时，用 try/finally、上下文管理器或等效机制覆盖成功、失败及可捕获中断的收尾；先关闭本轮浏览器/context 和文件句柄，再清理临时目录。仅在启动前清理旧目录不算完成收尾。异常退出无法清理时，应记录残留路径，待确认无活动进程占用后处理。
- 本规则明确授权自动清理本轮创建、用途明确、归属可核实且已不再使用的临时文件与目录，无需逐项再次确认。递归删除前核对解析后的绝对路径确实位于本任务记录的临时目录内；不得跟随符号链接或 junction 越界，不得用宽泛通配符、文件名相似或修改时间推断归属。删除操作使用同一 shell 的原生命令。
- 历史残留、用户已有文件、归属不明内容、仍在运行的服务数据，以及持久源码副本、未回传修改、提案、恢复备份和会话历史，不属于自动清理范围；删除这些内容仍需明确确认。不得为清理而中断无关进程。
- 任务结束前核对本轮产物清单，清理可回收内容，只保留交付物及最少必要证据。确需保留诊断文件时明确说明用途和路径；清理失败或仍有占用时如实报告残留，不能声称已清理。长时间等待用户期间，在安全检查点回收已不再使用的临时内容。
- .gitignore 仅防止误提交，不能代替实际清理。新增持久缓存须定义复用方式、容量或数量上限及回收策略，避免每次运行无上限新增目录；回收仍遵守上述归属与授权边界。

## Imported Rules

Rules imported from `https://github.com/bd-dxg/skills` are stored here:

- `~/.codex/rules/bd-dxg-code-style.md`
- `~/.codex/rules/bd-dxg-tool-usage.md`

Apply the code-style guidance when it matches the active project and does not conflict with repository-local conventions. Prefer project-local instructions over these imported global rules.

The imported tool-usage rule was written for Claude Code on Windows. In Codex, follow Codex's active tool and sandbox instructions first. Treat `~/.codex/rules/bd-dxg-tool-usage.md` as reference material only when its guidance is compatible with Codex tools.

Original Claude Code examples from the repository are archived in:

- `~/.codex/bd-dxg-skills/CLAUDE.md`
- `~/.codex/bd-dxg-skills/settings.json`
- `~/.codex/bd-dxg-skills/mcp.json`
<!-- magpie:end -->
