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

### 4. 命令入口、文件锁与跨平台行尾
- Python 入口默认使用 `python`（避免 `python3` 误触 Microsoft Store 占位别名）；不默认假设宿主机已安装 `rg`、`sed`、`awk`、`grep` 等 Unix 工具，优先使用原生 `pwsh` Cmdlet、`git grep` 或 `python`。
- Windows 下被打开句柄占用的文件或目录（如浏览器 profile、SQLite、日志文件、活动工作目录）无法直接删除或覆盖；清理、移动或替换前须先关闭本轮打开的文件句柄与自启进程。
- 生成面向 Linux/容器执行的脚本与配置（如 `.sh`、Docker 入口脚本）时显式保持 LF 行尾，避免 Windows CRLF 导致 `bad interpreter` 执行失败。
