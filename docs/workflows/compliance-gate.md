# Compliance Gate

Pending-marker insurance. The smallest workflow in the platform, and the reason a GitHub API outage can never make a PR silently mergeable.

**Triggers:** `pull_request_target`, `opened`, `synchronize`, `ready_for_review`, `reopened`. Draft PRs are skipped (`github.event.pull_request.draft == false`), like the stub's pending post.
**Executes from:** the PR's base branch (GitHub rule for `pull_request_target`); same caveat as the stub: keep your integration branch merge-synced when this file changes.
**Permissions:** `statuses: write`. **Zero secrets, no checkout.**

## Why `pull_request_target`

Fork PRs park plain `pull_request` workflows behind maintainer approval ("action_required"). For as long as that approval sits unanswered, this second posting path does not exist exactly where independent verification matters most (untrusted contributors). Once an applicable Actions policy allows the event, `pull_request_target` runs immediately for fork and same-repo PRs alike, and the workflow file always comes from the base branch, so a PR cannot redefine the gate. The zero-secret contract (no secrets, no checkout, no event-content interpolation, statuses-only permission) is pinned by fixtures: a `pull_request_target` workflow must never gain any of those.

**Public-repo policy requirement.** Since 2026-12-02, GitHub blocks `pull_request_target` by default in public repositories unless an applicable Actions event policy explicitly allows it. Add a policy under Settings → Actions → Policies that allows `pull_request_target` for this workflow file and the PR Review Trigger stub, otherwise the gate never runs. Private and internal repositories are unaffected.

## Why it exists

The `compliance-check` pending status is what branch protection keys on. Normally the PR Review Trigger stub posts it, but on 2026-08-17 a real API outage swallowed that POST *silently* (the step was `continue-on-error` by design, so everything looked green while the required check simply didn't exist). A PR with no compliance-check context at all can merge. This workflow is the second, independent poster:

- Retries six times with growing backoff.
- If it still cannot post, it **goes red**: a red `Compliance Gate` check on the PR. A red gate is preferable to a silently missing required check: the required check stays "Expected" (merge blocked) either way, but now a human knows.

Fork PRs get the post too: `pull_request_target` mints the base-repo token even on fork events, and statuses attach to the PR head SHA.

## When it goes red

Almost always: the statuses API is refusing writes (outage); in which case the red is the feature. If it's red with no outage, read the failed `gh api` attempts in the run log; they carry the API's response.

## Testing it

The gate is a quiet insurance policy: open its run in the Actions tab and confirm the pending `compliance-check` status appears on the PR head commit.
