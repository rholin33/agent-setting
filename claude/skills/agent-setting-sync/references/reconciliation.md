# Reconciliation

## Proactive Reconciliation

Apply this to both configuration and Orca runtime repositories, and to managed
live-file conflicts. Local edits alone are not a reason to stop.

1. Inventory tracked, staged, untracked and unpublished changes; preserve their
   contents and the original index before mutations. Fetch upstream even when
   the working tree is dirty so freshness is known. Classify selected/common
   changes separately from credentials, runtime state and unrelated files.
2. Prepare a three-way merge from the common ancestor or verified sync baseline.
   Use an isolated task directory under the OS temporary directory when the
   original checkout is dirty; preserve untracked files and same-path additions.
   Do not reset, clean, overwrite, automatically commit, or rewrite local history
   to obtain a clean tree. A temporary copy or stash is preservation, not a
   completed merge or publication. Clean up disposable merge artifacts after use.
3. Proactively combine independent changes and review the result. Apply verified
   conflict-free live-file merges with backups when ordinary pull permits them.
   Preserve local-only checkout work; reconcile it back without changing the
   existing staged/unstaged selection. Do not publish or advance the runtime pin
   without authorization. If the installer requires a clean/published source,
   prepare the reviewed publication proposal rather than bypassing its guard.
4. For actual conflicts (including semantic conflicts, deletions or competing
   additions), show each path, local and upstream intent, a concrete proposed
   resolution and its effect. Offer 2-3 options when useful, with a recommendation.
   Prepare a reviewable diff in isolation before asking. Ask once for confirmation
   of the stated resolutions; explicitly include repositories and push scope if
   publication is needed. Keep unrelated work moving while awaiting the answer.
5. After confirmation, apply the agreed merge, run relevant checks, then commit
   and push only when the existing request or that confirmation authorizes it.
   Follow the complete runtime/configuration export and verification workflows;
   publish runtime first and configuration second. New conflicts or scope changes
   require a new proposal. Without push authorization, retain reviewed local
   changes, report what remains, and do not commit or push. After publication,
   verify remote SHAs, reconcile live files and refresh only the published baseline.

Source code development should happen in the source checkout. Dirty checkout or
unpublished commits trigger Proactive Reconciliation; inspect and attempt a
three-way merge before asking the user to intervene. The installer clean-checkout
guard remains in force: if reviewed local runtime changes require publication
before installation, prepare a concrete merge-and-push proposal and obtain
authorization instead of bypassing the guard or silently dropping local changes.
Legacy live patches can use the full runtime export workflow above once
publication is authorized.
After successful two-repository sync, report both SHAs and refresh the baseline
only from verified published configuration. Existing active sessions stay intact.
