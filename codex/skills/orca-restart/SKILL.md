---
name: orca-restart
description: >-
  在原窗格保留原会话重启当前或指定的 Orca 本地席位（支持无参自重启、idle 重启全部空闲席位、按 provider 或席位名批量重启），
  自动跳过远端托管席位并默认保护正在工作的席位，自重启时通过 detached worker 防止中断断链。
  当用户输入 `/orca-restart`、`$orca-restart` 或要求快速重启当前/空闲席位时使用。
---

# Orca Restart (`/orca-restart`)

用于在**原窗格**内安全重启当前或指定的 Orca 本地席位（`orca-sp` / `orca-team`），**完整保留原会话绑定**，自动重新加载最新全局规则、技能与本地配置。

## 支持用法

- `/orca-restart`（不带参数）：重启**当前所在席位**。
- `/orca-restart idle`：重启当前 worktree 中**所有空闲（不在工作、无未提交草稿）**的本地席位，自动跳过正在工作与远端托管的席位。
- `/orca-restart all`：重启当前 worktree 中所有空闲本地席位（如需连同忙碌席位一起重启，显式加 `--force`）。
- `/orca-restart agy` / `/orca-restart codex`（等 provider）：重启当前 worktree 中使用该 CLI 的所有空闲本地席位（加 `--force` 包含忙碌席位）。
- `/orca-restart <seat1> [seat2 ...]`：重启指定的一个或多个本地席位（例如 `/orca-restart deploy coder`）。
- 只读查看 / 预检：`--status` 查看所有席位实时忙闲，`--dry-run` 预检将重启和跳过的席位清单。

## 执行步骤

1. **解析脚本路径**：使用本技能目录下的 `scripts/orca-restart.mjs`（与本 `SKILL.md` 同级）。
2. **直接调用脚本（禁止手动杀进程或跳过忙闲检查）**：
   - 重启当前席位：
     ```text
     node <本技能目录>/scripts/orca-restart.mjs
     ```
   - 重启全部空闲席位：
     ```text
     node <本技能目录>/scripts/orca-restart.mjs idle
     ```
   - 重启指定席位：
     ```text
     node <本技能目录>/scripts/orca-restart.mjs deploy coder
     ```
3. **根据脚本输出收尾**：
   - 若返回 `"status": "scheduled"`（待重启清单包含当前席位自身）：
     - **立刻**向用户回复 1–2 句简体中文确认（说明将重启的席位、跳过的忙碌/远端席位与日志路径 `logFile`），**立即结束当前回合，不再调用任何工具**，让脱离进程树的后台 worker 等待本回合落盘空闲后完成重启。
   - 若返回 `"status": "completed"`（外部终端同步重启完成）：
     - 汇报已重启的席位清单、跳过的席位及原因。
   - 若返回 `"status": "noop"` 或退出码非 0：
     - 如实汇报原因（如当前无空闲席位、远端托管席位不走本地 restart 等），不强行中断忙碌席位。

## 安全与边界

- **防自杀断链**：当目标列表包含当前席位自身时，以 `detached: true` 启动独立 worker，将自身排在队列末尾并先等待当前回合落盘 `tui-idle`，再调用 `orca-team restart ... --no-repair`。
- **忙碌保护**：批量模式（`idle` / `all` / 按 provider）默认逐个核对 `tui-idle`、输入草稿和运行态标识，自动跳过正在工作的席位，不打断进行中任务。
- **远端托管保护**：自动跳过远端托管席位（如远端 Claude `master` / `fix`），避免误操作本地回退窗格。
- **保留历史**：始终复用 `orca-team restart` 原生原会话恢复链路，绝不新建会话替代原会话，也不关闭或重建席位窗格。
