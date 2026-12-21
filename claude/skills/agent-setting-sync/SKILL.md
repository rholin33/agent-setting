---
name: agent-setting-sync
description: Use when the user invokes agent-setting-sync, asks to synchronize the agent-setting repository, or uses the legacy codex-sync alias. Requires an explicit ccb or orca target; proactively merge changes and require push authorization before publishing.
---

# Agent Settings Sync

Repository: https://github.com/rholin33/agent-setting.git, branch main.
Preserve unrelated files. Never force-push, copy credentials, or synchronize
runtime state. Provider CLIs, model services and login are already configured.

## Required Invocation

| Request | Behavior |
| --- | --- |
| agent-setting-sync ccb | Pull and merge common Codex/Pi plus CCB into this machine |
| agent-setting-sync orca | Pull and merge common Codex/Pi plus Orca into this machine |
| agent-setting-sync ccb force | Back up and apply remote CCB/common files |
| agent-setting-sync orca force | Back up and apply remote Orca/common files |
| agent-setting-sync ccb push | Export, review, commit and push CCB/common files |
| agent-setting-sync orca push | Export, review, commit and push Orca/common files |

Require exactly one target. Missing target: ask "Sync ccb or orca?" before any
mutation. Both targets, unknown modes, or force plus push: reject the request.
Do not infer target from the current application, existing folders or past runs.
An explicit target push request authorizes the publication workflow. A later
confirmation of a concrete merge-and-push proposal also authorizes that workflow
for the stated target, repositories and reviewed changes. Confirmation to merge
alone does not authorize pushing. "Sync", "update", and force alone never
authorize export/staging/commit/push. A default invocation ends after applying
and verifying local configuration unless the user confirms publication.

## Paths And Scope

Model catalogs and saved model presets are local-only: never pull, force-apply,
export or synchronize `omp-models.json`, `pi-models.json`, `models.json`,
`models.yml`, `models.yaml` or `models-store.json`. Do not merge Pi and OMP
provider catalogs during startup or synchronization. Preserve existing local files.

Capture the user's original project directory before changing directories.
Pass it through AGENT_SETTING_PROJECT_ROOT. Resolve CODEX_HOME (default ~/.codex),
PI_CODING_AGENT_DIR (default ~/.pi/agent), CCB_HOME (default ~/.ccb), and
ORCA_TEAM_HOME (default ~/.orca/roles/ccb-team), CLAUDE_CONFIG_DIR (default ~/.claude). Python 3 runs the shared sync
implementation on Windows, macOS and Linux; use python on Windows or python3
where available. No Bash or PowerShell dependency is required for the sync core.

The managed checkout is $CODEX_HOME/.sync/codex-setting/remote. Verify its origin
and main branch; clone the canonical remote there if absent. A dirty checkout,
staged changes or unpublished commits trigger [reconciliation](references/reconciliation.md),
not an immediate refusal. Stop for an origin mismatch or detached/non-main branch.
Preserve existing merge state and inspect it before attempting another merge.
Do not discard changes to make synchronization proceed.

Common scope: target-selected Codex AGENTS.md variants codex/AGENTS.ccb.md and
codex/AGENTS.orca.md (each run syncs only its own variant to the global
~/.codex/AGENTS.md), codex/hooks/, codex/rules/, codex/skills/ excluding .system
and caches; pi/AGENTS.md, pi/settings.json, pi/skills/, pi/bin/; claude/CLAUDE.md and
claude/skills/ excluding skills/synced (claude.ai-managed). Claude settings.json
is local-only (machine hooks) and is never exported.

For Orca task wording, keep the `Orca 任务派发约束` section in both
`codex/AGENTS.orca.md` and `pi/AGENTS.md`; never write it to the CCB variant.
These are source files, not generated home-file edits. Install checkout edits
with `python scripts/install-config.py --target orca --rules-only`, not the pull
hook (which fetches before applying). This scoped entry backs up and installs
the rule section into native Codex, Pi and OMP AGENTS.md, plus this sync skill,
without installing runtime code or unrelated configuration. Verify all three.
Keep the section category-only: no individual prohibited terms or examples.
Do not export unrelated local settings or change the runtime pin for a scoped
rule-source edit. Publish only the explicitly authorized reviewed paths.

CCB scope: ccb/ccb.config and the current project's ccb/projects configuration
and pi/projects settings. CCB role bootstrap in roles/ and ccb/roles.json belongs
only to CCB. Orca mode must not apply CCB config, install CCB roles, or touch
.ccb provider-state settings. CCB mode must not apply or export orca/.

