---
name: orca-swc
description: >-
  在当前 Orca 席位同侧切换 harness 并保留上下文交接（本地席位：本地↔本地；远端席位：同主机远端↔远端），
  支持 `/orca-swc <harness>` 显式切换与 `/orca-swc`（无参）恢复到同侧上一次的 harness 并保留当前对话交接。
  当用户输入 `/orca-swc`、`$orca-swc` 或要求切换/恢复当前席位 harness 时使用。
---

# Orca Switch Harness (`/orca-swc`)

在**当前 Orca 席位**（`orca-sp` / `orca-team`）同侧切换 harness 并保留最新对话交接：
- **本地席位 → 本地席位**：在本机原窗格内切换本地 CLI（`agy` / `codex` / `claude` / `omp` / `pi`）。
- **远端席位 → 远端席位**：留在**同一远端主机**切换远端 runtime（`claude` / `codex` / `agy` / `omp` / `grok` / `pi`）。
- **无参 `/orca-swc`**：恢复到**同侧上一次使用过的 harness**，并将当前最新对话完整交接过去。
- 不做本地与远端之间的跨端迁移（跨端请用 `orca-remote` / `orca-sp remote`）。

## 用法

- `/orca-swc agy` / `/orca-swc codex` / `/orca-swc claude` / `/orca-swc omp` / `/orca-swc pi` / `/orca-swc grok`（`grok` 仅远端支持）
- `/orca-swc`（不带参数）：恢复同侧上一次 harness 并交接当前对话
- 可选：`--model <id>`、`--thinking <level>`（本地有效）、`--role <seat>`、`--status`、`--dry-run`

## 执行步骤

1. **确认执行位置**：脚本依赖本机 `~/.orca/roles/ccb-team` 与本机 `orca` CLI；若你当前运行在远端主机内，不要尝试在远端执行，直接告知用户在本机终端运行：
   ```text
   node ~/.gemini/config/skills/orca-swc/scripts/orca-swc.mjs <参数> --role <当前席位名> --project <本机项目路径>
   ```
2. **在本机调用同目录 `scripts/orca-swc.mjs`（禁止手改配置或手动杀进程）**：
   ```text
   node <本技能目录>/scripts/orca-swc.mjs agy
   node <本技能目录>/scripts/orca-swc.mjs
   ```
3. **按脚本输出收尾**：
   - `"status": "scheduled"`（自切换 detached 模式）：**立刻**回复 1–2 句简体中文确认（说明席位、切换方向、`logFile`），**立即结束当前回合、不再调用工具**。
   - `"status": "completed"`：汇报切换前后 harness/模型与交接文档或历史路径。
   - `"status": "pending_handoff"`：如实说明已拉起远端交接协调流程，待结算后生效。
   - 退出码非 0：如实报告错误原文与允许目标，不做绕行。

## 安全与边界

- **本地 ↔ 本地**：复用原生 `switchProviders` + `prepareHandoff` + `start --group <role> --no-pick --no-repair`，切离前失败自动回滚 `role-config.json`。
- **远端 ↔ 远端**：复用原生 `orca-team remote --remote <rt>:<role> --environment <当前远端主机>`，仅在归属结算后写入 `swc-history.json`；存在未结算 `pending` 时拒绝重复发起。
- **不跨端**：本地席位不会切去远端，远端席位不会切回本机。
