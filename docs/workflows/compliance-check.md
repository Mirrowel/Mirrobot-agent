# Compliance Check

The end-of-life merge audit. Where the reviewer asks "is this code right?", compliance asks "is this PR *ready*, consistent, documented, following the house rules?" It runs on request at merge time, re-runs as an incremental follow-up, and its status is the merge gate.

**Triggers:** `workflow_dispatch` only; the router dispatches it for the stock `/mirrobot-check` or `/mirrobot_check` comment on a PR, and a thread session can start it with `post/run-compliance.sh`. From a session, `status <pr>` prints the current `compliance-check` state, description and report link; `wait <pr> [--max-seconds N]` blocks until it leaves `pending` (default 100 seconds, cap 110, one tool call); `start <pr> --request <file>` dispatches with an exception argument of up to 65535 bytes, and `--dry-run` prints the command. All verbs accept `--repo OWNER/REPO`. Every dispatch pins the default branch, never a branch copy of the workflow; a dispatch needs Actions write, and a failure says whether the token, branch or request input is at fault.
A manual dispatch from the Actions tab requires `pr_number`; `commentId` is optional (the router sets it for a routed comment, which drives the reaction lifecycle) and `request` carries the same exception argument as `start`.
**Executes from:** the default branch, always.
**Permissions:** the agent job uses `contents: read`, `pull-requests: write`, `issues: write`, `statuses: write`, `actions: write` (cache reservation); the separate verify job uses `contents: read`, `issues: write`, `statuses: write`, `pull-requests: read`. The agent owns the final `compliance-check` status; the stub and gate post the pending marker.

## What it checks

The agent audits the PR against the repository's **rule documents**. `.github/compliance.toml` lists them: each entry names a markdown file anywhere in the repository (or carries a short inline `instructions` block), an optional `apply_to` glob list, and a group name. A document without a scope always applies; a document whose scope matches a changed file applies. The prose lives in the documents (`.github/compliance/*.md` here), not in the workflow. The runner validates the config and renders those documents with `.github/scripts/compliance-rules.py`; a missing, out-of-repository or oversized document fails the run. The stock documents cover:

- **Agent platform** (`.github/compliance/agent-platform.md`, when `.github/workflows/*.yml` or `.github/actions/**/*.yml` changes): workflows and actions keep their scripts, steps, inputs and artifacts consistent.
- **Prompts and scripts** (`.github/compliance/prompts-and-scripts.md`, when `.github/prompts/**` or `.github/scripts/**` changes): every part, manifest, skill and script reference resolves, and the batteries stay truthful.
- **Documentation** (`.github/compliance/documentation.md`, when `README.md` or `docs/**/*.md` changes): README and `docs/` reflect setup, secrets and behavior changes.
- **Repository practices** (`.github/compliance/repository-practices.md`, always applies): PR coherence, no debug leftovers, docstrings/comments, dependency discipline, tests, existing conventions.

