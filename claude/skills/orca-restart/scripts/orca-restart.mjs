#!/usr/bin/env node
/**
 * orca-restart: 在原窗格保留原会话重启当前或指定的 Orca 本地席位。
 *
 * 支持模式：
 *   /orca-restart                  重启当前所在席位（自重启自动走 detached worker 防断链）
 *   /orca-restart idle             重启当前 worktree 所有空闲（不在工作）的本地席位
 *   /orca-restart all              重启当前 worktree 所有空闲本地席位（加 --force 包含忙碌席位）
 *   /orca-restart agy|codex|...    按 provider 重启空闲本地席位（加 --force 包含忙碌席位）
 *   /orca-restart <r1> [r2 ...]    重启指定的一个或多个本地席位
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const RUNTIME_ROOT = path.resolve(
  process.env.ORCA_TEAM_HOME || path.join(os.homedir(), '.orca', 'roles', 'ccb-team')
);
const LIB_DIR = path.join(RUNTIME_ROOT, 'lib');
const BIN_SCRIPT = path.join(RUNTIME_ROOT, 'bin', 'orca-team.mjs');
const PROVIDERS = new Set(['agy', 'codex', 'claude', 'omp', 'pi']);

function libUrl(name) {
  return pathToFileURL(path.join(LIB_DIR, name)).href;
}

async function loadOrcaLibs() {
  if (!fs.existsSync(BIN_SCRIPT)) {
    throw new Error(`未找到 orca-team 运行时入口：${BIN_SCRIPT}`);
  }
  const [team, platform, remoteSwitch, orcaMod] = await Promise.all([
    import(libUrl('team.mjs')),
    import(libUrl('platform.mjs')),
    import(libUrl('remote-switch.mjs')),
    import(libUrl('orca.mjs')),
  ]);
  return { team, platform, remoteSwitch, orcaMod };
}

function parseCliArgs(argv) {
  const opts = {
    targets: [],
    project: null,
    profile: null,
    provider: null,
    idle: false,
    all: false,
    force: false,
    dryRun: false,
    status: false,
    foreground: false,
    worker: null,
    help: false,
  };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--idle') opts.idle = true;
    else if (arg === '--all') opts.all = true;
    else if (arg === '--force' || arg === '-f') opts.force = true;
    else if (arg === '--dry-run') opts.dryRun = true;
    else if (arg === '--status') opts.status = true;
    else if (arg === '--foreground') opts.foreground = true;
    else if (arg === '--project') opts.project = argv[++i] ?? null;
    else if (arg.startsWith('--project=')) opts.project = arg.slice('--project='.length);
    else if (arg === '--profile') opts.profile = argv[++i] ?? null;
    else if (arg.startsWith('--profile=')) opts.profile = arg.slice('--profile='.length);
    else if (arg === '--provider') opts.provider = (argv[++i] ?? '').toLowerCase() || null;
    else if (arg.startsWith('--provider=')) opts.provider = arg.slice('--provider='.length).toLowerCase() || null;
    else if (arg === '--role') { const r = argv[++i]; if (r) opts.targets.push(r); }
    else if (arg.startsWith('--role=')) { const r = arg.slice('--role='.length); if (r) opts.targets.push(r); }
    else if (arg === '--worker') opts.worker = argv[++i] ?? null;
    else if (arg.startsWith('--worker=')) opts.worker = arg.slice('--worker='.length);
    else if (arg.startsWith('-')) throw new Error(`未知参数：${arg}`);
    else opts.targets.push(arg);
  }
  return opts;
}

function usage() {
  return [
    '用法：node scripts/orca-restart.mjs [idle|all|agy|codex|<席位名>...] [选项]',
    '  不带参数时，重启当前所在席位（保留原窗格与原会话）。',
    '  idle                 重启当前 worktree 所有空闲（不在工作）的本地席位',
    '  all                  重启当前 worktree 所有本地席位（默认跳过忙碌席位，加 --force 强制包含）',
    '  agy|codex|omp|pi|claude  按 provider 筛选本地席位（默认跳过忙碌席位，加 --force 强制包含）',
    '  <role1> [role2 ...]  重启指定的一个或多个本地席位',
    '选项：',
    '  --project PATH       指定项目/worktree 路径（默认当前工作目录）',
    '  --profile sp|default 显式指定 team profile（默认自动探测）',
    '  --force, -f          批量模式下允许中断正在工作的席位',
    '  --status             只读查看当前 worktree 全部席位的忙闲与归属状态',
    '  --dry-run            只读输出将要重启与跳过的席位清单，不执行实际重启',
    '  --foreground         强制前台同步执行（仅外部终端使用；包含自身时默认 detached）',
  ].join('\n');
}

function inferProjectPath(explicitProject, platform) {
  if (explicitProject) {
    return platform.normalizeProject(fs.realpathSync(explicitProject));
  }
  const wtId = process.env.ORCA_WORKTREE_ID || process.env.ORCA_WORKSPACE_ID || '';
  const sepIdx = wtId.indexOf('::');
  if (sepIdx > 0) {
    const candidate = wtId.slice(sepIdx + 2);
    if (candidate && fs.existsSync(candidate)) {
      return platform.normalizeProject(fs.realpathSync(candidate));
    }
  }
  return platform.normalizeProject(fs.realpathSync(process.cwd()));
}

function candidateHomes(requestedProfile) {
  const spHome = path.join(RUNTIME_ROOT, 'profiles', 'sp');
  if (requestedProfile === 'sp') return [{ profile: 'sp', home: spHome }];
  if (requestedProfile === 'default') return [{ profile: 'default', home: RUNTIME_ROOT }];
  const list = [];
  if (fs.existsSync(spHome)) list.push({ profile: 'sp', home: spHome });
  list.push({ profile: 'default', home: RUNTIME_ROOT });
  return list;
}

function readLocalTerminalReceipt(projectDir, subdir, role) {
  const file = path.join(projectDir, subdir, role, 'local-terminal.json');
  if (!fs.existsSync(file)) return null;
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    return null;
  }
}

function resolveTeamContext({ project, requestedProfile, libs }) {
  const { team, remoteSwitch } = libs;
  const envHandle = process.env.ORCA_TERMINAL_HANDLE || null;
  const envPane = process.env.ORCA_PANE_KEY || process.env.ORCA_AGENT_PANE || null;
  const found = [];

  for (const { profile, home } of candidateHomes(requestedProfile)) {
    const files = team.projectFiles(home, project);
    if (!fs.existsSync(files.state) || !fs.existsSync(files.config)) continue;
    const state = team.readJson(files.state);
    const layout = team.readLayout(home, project, files.config);
    const continuity = remoteSwitch.readRemoteSwitches({ home, project });
    const configuredRoles = layout.tabs.flatMap(tab => tab.agents);

    let selfRole = null;
    let selfRemoteRole = null;
    for (const role of configuredRoles) {
      for (const subdir of ['claude-runtime', 'agy-runtime', 'grok-runtime']) {
        const receipt = readLocalTerminalReceipt(files.directory, subdir, role);
        const h = receipt?.terminal?.handle;
        const pane = receipt?.terminal?.paneKey ||
          (receipt?.terminal?.tabId && receipt?.terminal?.leafId
            ? `${receipt.terminal.tabId}:${receipt.terminal.leafId}` : null);
        if ((envHandle && h === envHandle) || (envPane && pane === envPane)) {
          selfRemoteRole = role;
        }
      }
      const saved = state.agents?.[role];
      if (!saved) continue;
      const byHandle = Boolean(envHandle && saved.handle === envHandle);
      const byPane = Boolean(envPane && saved.tabId && saved.leafId && `${saved.tabId}:${saved.leafId}` === envPane);
      if (byHandle || byPane) selfRole = role;
    }

    found.push({ profile, home, project, files, state, layout, continuity, configuredRoles, selfRole, selfRemoteRole });
  }

  if (found.length === 0) {
    throw new Error(`项目 ${project} 尚未初始化 orca-sp 或 orca-team。`);
  }
  if (found.length === 1) return found[0];
  const matchedSelf = found.filter(item => item.selfRole || item.selfRemoteRole);
  if (matchedSelf.length === 1) return matchedSelf[0];
  // 默认优先 sp（若当前目录就是 .worktrees/orca-sp）
  const sp = found.find(item => item.profile === 'sp');
  if (sp && project.toLowerCase().includes('orca-sp')) return sp;
  throw new Error(`在多个 profile 中均检测到项目配置（${found.map(f => f.profile).join(', ')}），请显式传入 --profile sp 或 --profile default。`);
}

async function inspectSeatState({ role, ctx, terminalMap, libs }) {
  const saved = ctx.state.agents?.[role];
  const remoteEntry = ctx.continuity.roles?.[role];
  if (remoteEntry?.runtime || remoteEntry?.pending) {
    return {
      role,
      kind: 'remote',
      provider: remoteEntry.runtime || 'remote',
      pending: Boolean(remoteEntry.pending),
      idle: null,
      reason: `远端托管（runtime=${remoteEntry.runtime || 'pending'}）`,
    };
  }
  if (!saved) {
    return { role, kind: 'uninitialized', provider: null, idle: false, reason: '尚未初始化本地会话' };
  }
  const key = saved.tabId && saved.leafId ? `${saved.tabId}:${saved.leafId}` : null;
  const row = (key && terminalMap.get(key)) || null;
  if (!row || !row.connected || row.orphaned) {
    return { role, kind: 'offline', provider: saved.agent, handle: saved.handle || null, idle: false, reason: '窗格未连接或已断开' };
  }
  let waitSatisfied = false;
  let blockedReason = null;
  try {
    const w = await libs.orcaMod.orca(['terminal', 'wait', '--terminal', row.handle, '--for', 'tui-idle', '--timeout-ms', '1500']);
    waitSatisfied = Boolean(w?.wait?.satisfied);
    blockedReason = w?.wait?.blockedReason || null;
  } catch (err) {
    blockedReason = err.message;
  }
  let draft = '';
  let hasActiveHint = false;
  try {
    const s = await libs.orcaMod.orca(['terminal', 'read', '--terminal', row.handle, '--screen']);
    const term = s?.terminal;
    draft = term?.draft ?? '';
    const tailText = (term?.tail || []).slice(-10).join('\n');
    hasActiveHint = /esc to (?:cancel|interrupt)|Working\s*\(|● Swarm\([^\n]*\)\s+Running/i.test(tailText);
  } catch {
    hasActiveHint = true;
  }
  const hasDraft = typeof draft === 'string' && draft.trim() !== '';
  const idle = waitSatisfied && !hasDraft && !hasActiveHint;
  const reason = idle
    ? '空闲'
    : hasDraft
      ? '输入框有未提交草稿'
      : hasActiveHint
        ? '正在执行任务'
        : `未达到 tui-idle${blockedReason ? ` (${blockedReason})` : ''}`;
  return {
    role,
    kind: 'local',
    provider: saved.agent,
    handle: row.handle,
    idle,
    hasDraft,
    reason,
  };
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function runOrcaRestart(plan, log) {
  const args = [
    BIN_SCRIPT,
    ...(plan.profile === 'sp' ? ['--profile', 'sp'] : []),
    'restart',
    ...plan.roles,
    '--no-repair',
    '--project', plan.project,
  ];
  log(`[orca-restart] running: ${process.execPath} ${args.join(' ')}`);
  const res = spawnSync(process.execPath, args, {
    cwd: plan.project,
    encoding: 'utf8',
    windowsHide: true,
  });
  if (res.stdout) log(res.stdout.trimEnd());
  if (res.stderr) log(res.stderr.trimEnd());
  if (res.status !== 0) {
    throw new Error(`orca-team restart 退出码 ${res.status}`);
  }
  return {
    status: 'completed',
    profile: plan.profile,
    project: plan.project,
    restarted: plan.roles,
    skipped: plan.skipped,
  };
}

function collectWorkerEnv() {
  const keys = [
    'PATH',
    'Path',
    'ORCA_CLI_COMMAND',
    'ORCA_TEAM_HOME',
    'ORCA_DEV_REPO_ROOT',
    'ORCA_WINDOWS_CLI_PATH_PREFIX',
    'ORCA_USER_DATA_PATH',
    'CODEX_HOME',
    'PI_CODING_AGENT_DIR',
    'CLAUDE_CONFIG_DIR',
  ];
  const out = {};
  for (const k of keys) {
    if (process.env[k]) out[k] = process.env[k];
  }
  return out;
}

function psSingleQuote(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}

function spawnDetachedWorker({ scriptPath, planFile, cwd }) {
  if (process.platform === 'win32') {
    const cmdLine = `"${process.execPath}" "${scriptPath}" --worker "${planFile}"`;
    const ps = [
      `$startup = New-CimInstance -ClassName Win32_ProcessStartup -Property @{ ShowWindow = [uint16]0 } -ClientOnly`,
      `$res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = ${psSingleQuote(cmdLine)}; CurrentDirectory = ${psSingleQuote(cwd)}; ProcessStartupInformation = $startup }`,
      `Write-Output (@{ returnValue = $res.ReturnValue; pid = $res.ProcessId } | ConvertTo-Json -Compress)`,
    ].join('; ');
    const encoded = Buffer.from(ps, 'utf16le').toString('base64');
    const r = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-EncodedCommand', encoded], {
      encoding: 'utf8',
      windowsHide: true,
      timeout: 15_000,
    });
    if (r.error) throw r.error;
    if (r.status !== 0) {
      throw new Error(`启动独立后台 worker 失败（powershell exit=${r.status}）：${(r.stderr || r.stdout || '').trim()}`);
    }
    const parsed = JSON.parse((r.stdout || '').trim().split(/\r?\n/).at(-1));
    if (parsed.returnValue !== 0 || !parsed.pid) {
      throw new Error(`Win32_Process.Create 返回失败：returnValue=${parsed.returnValue}`);
    }
    return parsed.pid;
  }
  const workerEnv = { ...process.env };
  delete workerEnv.ORCA_TERMINAL_HANDLE;
  delete workerEnv.ORCA_PANE_KEY;
  delete workerEnv.ORCA_AGENT_PANE;
  const child = spawn(process.execPath, [scriptPath, '--worker', planFile], {
    cwd,
    env: workerEnv,
    detached: true,
    stdio: 'ignore',
  });
  child.unref();
  return child.pid;
}

async function runWorker(planFile, libs) {
  if (process.platform !== 'win32') {
    process.on('SIGHUP', () => {});
  }
  const plan = JSON.parse(fs.readFileSync(planFile, 'utf8'));
  if (plan.env && typeof plan.env === 'object') {
    for (const [k, v] of Object.entries(plan.env)) {
      if (typeof v === 'string' && v) process.env[k] = v;
    }
  }
  delete process.env.ORCA_TERMINAL_HANDLE;
  delete process.env.ORCA_PANE_KEY;
  delete process.env.ORCA_AGENT_PANE;

  const log = line => {
    const entry = `[${new Date().toISOString()}] ${line}\n`;
    if (plan.logFile) {
      fs.appendFileSync(plan.logFile, entry, 'utf8');
    } else {
      process.stdout.write(entry);
    }
  };
  try {
    log(`[orca-restart-worker] started pid=${process.pid}`);
    if (plan.selfHandle) {
      log(`[orca-restart-worker] waiting for self seat ${plan.selfRole} (${plan.selfHandle}) to finish current turn...`);
      await sleep(2500);
      try {
        await libs.orcaMod.orca(['terminal', 'wait', '--terminal', plan.selfHandle, '--for', 'tui-idle', '--timeout-ms', '15000']);
        log(`[orca-restart-worker] self seat reached tui-idle`);
      } catch (err) {
        log(`[orca-restart-worker] tui-idle wait note: ${err.message}; proceeding with native restart`);
      }
    }
    runOrcaRestart(plan, log);
    log(`[orca-restart-worker] done`);
  } catch (error) {
    log(`[orca-restart-worker] ERROR: ${error.stack || error.message}`);
    process.exitCode = 1;
  } finally {
    try {
      fs.unlinkSync(planFile);
    } catch {
      // ignore cleanup error
    }
  }
}

async function main() {
  const opts = parseCliArgs(process.argv.slice(2));
  if (opts.help) {
    console.log(usage());
    return;
  }
  const libs = await loadOrcaLibs();
  if (opts.worker) {
    await runWorker(opts.worker, libs);
    return;
  }

  const project = inferProjectPath(opts.project, libs.platform);
  const ctx = resolveTeamContext({ project, requestedProfile: opts.profile, libs });
  const listed = await libs.orcaMod.orca(['terminal', 'list', '--worktree', `path:${project}`]);
  const terminalMap = new Map();
  for (const row of listed.terminals || []) {
    if (row.tabId && row.leafId) terminalMap.set(`${row.tabId}:${row.leafId}`, row);
  }

  const inspected = [];
  for (const role of ctx.configuredRoles) {
    inspected.push(await inspectSeatState({ role, ctx, terminalMap, libs }));
  }
  const byRole = new Map(inspected.map(item => [item.role, item]));

  if (opts.status) {
    console.log(JSON.stringify({
      profile: ctx.profile,
      project,
      selfRole: ctx.selfRole,
      selfRemoteRole: ctx.selfRemoteRole,
      seats: inspected,
    }, null, 2));
    return;
  }

  // 解析用户意图：无参 -> 当前席位；idle/all/provider -> 批量筛选；其余 -> 显式席位名列表
  let mode = 'explicit';
  const explicitRoles = [];
  if (opts.idle) mode = 'idle';
  else if (opts.all) mode = 'all';
  else if (opts.provider) mode = 'provider';
  else if (opts.targets.length === 0) mode = 'self';
  else if (opts.targets.length === 1 && opts.targets[0].toLowerCase() === 'idle') mode = 'idle';
  else if (opts.targets.length === 1 && opts.targets[0].toLowerCase() === 'all') mode = 'all';
  else if (opts.targets.length === 1 && PROVIDERS.has(opts.targets[0].toLowerCase()) && !byRole.has(opts.targets[0])) {
    mode = 'provider';
    opts.provider = opts.targets[0].toLowerCase();
  } else {
    for (const name of opts.targets) {
      if (!byRole.has(name)) {
        throw new Error(`未知席位：${name}（当前项目可用席位：${ctx.configuredRoles.join(', ')}）`);
      }
      if (!explicitRoles.includes(name)) explicitRoles.push(name);
    }
  }

  const selected = [];
  const skipped = [];

  if (mode === 'self') {
    if (ctx.selfRemoteRole) {
      throw new Error(
        `当前终端是远端托管席位 ${ctx.selfRemoteRole} 的本地展示窗格，不走本地 orca-team restart；如需重启远端会话请按远端会话恢复流程操作，或用 orca-restart idle 重启本机空闲席位。`
      );
    }
    if (!ctx.selfRole) {
      throw new Error(
        `当前终端未绑定到本地 Orca 席位，无法执行无参自重启。请指定席位名或使用 /orca-restart idle（当前席位：${ctx.configuredRoles.join(', ')}）。`
      );
    }
    const info = byRole.get(ctx.selfRole);
    if (info.kind !== 'local') {
      throw new Error(`当前席位 ${ctx.selfRole} 无法本地重启：${info.reason}`);
    }
    selected.push(ctx.selfRole);
  } else if (mode === 'explicit') {
    for (const role of explicitRoles) {
      const info = byRole.get(role);
      if (info.kind === 'remote') {
        throw new Error(`席位 ${role} 属于${info.reason}，拒绝执行本地 restart。`);
      }
      if (info.kind !== 'local') {
        throw new Error(`席位 ${role} 无法重启：${info.reason}`);
      }
      selected.push(role);
    }
  } else {
    for (const info of inspected) {
      if (info.kind !== 'local') {
        skipped.push({ role: info.role, reason: info.reason });
        continue;
      }
      if (mode === 'provider' && info.provider !== opts.provider) {
        continue;
      }
      // 批量模式下：idle 永远跳过忙碌；all/provider 默认跳过忙碌，仅 --force 强制包含；
      // 若包含当前调用者自身（因当前正在执行 /orca-restart 命令而显示 working），放行并交由 detached worker 等回合结束后重启。
      const isSelf = info.role === ctx.selfRole;
      if (!info.idle && !isSelf && (mode === 'idle' || !opts.force)) {
        skipped.push({ role: info.role, reason: info.reason });
        continue;
      }
      selected.push(info.role);
    }
  }

  if (selected.length === 0) {
    console.log(JSON.stringify({
      status: 'noop',
      mode,
      profile: ctx.profile,
      project,
      message: '没有符合条件的待重启本地席位。',
      skipped,
    }, null, 2));
    return;
  }

  // 若待重启列表包含自身，把自身排到最后，避免先中断自己
  const includesSelf = Boolean(ctx.selfRole && selected.includes(ctx.selfRole));
  const orderedRoles = includesSelf
    ? [...selected.filter(r => r !== ctx.selfRole), ctx.selfRole]
    : selected;

  const plan = {
    version: 1,
    mode,
    profile: ctx.profile,
    project,
    roles: orderedRoles,
    skipped,
    includesSelf,
    selfRole: includesSelf ? ctx.selfRole : null,
    selfHandle: includesSelf ? byRole.get(ctx.selfRole)?.handle || null : null,
  };

  if (opts.dryRun) {
    console.log(JSON.stringify({ status: 'dry-run', ...plan }, null, 2));
    return;
  }

  if (includesSelf && !opts.foreground) {
    const repairDir = path.join(ctx.files.directory, 'runtime-repairs');
    fs.mkdirSync(repairDir, { recursive: true });
    const ts = new Date().toISOString().replace(/[:.]/g, '-');
    const planFile = path.join(repairDir, `orca-restart-plan-${ts}.json`);
    const logFile = path.join(repairDir, `orca-restart-${ts}.log`);
    const workerPlan = { ...plan, logFile, env: collectWorkerEnv() };
    fs.writeFileSync(planFile, JSON.stringify(workerPlan, null, 2) + '\n', 'utf8');
    const pid = spawnDetachedWorker({ scriptPath: process.argv[1], planFile, cwd: project });
    console.log(JSON.stringify({
      status: 'scheduled',
      mode: 'detached-self-restart',
      pid,
      profile: ctx.profile,
      project,
      roles: orderedRoles,
      skipped,
      logFile,
    }, null, 2));
    return;
  }

  const result = runOrcaRestart(plan, line => console.error(line));
  console.log(JSON.stringify(result, null, 2));
}

main().catch(error => {
  console.error(`orca-restart error: ${error.message}`);
  process.exitCode = 1;
});
