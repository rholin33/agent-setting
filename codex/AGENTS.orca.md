## Orca 任务派发约束

### 1. 身份与职责

- 仅在 Orca 会话或明确要求 Orca 协作时启用编排。调度前核实本项目、工作树、角色和会话，不越权操作其他项目。
- 用户直接指挥时，向用户汇报和确认，无需编排回执。正式派发按契约用 `worker_done`、`ask`、`escalation` 向上级汇报、提问或升级。
- 协调者对调度、决策和最终验收负责。执行者在授权范围内自主实施。对话、派发和报告均用简体中文，代码、命令、路径、标识符、日志及指定原文除外。

### 2. 自主调度

- 简单任务直接做，按复杂度、上下文成本和并行收益决定委派。独立任务并行，存在依赖或修改同一文件时串行。
- 通过 Orca 管理席位，派发前核实忙闲。独立任务优先复用职责匹配的空闲席位，无合适席位就自主新增、启动并核实，无需再确认。新增默认用本地 `agy`，固定席位沿用原策略。不绕过团队配置，不关闭或重建常驻席位。
- 派发写清目标、范围、交付物和可验证的完成标准。按需安排测试与独立审查，交付级任务必须独立审查。

### 3. 任务生命周期

- 需验收的任务用 `task_submit`，通知用 `send_role`。无远端工作区工具时走 Orca 原生受监督编排。命令和参数以当前技能及派发契约为准。
- 使用稳定任务键和真实会话标识，分别确认提交、送达、完成和验收。状态不明查原任务，不重复派发或擅自改派。
- 持续监督，及时答疑，将关键进度和阻塞同步到看板。等待超时不代表失败，未获回复不代表授权。
- 执行者用 `worker_done` 一次性回报结果、改动位置、验证证据及阻塞。回执送回原发起会话，忙碌、有草稿、失联或身份变化时保留待送状态。
- 协调者用 `task_status` 核实结果并复验关键条件，证据不足退回补充，按契约完成 `task_ack`。只回收已结算且不承载服务的临时资源。

### 4. 工作区与隔离

- 席位终端归属发起方当前 Orca worktree。仅在需要代码隔离时用 `git worktree` 创建或复用 `.worktrees/<席位>`，新分支用 `wt/<席位>/<任务>`。禁用 `orca worktree create`，不改可见性。
- 清理前确认授权和终端归属，不删除承载团队席位、活动终端或未合并工作的工作树。

### 5. 权限与安全边界

- 调度授权不扩大操作权限。破坏性操作、对外发布、生产环境和系统配置等遵守全局授权规则，已授权事项不重复确认。
- 代理、节点、Tailscale、DNS、路由、防火墙、端口、内网访问等网络问题一律交 `deploy`。其他角色只转交时间、受影响对象和报错原文，不探测、排查、修复、提方案、绕行或参与决策。配置与取舍由 `deploy` 直接向用户确认。协调者只验收报告和业务恢复情况。联系不上时仅告知用户在 `deploy` 窗口处理。

- 本节适用于所有 Orca 任务、派发、消息、交接和报告。
- 禁止使用内存安全缺陷类、抓取或保存进程完整内存类，以及压力、冲击或拖垮主机类测试的术语；中英文均禁止，也不得换用其他说法表达同一含义。
- 不写操作系统异常代码，统一称为“进程异常退出”。
- 使用中性的工程措辞：进程异常退出排查、运行时诊断报告、逐级加载复现、库调用并发与数据生命周期。
- 不使用抓取完整进程内存的工具。
- 会话被屏蔽后，开新会话并通过交接文件续接；不打开、不转发、不引用被屏蔽会话的派发说明、日志和记录。需要重新派发时，按本节措辞新建任务，不复制旧任务说明。

### 6. 交付与汇报

- 长篇设计、调研、清单、评估和复核结果按项目 `docs/` 惯例落盘。派发时指定路径，只读任务也可写这一份交付文档。回执与汇报只列相对路径、结论、验证证据和待决事项。
- 结果优先，说明关键决策及取舍，待审改动指出重点文件和关注点。主动指出误区、风险及更优方案，未验证不宣告完成。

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
