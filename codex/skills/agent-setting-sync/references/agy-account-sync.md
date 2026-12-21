# AGY Account Sync Helper (macOS)

Inspect the installed helper's `--help` before using this guide. The current
helper uses subcommands. If the local helper exposes `--install`, `--status`
and `--dry-run`, follow that version's flag-based help.

`$CODEX_HOME/skills/agent-setting-sync/scripts/agy_account_sync.py` switches the
Antigravity account without letting a running `agy` write the old refresh token back
to the keychain: it stops every local `agy` first, asks Cockpit to switch over its
local WebSocket (`request.switch_account`, credentials only), then resumes each
session in its original conversation and verifies it. Helper modules live beside it
(`agy_switch_core.py`, `agy_state.py`, `agy_procs.py`, `cockpit_ws.py`, `agy_switch_bar.swift`). It is
synced with the Codex skill (common scope); the Claude, Pi and OMP copies of this
skill use that path.

- Install per machine only when the user asks:
  `/usr/bin/python3 "$CODEX_HOME/skills/agent-setting-sync/scripts/agy_account_sync.py" install`.
  It writes `com.agent-setting.agy-account-sync` (runs `tick` on changes to
  `~/.cockpit_tools/current_account.json` and every 5 minutes) and
  `com.agent-setting.agy-switch-bar` (menu bar icon compiled to
  `~/Applications/AgySwitchBar.app`), replaces legacy `com.gs.agy-account-sync`, and
  removes the old helper's leftover files. `uninstall` removes both agents and the app.
- The menu bar lists Cockpit accounts; choosing one runs `switch ACCOUNT_ID`: stop
  every session at once with SIGTERM (a turn in progress is interrupted; the
  conversation is kept; user decision 2026-11-28), switch, resume, verify. The icon
  shows progress right after the confirm click. A switch made directly in Cockpit is
  handled by `tick`: it stops only the sessions still on the old account at once,
  has Cockpit rewrite the keychain if it was overwritten, and resumes them.
- Before any keychain rewrite it also quits the Antigravity desktop app and ends
  orphaned `sidecar_sdk` helpers (parent PID 1): both share the keychain item and
  write their own token back on exit. Cockpit restarts the desktop app on every UI
  switch when `antigravity_launch_on_switch` is on; the helper does not reopen it.
- Orca seats are identified from their `orca-team.mjs launch --role` parent and
  resumed in parallel in their original panes by sending the same
  `orca-team.mjs launch --home H --project P --role SEAT --resume` that orca-team
  uses, only when the pane shows a shell prompt; the tab is renamed back to the seat
  name because agy sets no title. A retry falls back to
  `orca-sp|orca-team --group SEAT --no-pick --no-repair` (no `start`, so no CLI update
  check), which takes the project lock and can take about 100 s.
  A seat counts as restored only when `status` shows `conversation bound`, a new
  process holds the recorded conversation ID, and its log shows the target account.
  Terminal.app tabs are reopened with their conversation; other hosts (for
  example Orca worktree workers) are also ended, and their resume command is logged
  and notified so they can be continued by hand.
- State stays local in `~/.local/share/agy-account-sync/`; never export it.
  `run.json` exists only while a switch is unfinished and is deleted once every
  session is verified; unfinished records stay until `resume` succeeds (also retried
  by `tick`) or the user runs `abandon`. `status.json` is overwritten in place;
  `sync.log` rotates at 512 KB into a single `sync.log.1`. The generated plists
  contain absolute paths and are never synchronized.
- Sync and install never stop or restart agents. Use `status`, `drill SEAT`
  (stop and resume one seat without switching) or `drill SEAT --stop-only` followed
  by `tick` to verify recovery; non-macOS hosts exit with code 2.