A deployed repo adds its own documents (e.g. "when `src/auth/**` changes, verify the auth docs and env-var table"). Authoring guide: [customization.md](../customization.md#the-compliance-rule-documents).

The rules are read from the default branch, never the PR. A PR that edits the config or a rule document is audited against the base version, and the rule change itself is reported as a finding: rules are maintainer-owned.

**One artifact.** The report is the only comment a run posts: it goes through `post-compliance.sh` (identity tag, signature and `compliance-check-id` appended), and the commit status goes through `set-status.sh` with the report URL as its target. The verify job selects the newest bot comment from this run that carries the tag, marker, or signature, so a stray remark without them cannot become the audit of record.

## Status semantics

The GitHub statuses API has no "neutral" state, so the mapping is deliberate:

| Audit result | Status | Meaning |
|---|---|---|
| Blocking findings | `failure` | **BLOCKED**: no merge |
| Warnings only | `success` + warning description & report link | **WARNINGS**: mergeable; agents must *read the description* before merging on someone's behalf (description-aware merging) |
| Clean | `success` | **COMPLIANT** |

The pending marker is posted by the stub and the gate (never by this workflow; it owns the *final* state only).

## Stateful sessions

Compliance keeps one conversation per PR. Each run's family archive (`state-compliance-pr-<n>-<runid>-<attempt>.enc`) is both the operator record and the resume state: the next run tries the newest unexpired archives (up to three), opens the first usable workflow envelope with `SESSION_STATE_KEY`, imports the root session and its subagents into the fresh database, and continues the root, with a delta when the archive carried a change cursor. A missing, expired, corrupt or mismatched archive starts a fresh session, the stateless behavior, so resume can never fail a run; when an archive existed but could not be used, the run says so in its summary and annotations instead of failing silently.

The archive is kept 30 days. After a successful upload of an archive that continues the previous session, the superseded archives of the same thread are deleted (that newest one contains every earlier turn); set the `SESSION_STATE_KEEP_HISTORY` variable to `true` to keep them until expiry. A run that started fresh or failed to upload deletes nothing.

The delta comes from the same engine as the thread lane (`thread_context.py --lane compliance`), computed against a cursor carried in the previous archive: new, edited and deleted comments, review and inline-comment changes (resolved and outdated threads hidden), review state changes, PR title/body/labels/state/base/milestone/merge-state changes, Projects v2 membership, new commits (or an explicit force-push notice when the history was rewritten), and whitelisted timeline events. Every collection is read from its newest page (the last 100 reviews, never the first). The agent's own compliance report and the trigger comment are left out of the delta: the previous report is already elevated in the prompt. Unchanged material stays in the session. The full stateless context is still written to `/tmp/mirrobot-context/turn.md`, so compaction cannot lose it. A failed turn archives no cursor, so its window replays.

Magic Context is automatic: list `@cortexkit/opencode-magic-context@<version>` in the opencode config plugin array and Bot Setup stages the config secret and the runner store path; remove the plugin to return to native. With it armed, the context store travels in the same sealed archive, a fresh store starts the first turn, and an unusable carried store strips the Magic Context marker rows and continues with native compaction. The store is never imported into the operator page; the family export remains the readable record.

The prompt is split. The **system channel** (security brief plus the rule parts, assembled with `--system`) is written to `/tmp/mirrobot/standing-orders.md`; Bot Setup points opencode `instructions` at that path, and the lane fills the file after setup and before the run. opencode reads it on every request, so the rules survive native compaction even when the conversation itself is summarized. The **user channel** (`--user`) carries this turn's data: the trigger message, thread context, labels and previous report, plus the PR body and changed files when they are part of the turn (the delta prompt omits unchanged ones and points at the backup). The full stateless turn text is written to `/tmp/mirrobot-context/turn.md` as a context backup the agent reads only if it thinks it lost something. The discussion blocks are split into per-variable files by `context-env-split.sh`, so the large context never enters the job environment or a later step's log. The thread facts (repo, PR, head, base, run type) stay in the system channel; the PR title and author ride the turn data.

## First vs follow-up

Like the reviewer, compliance detects its own previous report (a footer marker with the last-audited SHA). Follow-up audits are incremental: they re-verify every previously-raised finding against the new diff rather than re-auditing from scratch, and a finding stays in the report until it is fixed, never disappearing just because a previous report mentioned it. The latest report is always elevated as the re-verification input; a non-delta render also includes up to three older reports, clipped, so findings and rulings stay consistent. A resumed delta turn already carries the audit in the conversation.

## Exceptions

An exception is a maintainer's decision, never the auditor's. The contributing session can attach an argument with the summon (`/tmp/post/run-compliance.sh start <pr> --request <file>`, multiline, up to 65535 bytes), but an argument is not authority: it is accepted only when a roster member's own comment on this PR asks for it. The auditor cites that comment as `**Waiver:** @login <comment-url> "<exact quote>" (C-1)` and rules with `**Ruling:** **Accepted** - C-1, reason` or `**Ruling:** **Denied** - C-1, reason`; findings are numbered `C-1`, `C-2`, ... in report order. The maintainer's comment must actually contain each finding id it waives, and every accepted finding id must be covered by a verified waiver. One waiver line may cover several findings. An accepted exception downgrades the finding to a warning; it never makes a blocked PR compliant. Verification runs in a **separate job on a fresh runner from the default branch**, after the agent's job, so a tampered `/tmp/post`, `$GITHUB_ENV` or agent token cannot verify its own report. The verifier (`post/verify-exceptions.sh`) checks, against the API: exactly one Exceptions heading, H3 or deeper, with no second Exceptions heading in any form (setext and HTML headings count), and each Accepted finding backed by a waiver comment on this PR in this repository that exists, was written by that exact roster login, is not the agent, names the finding id, and contains the quoted text; each comment is cited once. A strong or line-leading acceptance claim outside a Ruling line, a ruling that is neither Accepted nor Denied, an unfilled template, an extra Exceptions heading anywhere, fenced content in the section, or a dispatched request not quoted with `**Request:**` fails the run. A verification failure demotes the `compliance-check` status to failure and fails the verify job, because the required status, not the job conclusion, gates the merge.

## Knobs

`.github/compliance.toml` and its documents (the audit standard), `AGENT_MODELS_JSON["compliance-check"]`, the shared env-block knobs (identity, noise filters), and `SESSION_STATE_KEY` (the workflow envelope for resume; absent means every run starts fresh). The workflow's own `env:` block also carries `ENABLE_REVIEWER_MENTIONS` (default `'false'`): when `'true'`, a run prepends `@` mentions of the PR's currently requested reviewers (minus the author) to the tagged report after posting it. The edit changes no verdict and no status. The status labels and the severity-to-verdict mapping (any critical finding → BLOCKED, any major → WARNINGS, otherwise COMPLIANT) are prompt-level; see the `mission-compliance` parts.

## When it goes red

Real failures: malformed kill-switch JSON, the runtime `pr_number` check (empty input), rule rendering, the PR metadata read (a bad PR number), the agent session (including a failed report or status post), or the verify job. A gray skip = paused. If the *status* never appears at all, that's the stub+gate's outage scenario, the gate goes red instead of letting the PR look mergeable.

## Testing it

Comment `/mirrobot-check` on a PR with an obvious non-blocking inconsistency (say, a new workflow variable with no `docs/configuration.md` entry) and watch the WARNINGS status and description, then fix it and re-check for the incremental follow-up behavior. The run's step summary carries the canonical digest (thread, trigger, tokens, live state, archive) with the encrypted meta collapsed; the decryptor's run browser opens the live share directly from the run's annotation.
