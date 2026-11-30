# Compliance Check

The end-of-life merge audit. Where the reviewer asks "is this code right?", compliance asks "is this PR *ready*, consistent, documented, following the house rules?" It runs once per PR, on request, and its status is the merge gate.

**Triggers:** `workflow_dispatch` only; the router dispatches it when someone comments `/mirrobot-check` on a PR.
**Executes from:** the default branch, always.
**Permissions:** `contents: read`, `pull-requests: write`, `statuses: write` (it owns the `compliance-check` status exclusively).

## What it checks

The agent audits the PR against the repository's **rule documents**. `.github/compliance.toml` lists them: each entry names a markdown file anywhere in the repository, an optional `apply_to` glob scope, and a group name. A document without a scope always applies; a document whose scope matches a changed file applies. The prose lives in the documents (`.github/compliance/*.md` here), not in the workflow. The stock documents cover:

- **Agent platform**: workflows and actions keep their scripts, steps, inputs and artifacts consistent.
- **Prompts and scripts**: every part, manifest, skill and script reference resolves, and the batteries stay truthful.
- **Documentation**: README and `docs/` reflect setup, secrets and behavior changes.
- **Repository practices** (always applies): PR coherence, no debug leftovers, docstrings/comments, dependency discipline, tests, existing conventions.

A deployed repo adds its own documents (e.g. "when `src/auth/**` changes, verify the auth docs and env-var table"). Authoring guide: [customization.md](../customization.md#the-compliance-rule-documents).

The rules are read from the default branch, never the PR. A PR that edits the config or a rule document is audited against the base version, and the rule change itself is reported as a finding: rules are maintainer-owned.

**One artifact.** The report is the only comment a run posts: it goes through `post-compliance.sh` (identity tag, signature and `compliance-check-id` appended), and the commit status goes through `set-status.sh` with the report URL as its target. The verifier selects the tagged report rather than the latest comment, so a stray remark can never become the audit of record.

## Status semantics

The GitHub statuses API has no "neutral" state, so the mapping is deliberate:

| Audit result | Status | Meaning |
|---|---|---|
| Blocking findings | `failure` | **BLOCKED**: no merge |
| Warnings only | `success` + warning description & report link | **WARNINGS**: mergeable; agents must *read the description* before merging on someone's behalf (description-aware merging) |
| Clean | `success` | **COMPLIANT** |

The pending marker is posted by the stub and the gate (never by this workflow; it owns the *final* state only).

## Stateful sessions

Compliance keeps one conversation per PR. Each run's family archive (`state-compliance-pr-<n>-<runid>-<attempt>.enc`) is both the operator record and the resume state: the next run downloads the newest unexpired archive, opens the workflow envelope with `SESSION_STATE_KEY`, imports the root session and its subagents into the fresh database, and continues the root with a delta. A missing, expired, corrupt or mismatched archive starts a fresh session, the stateless behavior, so resume can never fail a run; when an archive existed but could not be used, the run says so in its summary and annotations instead of failing silently.

The archive is kept 30 days, and a new upload deletes the superseded archives of the same thread (the newest one contains every earlier turn); set the `SESSION_STATE_KEEP_HISTORY` variable to `true` to keep them until expiry.

The delta is computed against a cursor carried in the previous archive: new, edited and deleted comments, review and inline-comment changes, review state changes, PR title/body/labels/state/base changes, new commits (or an explicit force-push notice when the history was rewritten), and whitelisted timeline events. Unchanged material stays in the session. The full stateless context is still written to `/tmp/mirrobot-context/turn.md`, so compaction cannot lose it.

Magic Context is automatic: list `@cortexkit/opencode-magic-context@<version>` in the opencode config plugin array and Bot Setup stages the config secret and the runner store path; remove the plugin to return to native. With it armed, the context store travels in the same sealed archive, a fresh store starts the first turn, and an unusable carried store strips the Magic Context marker rows and continues with native compaction. The store is never imported into the operator page; the family export remains the readable record.

The prompt is split. The **system channel** (security brief plus the rule parts, assembled with `--system`) becomes `/tmp/mirrobot/standing-orders.md`, added to opencode `instructions` before boot; it is rebuilt on every request, so the rules survive native compaction even when the conversation itself is summarized. The **user channel** (`--user`) carries this turn's data: the trigger message, thread context, PR body, changed files, labels and previous report. The same text is written to `/tmp/mirrobot-context/turn.md` as a context backup the agent reads only if it thinks it lost something. The thread facts (repo, PR, head, base, run type) stay in the system channel; the PR title and author ride the turn data.

## First vs follow-up

Like the reviewer, compliance detects its own previous report (a footer marker with the last-audited SHA). Follow-up audits are incremental: they re-verify every previously-raised warning against the new diff rather than re-auditing from scratch, and they keep a warning open until it's actually resolved rather than merely mentioned. On a resumed session the previous audit is already in the conversation; the stateless path (fresh session) elevates the latest report and adds up to three older reports, clipped, so findings and rulings stay consistent.

## Exceptions

An exception is a maintainer's decision, never the auditor's. The contributing session can attach an argument with the summon (`/tmp/post/run-compliance.sh start <pr> --request <file>`, multiline, up to 65535 bytes); a maintainer can waive explicitly in the thread. The auditor quotes the request or waiver, names the finding ids and rules. An accepted exception downgrades the finding to a warning; it never makes a blocked PR compliant. The verifier checks provenance after the report posts: a dispatched request must be quoted with `**Request:**` and ruled with `**Ruling:**`, an accepted waiver must name a trusted-roster member, and a report without the `### ⚖️ Exceptions` section fails the run.

## Knobs

`.github/compliance.toml` and its documents (the audit standard), `AGENT_MODELS_JSON["compliance-check"]`, the shared env-block knobs (identity, noise filters), and `SESSION_STATE_KEY` (the workflow envelope for resume; absent means every run starts fresh). The verdict icons (🔴→BLOCKED, 🟠→WARNINGS, else COMPLIANT) are prompt-level; see the `mission-compliance` parts.

## When it goes red

Real failures: the dispatch contract step (bogus PR number, fail-closed), the agent session, or the status/report POST after retries. A gray skip = paused. If the *status* never appears at all, that's the stub+gate's outage scenario, the gate goes red instead of letting the PR look mergeable.

## Testing it

Comment `/mirrobot-check` on a PR with an obvious inconsistency (say, a workflow edit with no README touch) and watch the WARNINGS path, then fix it and re-check for the incremental follow-up behavior. The run's step summary also carries the encrypted session blob (decrypt with `decrypt_share_link.py`).
