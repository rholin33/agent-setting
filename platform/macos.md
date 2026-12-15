## macOS Shell 与工具链规范

本节适用于 macOS 宿主机上运行的 Agent 编写、执行或向用户输出终端命令与脚本的场景（明确面向 Linux 容器/远端主机执行时，单独标注目标环境，禁止与 Windows PowerShell 混写）。

### 1. 默认 Shell 与 BSD 工具链差异
- 默认使用 **`zsh` / POSIX** 兼容语法，禁止输出 PowerShell 专属写法（如 `$env:`、`Join-Path`、`Get-ChildItem`、`@(...)`）。
- 不默认假设 GNU 工具参数：原地替换优先用 `sed -i ''`（非 GNU `sed -i`）或直接用 `python3`；使用 `stat`、`date`、`grep`、`tar` 时遵循 macOS BSD 选项或选用跨平台 `python3` 实现。
- Python 入口显式使用 `python3`（不假设系统存在 `python` 命令）。

### 2. 防终端软换行破坏复制粘贴
提供给用户复制执行的命令同样需要防止终端软换行注入硬 `\n` 导致截断：
- **单行宽度上限**：每行尽量控制在 **65–72 个可见字符以内**。
- **长命令拆解模式**：先用短变量收拢长路径/仓库前缀/URL；多参数外部命令使用 `zsh` 数组 `args=( ... )` 后 `"${args[@]}"` 传参，或使用单引号 Here-Doc `<<'EOF'`；超过约 10–15 行时优先生成 `.sh` 脚本（遵循临时产物目录规范），仅给用户输出一行短执行命令。

### 3. macOS 专属系统边界
- Keychain、Cockpit、LaunchAgents 及 AGY 账号切换等 macOS 专属维护能力，按需遵循对应 skill 文档执行，不混入普通终端脚本，也不在配置同步时擅自启停服务或代理。