Orca scope: team/layout/model/context configuration, role prompts, portable
project layouts, and a repository-owned runtime version pin.
Recreate shell launchers and Orca shortcuts for the destination machine.
Never export generated launchers with absolute local paths, Orca profile data,
quick-command backups, project state.json, locks, pane IDs, transcript bindings,
transcripts, logs, auth files or accounts. Existing local historical files remain
local; no broad directory copy or destructive mirror.

Bootstrap files (hooks.json, scripts/, install entry points and repository docs)
are repository-owned: do not overwrite them by exporting arbitrary home files.
Model names and thinking levels in team.json are portable; service endpoints and
credentials are not part of the Orca package.

## Pull Or Force

Do not run `codex/hooks/sync-codex-setting.py` directly. On this machine the
checkout path is a symlink and the hook skips symlinked parents, so it exits 0
with `changed files: 0` and applies nothing. Use the checkout entry point, which
resolves the real path.

1. Verify checkout/origin/branch, preserve the original project root and
   reconcile local changes using [reconciliation](references/reconciliation.md).
2. Fast-forward the checkout (the entry point does not fetch):

   git -C "$CODEX_HOME/.sync/codex-setting/remote" pull --ff-only origin main

   If fast-forward is unavailable, use [reconciliation](references/reconciliation.md).
3. Apply the selected target from the user's original project directory:

   AGENT_SETTING_PROJECT_ROOT=<original project root> \
     python3 "$CODEX_HOME/.sync/codex-setting/remote/scripts/install-config.py" --target orca

   Replace orca with ccb only when selected; add --force only for explicit force.
   `ccb` is remote-authoritative for `~/.ccb/ccb.config` and overwrites local
   model/role changes there, so never run it as an idempotency check.
4. Require exit success and review the command output. Conflicts or incomplete
   configuration enter [reconciliation](references/reconciliation.md). Export/staging/commit/
   push still require publication authorization. For Orca, the entry point
   reinstalls the team package; it does not start agents. Register quick commands or shell entries only when asked
   (`--quick-commands`, `--shell-profile PATH`).
5. Report target, applied files, backups and limitations. Report "no commit or
   push" when publication was not authorized; otherwise report the verified
   publication result.

## Separate Orca Runtime Repository

Orca uses two repositories: configuration in rholin33/agent-setting and private
runtime source in https://github.com/rholin33/orca-team.git. `orca/runtime.json`
pins a reviewed full commit. Source checkout: `$CODEX_HOME/.sync/orca-team/source`
(or `ORCA_SOURCE_REPO`). Runtime bin/lib/source/tests/docs/remote-master belong
only to the source repository. Configuration retains team/layout/models/context,
role prompts and project layouts. Complete skills still include their helpers.

Every Orca pull fetches source main, validates the pin and checks local runtime
edits before installing the pinned code. Report pinned SHA, source main SHA,
update_available and upstream_checked. A newer source main is reported for review;
never silently advance the pin or claim both repositories are current. Network
failure stops normal sync. Explicit offline installation may use the cached pin
but must report upstream freshness unverified. Runtime updates preserve config,
back up code and never restart agents. New source files and local edits cannot be
silently overwritten, even with force. CCB does not fetch/install Orca.

## Orca Context Configuration

Orca sync also manages `orca/omp-context.json` and `cortexkit/magic-context.jsonc` → `${XDG_CONFIG_HOME:-~/.config}/cortexkit/magic-context.jsonc`. The repository's current policy is native Pi/OMP compaction: Pi `compaction.enabled` is true without the Magic Context package in `packages`; OMP native compaction is enabled and shared Magic Context `enabled` is false. Enabling native compaction alone does not disable a loaded extension. Verify these settings together, including existing Orca SP profile overlays. If Magic Context is installed in OMP, disable it with `omp plugin disable @cortexkit/pi-magic-context`; preserve the installed files and history, and never export the plugin lockfile. Do not re-enable Magic Context unless the user changes this policy. Credentials, service URLs, absolute paths and runtime databases remain excluded. CCB sync excludes the Orca and CortexKit files. Existing sessions may retain loaded extensions until reloaded or resumed; sync does not restart agents.

## Read Only When Needed

- Read [reconciliation](references/reconciliation.md) when either checkout is dirty or a managed file conflicts.
- Read [publication](references/publication.md) only after explicit push authorization.
- Read [AGY account sync](references/agy-account-sync.md) for Antigravity account switching on macOS.

Orca team startup and restart use the installed orca-team or orca-sp command.
Configuration sync is a separate operation. For startup failures, use the
orca-team-repair skill and verify the original pane and provider conversation.
