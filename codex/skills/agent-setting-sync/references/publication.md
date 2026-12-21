# Publication

For local or upstream conflicts, follow [reconciliation](reconciliation.md).

## Complete Push Policy

An authorized publication publishes every valid, reviewed local change in the selected target and common scope. Do not silently narrow it to the most recent feature or a convenient subset. Exclusions for credentials, runtime state, unselected targets and repository-owned bootstrap files still apply.

Before publishing, inventory the entire export and classify every difference. Merge overlapping upstream changes instead of replacing newer remote code with older local copies. Preserve current local model choices unless the user requests otherwise. If a decision prevents publishing the full allowed scope, explain the exact unresolved items and resolve them with the user before pushing; a partial push requires explicit user approval. A stash or backup preserves data but does not count as publishing it.

After a successful push, verify the remote SHA, reconcile any reviewed merge-only changes back into the corresponding live managed files with backups, and verify live configuration against the published result. Update the synchronization baseline only to the verified remote snapshot, never to local unpublished content. Do not leave a successful partial or full publication described as complete while live files and the baseline are unintentionally divergent. Report any deliberate local-only differences and preserved checkout edits separately. Never restart agents merely to align configuration.

## Orca Runtime Publication

Every authorized Orca publication checks both repositories before config export:

1. Run `python scripts/sync-orca-runtime.py --check`. If live code differs or
   source main is newer, inspect the source checkout and retain backups.
2. With a clean source main checkout, run
   `python scripts/sync-orca-runtime.py --push`. This exports the entire runtime
   and merges nonoverlapping upstream/local file changes. Overlapping edits or
   deletions require explicit resolution; never ignore a file to pass.
3. Review every source diff and untracked path, run `node --test tests/*.test.mjs`
   in the source checkout, stage exact reviewed paths there. Run configuration
   checkout `python scripts/sync-orca-runtime.py --verify-index` before committing
   source, then `--verify-head` before its ordinary `git push origin main`.
   These checks use the full runtime export manifest. No changes needs no commit.
4. Verify source remote SHA, then run `python scripts/sync-orca-runtime.py
   --pin-published` (one command). It reconciles reviewed upstream-only changes
   with backups, checks complete live content and updates the configuration pin.
5. Continue the full configuration push below, including the changed runtime pin.
   Its index/HEAD checks also verify the runtime repository. Publish runtime first,
   configuration second. If the second push fails, report runtime published but
   configuration pending; retain the pin and retry without claiming completion.

## Authorized Publication

Use this workflow after an explicit target push request or confirmation of a
concrete merge-and-push proposal.

1. Verify target, origin/main and original project root. Reconcile existing
   checkout edits first; preserve unrelated files and staged state.
2. Fetch and merge upstream changes using Proactive Reconciliation. Do NOT apply
   remote files to the live home first: CCB's authoritative pull could erase the
   user's intended upload.
3. Export only the selected/common scope:

   python scripts/sync-local-config.py --target orca --push

   Replace orca with ccb when selected. Pass AGENT_SETTING_PROJECT_ROOT explicitly.
   Export never commits or pushes itself; it must not mutate source config. The
   exporter writes the global Codex `AGENTS.md` to `codex/AGENTS.<target>.md` for
   the selected target and skips it when the global file matches the other
   target's variant.
4. Review git status --short, git diff --check and the full changed-file list.
   Inspect the actual diff before staging. Reject secrets, runtime state,
   unselected-target changes, unexplained deletions or unrelated paths.
   Retain conflicting data/backups; propose resolutions and obtain confirmation
   before applying conflicting changes.
5. Stage every exact reviewed changed path, never git add -A or a blanket
   root directory. Review git diff --cached and --cached --check. Require:

   python scripts/sync-local-config.py --target orca --verify-index

   Use the same target, project and home overrides as the export. The export
   manifest lives in the Git directory and survives stash. The check compares
   all exported files (including new skills/references) with the index, and
   rejects live source changes since export. Fix every reported omission before
   continuing. If no changes, report no commit; do not create an empty commit.
   A reviewed upstream merge must be backed up and reconciled into the relevant
   live files, then fully re-exported/reviewed. Do not edit the manifest or bypass
   the check to publish a subset. Review extra staged paths separately.
6. Commit with a concise configuration-change message. Before pushing, require:

   python scripts/sync-local-config.py --target orca --verify-head

   Then git push origin main. Existing publication authorization needs no second
   routine approval. If a concurrent update rejects the push, fetch and prepare
   a new merge; obtain confirmation for any new conflicts, rerun verification
   and retry once. Stop and report if rejected again. Never force-push or rewrite
   existing history. The checker never stages, commits or pushes.
7. Verify local commit SHA and git ls-remote origin refs/heads/main. Report the
   manifest file count, verification results, commit, push result and remaining
   local changes. Exported/stashed files are not published files. Reconcile live
   files and the verified remote baseline as required by Complete Push Policy.

The pre-commit hook validates staged whitespace only. It must never export or
stage local settings automatically, even during an unrelated development commit.
