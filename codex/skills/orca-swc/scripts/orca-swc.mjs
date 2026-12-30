#!/usr/bin/env node
/**
 * orca-swc: 在当前 Orca 席位同侧切换 harness 并保留上下文交接：
 *   - 本地席位：本地 ↔ 本地（原窗格复用 orca-team switchProviders / prepareHandoff）
 *   - 远端席位：远端 ↔ 远端（同远端主机复用 orca-team remote --remote <rt>:<role>）
 *   - 无参 `/orca-swc`：恢复到同侧上一次使用的 harness 并保留当前对话交接。
 *
 * 不做跨端迁移（本地↔远端仍由 orca-remote / orca-sp remote 负责）。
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

const LOCAL_ALIASES = new Map([
  ['agy', 'agy'],
  ['antigravity', 'agy'],
  ['codex', 'codex'],
  ['claude', 'claude'],
  ['claude-code', 'claude'],
  ['omp', 'omp'],
  ['pi', 'pi'],
]);

const REMOTE_ALIASES = new Map([
  ...LOCAL_ALIASES,
  ['grok', 'grok'],
]);

function libUrl(name) {
  return pathToFileURL(path.join(LIB_DIR, name)).href;
}

async function loadOrcaLibs() {
  if (!fs.existsSync(BIN_SCRIPT)) {
    throw new Error(
      `当前环境未找到本机 orca-team 运行时入口（${BIN_SCRIPT}）。若在远端主机内，请在本机管理终端运行本脚本并传 --role <席位名> --project <本机项目路径>。`
    );
  }
  const [
    team,
    platform,
    roleConfig,
    seatPolicy,
    modelSync,
    remoteSwitch,
    agy,
    localModels,
    orcaMod,
  ] = await Promise.all([
    import(libUrl('team.mjs')),
    import(libUrl('platform.mjs')),
    import(libUrl('role-config.mjs')),
    import(libUrl('seat-policy.mjs')),
    import(libUrl('model-sync.mjs')),
    import(libUrl('remote-switch.mjs')),
    import(libUrl('agy.mjs')),
    import(libUrl('local-model-config.mjs')),
    import(libUrl('orca.mjs')),
  ]);
  return { team, platform, roleConfig, seatPolicy, modelSync, remoteSwitch, agy, localModels, orcaMod };
}

function parseCliArgs(argv) {
  const opts = {
    target: null,
    role: null,
    project: null,
    profile: null,
    model: null,
    thinking: null,
    dryRun: false,
    status: false,
    foreground: false,
    worker: null,
    help: false,
  };
  const positionals = [];
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--dry-run') opts.dryRun = true;
    else if (arg === '--status') opts.status = true;
    else if (arg === '--foreground') opts.foreground = true;
    else if (arg === '--role') opts.role = argv[++i] ?? null;
    else if (arg.startsWith('--role=')) opts.role = arg.slice('--role='.length);
    else if (arg === '--project') opts.project = argv[++i] ?? null;
    else if (arg.startsWith('--project=')) opts.project = arg.slice('--project='.length);
    else if (arg === '--profile') opts.profile = argv[++i] ?? null;
    else if (arg.startsWith('--profile=')) opts.profile = arg.slice('--profile='.length);
    else if (arg === '--model') opts.model = argv[++i] ?? null;
    else if (arg.startsWith('--model=')) opts.model = arg.slice('--model='.length);
    else if (arg === '--thinking') opts.thinking = argv[++i] ?? null;
    else if (arg.startsWith('--thinking=')) opts.thinking = arg.slice('--thinking='.length);
    else if (arg === '--worker') opts.worker = argv[++i] ?? null;
    else if (arg.startsWith('--worker=')) opts.worker = arg.slice('--worker='.length);
    else if (arg.startsWith('-')) throw new Error(`未知参数：${arg}`);
    else positionals.push(arg);
  }
  if (positionals.length > 1) {
    throw new Error(`最多接受一个目标 harness 参数，收到多余参数：${positionals.slice(1).join(' ')}`);
  }
  if (positionals.length === 1) {
    const token = positionals[0].trim().toLowerCase();
    const normalized = REMOTE_ALIASES.get(token);
    if (!normalized) {
      throw new Error(`不支持的目标 harness：${positionals[0]}（本地支持：agy, codex, claude, omp, pi；远端另支持：grok）`);
    }
    opts.target = normalized;
  }
  return opts;
}

function usage() {
  return [
    '用法：node scripts/orca-swc.mjs [agy|codex|claude|omp|pi|grok] [选项]',
    '  本地席位：在原窗格切换本地 harness（本地 ↔ 本地）',
    '  远端席位：在同一远端主机切换远端 harness（远端 ↔ 远端）',
    '  不带参数：恢复到同侧上一次使用的 harness，并保留当前对话交接',
    '选项：',
    '  --role NAME           指定席位名（在席位终端内调用时自动识别）',
    '  --project PATH        指定本机项目/worktree 路径（默认当前工作目录）',
    '  --profile sp|default  显式指定 team profile（默认自动探测）',
    '  --model MODEL         可选覆盖本地目标 harness 的模型 ID',
    '  --thinking LEVEL      可选覆盖本地目标 harness 的思考强度',
    '  --status              只读查看当前席位位置、当前与上一次 harness',
    '  --dry-run             只读输出切换计划 JSON，不执行实际切换',
    '  --foreground          前台同步执行（仅外部终端使用；自切换默认 detached）',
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

function resolveSeatContext({ project, requestedProfile, requestedRole, libs }) {
  const { team, remoteSwitch } = libs;
  const envHandle = process.env.ORCA_TERMINAL_HANDLE || null;
  const envPane = process.env.ORCA_PANE_KEY || process.env.ORCA_AGENT_PANE || null;
  const matches = [];
  const availableSummaries = [];

  for (const { profile, home } of candidateHomes(requestedProfile)) {
    const files = team.projectFiles(home, project);
    if (!fs.existsSync(files.state) || !fs.existsSync(files.config)) continue;
    const state = team.readJson(files.state);
    const layout = team.readLayout(home, project, files.config);
    const continuity = remoteSwitch.readRemoteSwitches({ home, project });
    const configuredRoles = layout.tabs.flatMap(tab => tab.agents);
    availableSummaries.push(`${profile}: ${configuredRoles.join(', ')}`);

    const findPresentationMatch = role => {
      for (const subdir of ['claude-runtime', 'agy-runtime', 'grok-runtime']) {
        const receipt = readLocalTerminalReceipt(files.directory, subdir, role);
        const h = receipt?.terminal?.handle;
        const pane = receipt?.terminal?.paneKey ||
          (receipt?.terminal?.tabId && receipt?.terminal?.leafId
            ? `${receipt.terminal.tabId}:${receipt.terminal.leafId}` : null);
        if ((envHandle && h === envHandle) || (envPane && pane === envPane)) {
          return { handle: h || envHandle, subdir };
        }
      }
      return null;
    };

    if (requestedRole) {
      if (!configuredRoles.includes(requestedRole)) continue;
      const saved = state.agents?.[requestedRole];
      const remoteEntry = continuity.roles?.[requestedRole] || null;
      const presMatch = findPresentationMatch(requestedRole);
      const isSelfLocal = Boolean(
        saved &&
        ((envHandle && saved.handle === envHandle) ||
          (envPane && saved.tabId && saved.leafId && `${saved.tabId}:${saved.leafId}` === envPane))
      );
      matches.push({
        profile, home, project, files, state, layout, continuity,
        role: requestedRole, saved, remoteEntry,
        isSelf: isSelfLocal || Boolean(presMatch),
        selfPresentation: presMatch,
      });
      continue;
    }

    for (const role of configuredRoles) {
      const saved = state.agents?.[role];
      const remoteEntry = continuity.roles?.[role] || null;
      const presMatch = findPresentationMatch(role);
      const byHandle = Boolean(saved && envHandle && saved.handle === envHandle);
      const byPane = Boolean(saved && envPane && saved.tabId && saved.leafId && `${saved.tabId}:${saved.leafId}` === envPane);
      if (presMatch || byHandle || byPane) {
        matches.push({
          profile, home, project, files, state, layout, continuity,
          role, saved, remoteEntry,
          isSelf: true,
          selfPresentation: presMatch,
        });
      }
    }
  }

  if (matches.length === 1) return matches[0];
  if (matches.length > 1) {
    throw new Error(
      `在多个 profile 中匹配到候选席位（${matches.map(m => `${m.profile}:${m.role}`).join(', ')}），请显式传入 --profile sp 或 --profile default。`
    );
  }
  if (requestedRole) {
    throw new Error(
      `在项目 ${project} 中未找到席位 ${requestedRole}。当前可用席位：${availableSummaries.join(' | ') || '（未初始化团队）'}`
    );
  }
  throw new Error(
    `当前终端未绑定到项目 ${project} 中的 Orca 席位（ORCA_TERMINAL_HANDLE=${envHandle || 'unset'}）。请在目标席位终端内调用，或显式传入 --role <席位名>。当前可用席位：${availableSummaries.join(' | ') || '（未初始化团队）'}`
  );
}

function historyFilePath(files) {
  return path.join(files.directory, 'swc-history.json');
}

function readSwcHistory(files) {
  const file = historyFilePath(files);
  if (!fs.existsSync(file)) return { version: 1, roles: {} };
  try {
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (parsed && typeof parsed === 'object' && parsed.roles && typeof parsed.roles === 'object') {
      return parsed;
    }
  } catch {
    // 损坏时按空历史回退
  }
  return { version: 1, roles: {} };
}

function writeSwcHistory(files, history) {
  const file = historyFilePath(files);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(history, null, 2) + '\n', 'utf8');
}

function cachedAgyPresets(home) {
  const candidates = [
    path.join(home, 'agy-models-cache.json'),
    path.join(RUNTIME_ROOT, 'agy-models-cache.json'),
  ];
  for (const file of new Set(candidates)) {
    try {
      if (!fs.existsSync(file)) continue;
      const presets = JSON.parse(fs.readFileSync(file, 'utf8'))?.presets;
      if (Array.isArray(presets) && presets.length) return presets;
    } catch {
      // ignore
    }
  }
  return [];
}

function resolveDefaultLocalChoice({ targetAgent, home, libs }) {
  const { seatPolicy, modelSync, agy, localModels } = libs;
  if (targetAgent === 'codex') {
    const codex = modelSync.readCodexConfig();
    if (codex.model) return { agent: 'codex', model: codex.model, thinking: codex.thinking ?? null };
    return {
      agent: 'codex',
      model: seatPolicy.CODEX_DEFAULT_PRESET.model,
      thinking: seatPolicy.CODEX_DEFAULT_PRESET.thinking,
    };
  }
  if (targetAgent === 'agy') {
    const presets = agy.curatedAgyModelPresets(cachedAgyPresets(home));
    return { agent: 'agy', model: agy.defaultAgyModel(presets), thinking: null };
  }
  if (targetAgent === 'claude') {
    return { agent: 'claude', model: seatPolicy.CLAUDE_MODELS[0], thinking: 'high' };
  }
  if (targetAgent === 'omp') {
    const resolved = localModels.resolveOmpDefault(localModels.readAgentModelCatalog({ agent: 'omp' }));
    return { agent: 'omp', model: resolved.model, thinking: resolved.thinking ?? null };
  }
  if (targetAgent === 'pi') {
    const pi = localModels.readAgentModelCatalog({ agent: 'pi' });
    const presets = [];
    for (const [provider, definition] of Object.entries(pi.models?.providers || {})) {
      for (const model of definition.models || []) {
        const id = `${provider}/${model.id}`;
        presets.push({
          agent: 'pi',
          model: id,
          thinking: pi.settings?.modelThinkingLevels?.[id] ?? pi.settings?.defaultThinkingLevel ?? null,
        });
      }
    }
    const latest = seatPolicy.filterLatestGenerationPresets(presets);
    if (!latest.length) throw new Error('未在 ~/.pi/agent/models.json 中找到可用的 Pi 模型');
    return { agent: 'pi', model: latest[0].model, thinking: latest[0].thinking ?? null };
  }
  throw new Error(`不支持的本地 harness：${targetAgent}`);
}

function isChoiceCompliant(roleName, choice, home, libs) {
  try {
    libs.modelSync.assertRoleCompliant({ name: roleName, ...choice }, { home });
    return true;
  } catch {
    return false;
  }
}

function findReusableLocalChoice(roleHistory, targetAgent, roleName, home, libs) {
  const candidates = [];
  if (roleHistory?.previous && (roleHistory.previous.location ?? 'local') === 'local' && roleHistory.previous.agent === targetAgent) {
    candidates.push(roleHistory.previous);
  }
  if (Array.isArray(roleHistory?.history)) {
    for (let i = roleHistory.history.length - 1; i >= 0; i--) {
      const item = roleHistory.history[i];
      if ((item?.location ?? 'local') === 'local' && item?.agent === targetAgent) candidates.push(item);
    }
  }
  for (const item of candidates) {
    if (!item.model) continue;
    const candidate = { agent: targetAgent, model: item.model, thinking: item.thinking ?? null };
    if (isChoiceCompliant(roleName, candidate, home, libs)) return candidate;
  }
  return null;
}

function buildCurrentState(ctx, libs) {
  const { role, home, project, saved, remoteEntry } = ctx;
  if (remoteEntry?.runtime) {
    return {
      location: 'remote',
      agent: remoteEntry.runtime,
      environment: remoteEntry.owner?.environment || null,
      terminal: remoteEntry.owner?.terminal || null,
      sessionId: remoteEntry.owner?.session || null,
      model: null,
      thinking: null,
    };
  }
  const catalog = libs.roleConfig.readRoleCatalog(home, project, { persist: false });
  const cfg = catalog.find(item => item.name === role);
  return {
    location: 'local',
    agent: saved?.agent || cfg?.agent || null,
    model: saved?.appliedModel?.model || saved?.model || cfg?.model || null,
    thinking: saved?.appliedModel?.thinking ?? saved?.thinking ?? cfg?.thinking ?? null,
    sessionId: saved?.session?.id ?? null,
    transcriptPath: saved?.session?.transcriptPath ?? null,
    environment: 'local',
  };
}

// 严格只在同一侧（本地↔本地 或 远端↔远端）查找上一次 harness
function resolveSameSidePrevious({ current, ctx, history }) {
  const { role, saved } = ctx;
  const roleHist = history.roles?.[role] || null;
  const checkEntry = entry => {
    if (!entry) return null;
    const loc = entry.location ?? 'local';
    if (loc !== current.location) return null;
    if (!entry.agent || entry.agent === current.agent) return null;
    if (current.location === 'remote' && entry.environment && current.environment && entry.environment !== current.environment) {
      return null;
    }
    return {
      location: loc,
      agent: entry.agent,
      environment: entry.environment ?? current.environment,
      model: entry.model ?? null,
      thinking: entry.thinking ?? null,
      source: 'swc-history',
    };
  };
  const direct = checkEntry(roleHist?.previous);
  if (direct) return direct;
  if (Array.isArray(roleHist?.history)) {
    for (let i = roleHist.history.length - 1; i >= 0; i--) {
      const hit = checkEntry(roleHist.history[i]);
      if (hit) return hit;
    }
  }
  if (current.location === 'local' && saved?.handoff?.from && saved.handoff.from !== current.agent && LOCAL_ALIASES.has(saved.handoff.from)) {
    return {
      location: 'local',
      agent: saved.handoff.from,
      environment: 'local',
      model: null,
      thinking: null,
      source: 'state-handoff',
    };
  }
  return null;
}

async function resolveEnvironmentName(envId, libs) {
  const listed = await libs.orcaMod.orca(['environment', 'list']);
  const match = (listed.environments || []).find(e => e.id === envId || e.name === envId);
  return match?.name || envId;
}

async function buildSwitchPlan({ ctx, opts, current, history, libs }) {
  const { role, home, project, saved, remoteEntry } = ctx;
  if (remoteEntry?.pending) {
    throw new Error(
      `席位 ${role} 存在未结算的远端交接（pending runtime=${remoteEntry.pending.runtime ?? 'off'}），请先执行 orca-sp remote-reconcile --role ${role} 结算后再切换。`
    );
  }
  if (current.location === 'local' && saved?.pending) {
    throw new Error(`席位 ${role} 存在未完成的启动挂起状态（pending），请先执行 start 对账后再切换。`);
  }

  let targetAgent = opts.target;
  let targetSource = 'explicit';
  if (!targetAgent) {
    const prev = resolveSameSidePrevious({ current, ctx, history });
    if (!prev) {
      const allowed = current.location === 'remote'
        ? libs.seatPolicy.allowedRemotesForRole(role).filter(a => a !== current.agent)
        : libs.seatPolicy.allowedAgentsForRole(role).filter(a => a !== current.agent);
      throw new Error(
        `席位 ${role} 没有可恢复的上一次${current.location === 'remote' ? '远端' : '本地'} harness 记录（当前：${current.agent}）。请显式指定目标，例如：/orca-swc ${allowed[0] || 'codex'}（允许：${allowed.join(', ') || '无'}）。`
      );
    }
    targetAgent = prev.agent;
    targetSource = prev.source;
  }

  if (targetAgent === current.agent) {
    throw new Error(`席位 ${role} 当前已运行在${current.location === 'remote' ? '远端 ' : '本地 '}${current.agent}，无需切换。`);
  }

  // 分支 A：远端 ↔ 远端（固定留在当前远端主机）
  if (current.location === 'remote') {
    if (!libs.seatPolicy.isAllowedRemote(role, targetAgent)) {
      const allowed = libs.seatPolicy.allowedRemotesForRole(role);
      throw new Error(
        `席位 ${role} 策略不允许切换至远端 ${targetAgent}（${allowed.length ? `仅允许：${allowed.join(', ')}` : '仅限本机'}）。`
      );
    }
    if (!current.environment || current.environment === 'local') {
      throw new Error(`席位 ${role} 缺少有效的远端主机环境标识，无法执行远端切换。`);
    }
    const envName = await resolveEnvironmentName(current.environment, libs);
    return {
      version: 1,
      route: 'remote',
      role,
      profile: ctx.profile,
      home,
      project,
      from: current,
      to: { location: 'remote', agent: targetAgent, environment: current.environment, environmentName: envName },
      remoteArg: `${targetAgent}:${role}`,
      environment: current.environment,
      environmentName: envName,
      targetSource,
      isSelf: ctx.isSelf,
      selfHandle: ctx.selfPresentation?.handle || null,
    };
  }

  // 分支 B：本地 ↔ 本地（原窗格切换）
  if (!LOCAL_ALIASES.has(targetAgent)) {
    throw new Error(`本地席位不支持 harness：${targetAgent}（支持：agy, codex, claude, omp, pi）`);
  }
  if (!libs.seatPolicy.isAllowedAgent(role, targetAgent)) {
    const allowed = libs.seatPolicy.allowedAgentsForRole(role);
    throw new Error(`席位 ${role} 策略不允许切换为本地 ${targetAgent}（仅允许：${allowed.join(', ')}）。`);
  }
  const listed = await libs.orcaMod.orca(['terminal', 'list', '--worktree', `path:${project}`]);
  const rows = (listed.terminals || []).filter(row => row.tabId === saved?.tabId && row.leafId === saved?.leafId);
  if (rows.length !== 1 || !rows[0].connected || rows[0].orphaned) {
    throw new Error(`席位 ${role} 原窗格当前不可用或已断开，请先恢复席位窗格再切换。`);
  }

  const roleHistory = history.roles?.[role] || null;
  const reusable = findReusableLocalChoice(roleHistory, targetAgent, role, home, libs);
  const baseChoice = reusable || resolveDefaultLocalChoice({ targetAgent, home, libs });
  const finalChoice = {
    location: 'local',
    agent: targetAgent,
    model: opts.model ?? baseChoice.model,
    thinking: opts.thinking !== null
      ? (opts.thinking === 'none' || opts.thinking === 'null' ? null : opts.thinking)
      : (opts.model ? null : (baseChoice.thinking ?? null)),
    environment: 'local',
  };
  if (finalChoice.agent === 'agy' && opts.thinking === null && /-(?:low|medium|high|xhigh|max)$/i.test(finalChoice.model || '')) {
    finalChoice.thinking = null;
  }
  libs.modelSync.assertRoleCompliant({ name: role, ...finalChoice }, { home });

  return {
    version: 1,
    route: 'local',
    role,
    profile: ctx.profile,
    home,
    project,
    handle: rows[0].handle,
    from: current,
    to: finalChoice,
    targetSource,
    isSelf: ctx.isSelf,
    selfHandle: rows[0].handle,
  };
}

function recordHistory(files, role, from, to, extra = {}) {
  const history = readSwcHistory(files);
  const prevEntry = {
    location: from.location,
    agent: from.agent,
    environment: from.environment ?? 'local',
    model: from.model ?? null,
    thinking: from.thinking ?? null,
    sessionId: from.sessionId ?? null,
    transcriptPath: from.transcriptPath ?? null,
    switchedAt: new Date().toISOString(),
  };
  const existing = history.roles[role] || { previous: null, history: [] };
  const list = Array.isArray(existing.history) ? existing.history.slice(-19) : [];
  list.push(prevEntry);
  history.roles[role] = {
    previous: prevEntry,
    current: {
      location: to.location,
      agent: to.agent,
      environment: to.environment ?? 'local',
      model: to.model ?? null,
      thinking: to.thinking ?? null,
      ...extra,
    },
    history: list,
    updatedAt: new Date().toISOString(),
  };
  writeSwcHistory(files, history);
  return historyFilePath(files);
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function executeLocalSwitch(plan, libs, log) {
  const { team, roleConfig } = libs;
  const files = team.projectFiles(plan.home, plan.project);
  const roleConfigFile = path.join(files.directory, 'role-config.json');
  const repairDir = path.join(files.directory, 'runtime-repairs');
  fs.mkdirSync(repairDir, { recursive: true });
  const ts = new Date().toISOString().replace(/[:.]/g, '-');
  const backupFile = path.join(repairDir, `orca-swc-${plan.role}-${ts}.role-config.bak.json`);
  const originalRoleConfig = fs.existsSync(roleConfigFile) ? fs.readFileSync(roleConfigFile, 'utf8') : null;
  if (originalRoleConfig !== null) fs.writeFileSync(backupFile, originalRoleConfig, 'utf8');

  log(`[orca-swc] route=local role=${plan.role} ${plan.from.agent} -> ${plan.to.agent} (model=${plan.to.model}, thinking=${plan.to.thinking ?? 'default'})`);
  log(`[orca-swc] role-config backup: ${backupFile}`);

  const catalog = roleConfig.readRoleCatalog(plan.home, plan.project);
  const updated = catalog.map(item =>
    item.name === plan.role
      ? { ...item, agent: plan.to.agent, model: plan.to.model, thinking: plan.to.thinking }
      : item
  );
  roleConfig.saveRoleCatalog(plan.home, plan.project, updated);

  const args = [
    BIN_SCRIPT,
    ...(plan.profile === 'sp' ? ['--profile', 'sp'] : []),
    'start',
    '--group', plan.role,
    '--no-pick',
    '--no-repair',
    '--project', plan.project,
  ];
  log(`[orca-swc] running: ${process.execPath} ${args.join(' ')}`);
  const res = spawnSync(process.execPath, args, { cwd: plan.project, encoding: 'utf8', windowsHide: true });
  if (res.stdout) log(res.stdout.trimEnd());
  if (res.stderr) log(res.stderr.trimEnd());

  if (res.status !== 0) {
    const latestState = fs.existsSync(files.state) ? team.readJson(files.state) : null;
    if (originalRoleConfig !== null && latestState?.agents?.[plan.role]?.agent === plan.from.agent) {
      fs.writeFileSync(roleConfigFile, originalRoleConfig, 'utf8');
      log(`[orca-swc] switch failed before provider change; rolled back role-config.json`);
    }
    throw new Error(`orca-team start 切换失败（exit=${res.status}），详见日志。`);
  }

  const newSaved = team.readJson(files.state).agents?.[plan.role];
  const historyFile = recordHistory(files, plan.role, plan.from, plan.to, {
    handoffPath: newSaved?.handoff?.path ?? null,
  });
  log(`[orca-swc] completed local switch: ${plan.role} is now local:${plan.to.agent}`);
  return {
    status: 'completed',
    route: 'local',
    role: plan.role,
    profile: plan.profile,
    from: plan.from,
    to: plan.to,
    handoffPath: newSaved?.handoff?.path ?? null,
    historyFile,
  };
}

function executeRemoteSwitch(plan, libs, log) {
  const { team, remoteSwitch } = libs;
  const files = team.projectFiles(plan.home, plan.project);
  const args = [
    BIN_SCRIPT,
    ...(plan.profile === 'sp' ? ['--profile', 'sp'] : []),
    'remote',
    '--remote', plan.remoteArg,
    '--environment', plan.environment,
    '--project', plan.project,
  ];
  log(`[orca-swc] route=remote role=${plan.role} ${plan.from.agent} -> ${plan.to.agent} (env=${plan.environmentName})`);
  log(`[orca-swc] running: ${process.execPath} ${args.join(' ')}`);
  const res = spawnSync(process.execPath, args, { cwd: plan.project, encoding: 'utf8', windowsHide: true });
  if (res.stdout) log(res.stdout.trimEnd());
  if (res.stderr) log(res.stderr.trimEnd());
  if (res.status !== 0) {
    throw new Error(`orca-team remote 切换失败（exit=${res.status}），详见日志。`);
  }

  const latest = remoteSwitch.readRemoteSwitches({ home: plan.home, project: plan.project });
  const entry = latest.roles?.[plan.role];
  const settled = !entry?.pending && entry?.runtime === plan.to.agent && entry?.owner?.environment === plan.environment;

  if (!settled) {
    log(`[orca-swc] remote switch initiated and awaiting handoff settlement (pending=${Boolean(entry?.pending)})`);
    return {
      status: 'pending_handoff',
      route: 'remote',
      role: plan.role,
      profile: plan.profile,
      from: plan.from,
      to: plan.to,
      message: '已启动远端交接协调流程，请待交接结算完成（remote-commit）后核对状态；结算前不改写 swc-history。',
    };
  }

  const historyFile = recordHistory(files, plan.role, plan.from, plan.to, {
    ledgerDirectory: entry?.ledgerDirectory ?? null,
  });
  log(`[orca-swc] completed remote switch: ${plan.role} is now remote:${plan.to.agent}`);
  return {
    status: 'completed',
    route: 'remote',
    role: plan.role,
    profile: plan.profile,
    from: plan.from,
    to: plan.to,
    historyFile,
  };
}

function executeSwitchPlan(plan, libs, log) {
  return plan.route === 'local'
    ? executeLocalSwitch(plan, libs, log)
    : executeRemoteSwitch(plan, libs, log);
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
    // Windows 下 AGY/Codex/Claude 的 run_command 会用带 KILL_ON_JOB_CLOSE 的 Job Object 回收子进程树；
    // 通过 WMI Win32_Process.Create 由系统服务创建隐藏进程，彻底脱离工具调用的 Job Object。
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
    log(`[orca-swc-worker] started pid=${process.pid}`);
    if (plan.selfHandle) {
      log(`[orca-swc-worker] waiting for source seat ${plan.role} (${plan.selfHandle}) to finish current turn...`);
      await sleep(2500);
      try {
        await libs.orcaMod.orca(['terminal', 'wait', '--terminal', plan.selfHandle, '--for', 'tui-idle', '--timeout-ms', '15000']);
        log(`[orca-swc-worker] source seat reached tui-idle`);
      } catch (waitErr) {
        log(`[orca-swc-worker] tui-idle wait note: ${waitErr.message}; proceeding with native switch`);
      }
    }
    executeSwitchPlan(plan, libs, log);
  } catch (error) {
    log(`[orca-swc-worker] ERROR: ${error.stack || error.message}`);
    process.exitCode = 1;
  } finally {
    try {
      fs.unlinkSync(planFile);
    } catch {
      // ignore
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
  const ctx = resolveSeatContext({
    project,
    requestedProfile: opts.profile,
    requestedRole: opts.role,
    libs,
  });
  const history = readSwcHistory(ctx.files);
  const current = buildCurrentState(ctx, libs);

  if (opts.status) {
    console.log(JSON.stringify({
      role: ctx.role,
      profile: ctx.profile,
      project,
      isSelf: ctx.isSelf,
      current,
      previous: resolveSameSidePrevious({ current, ctx, history }),
      allowedAgents: current.location === 'remote'
        ? libs.seatPolicy.allowedRemotesForRole(ctx.role)
        : libs.seatPolicy.allowedAgentsForRole(ctx.role),
      pendingRemote: Boolean(ctx.remoteEntry?.pending),
      historyFile: historyFilePath(ctx.files),
    }, null, 2));
    return;
  }

  const plan = await buildSwitchPlan({ ctx, opts, current, history, libs });

  if (opts.dryRun) {
    console.log(JSON.stringify({ status: 'dry-run', ...plan }, null, 2));
    return;
  }

  if (ctx.isSelf && !opts.foreground) {
    const repairDir = path.join(ctx.files.directory, 'runtime-repairs');
    fs.mkdirSync(repairDir, { recursive: true });
    const ts = new Date().toISOString().replace(/[:.]/g, '-');
    const planFile = path.join(repairDir, `orca-swc-plan-${ctx.role}-${ts}.json`);
    const logFile = path.join(repairDir, `orca-swc-${ctx.role}-${ts}.log`);
    const workerPlan = { ...plan, logFile, env: collectWorkerEnv() };
    fs.writeFileSync(planFile, JSON.stringify(workerPlan, null, 2) + '\n', 'utf8');
    const pid = spawnDetachedWorker({ scriptPath: process.argv[1], planFile, cwd: project });
    console.log(JSON.stringify({
      status: 'scheduled',
      mode: 'detached-self-switch',
      route: plan.route,
      pid,
      role: ctx.role,
      profile: ctx.profile,
      from: plan.from,
      to: plan.to,
      targetSource: plan.targetSource,
      logFile,
    }, null, 2));
    return;
  }

  const result = executeSwitchPlan(plan, libs, line => console.error(line));
  console.log(JSON.stringify(result, null, 2));
}

main().catch(error => {
  console.error(`orca-swc error: ${error.message}`);
  process.exitCode = 1;
});
