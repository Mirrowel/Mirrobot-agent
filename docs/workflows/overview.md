# Workflows

One page per workflow. Each page covers: what triggers it, where it executes from, what it can do, every knob it reads, what its failures mean, and how to test it.

| Workflow | One-liner | Page |
|---|---|---|
| Agent Router | The single comment entrypoint, parses, dispatches exactly one target per match | [agent-router.md](agent-router.md) |
| PR Review Trigger | Zero-secret stub: decides review-wanted, posts the pending marker, dispatches | [pr-review-trigger.md → merged into pr-review.md](pr-review.md) |
| Inline Review Comment Router | Zero-secret signal: dispatches Bot Reply for an @mention in an inline review comment | [bot-reply.md](bot-reply.md) |
| Inline Review Comment Bridge | `workflow_run` completion: finishes the dispatch for fork PRs (read-only tokens) | [bot-reply.md](bot-reply.md) |
| PR Review | The reviewer agent, FIRST/FOLLOW-UP protocols, severity, verdicts | [pr-review.md](pr-review.md) |
| Compliance Check | The end-of-life merge audit (`/mirrobot-check`) | [compliance-check.md](compliance-check.md) |
| Compliance Gate | Redundant pending-marker poster, insurance against silent API outages | [compliance-gate.md](compliance-gate.md) |
| Issue Analysis | Issue triage on open (duplicates, root cause, labels) | [issue-comment.md](issue-comment.md) |
| Bot Reply on Mention | The general agent at HOME, conversations, investigations, contributions | [bot-reply.md](bot-reply.md) |
| Bot Reply (Guest) | The guest lane: agent sessions in FOREIGN repos (cross-repo mentions, foreign reviews/discussions) | [bot-reply-guest.md](bot-reply-guest.md) |
| Mention Poller | Cross-repo ears: the account's notifications → guest sessions | [mention-poller.md](mention-poller.md) |
| Agent Bootstrap | One-dispatch setup: seeds every variable, prints the secrets checklist | [agent-bootstrap.md](agent-bootstrap.md) |
| Excerpts Refresh | Weekly rebuild of the landing page's auto-card pool | [excerpts-refresh.md](excerpts-refresh.md) |
| Scrub Fixture Suite | The batteries, CI enforcement of every contract in these docs | [scrub-fixtures.md](scrub-fixtures.md) |

## The shared lifecycle

**Base-branch sync doctrine** (for the stub and the gate above; the review-comment pair is in the table too): platform changes land on main; the integration branch ("dev" here, whatever yours is named) needs no per-batch sync; when it *should* be current (a stub or the gate changed), sync with `git merge main` into it, never copy-commits. Note the review-comment signal's file comes from the PR's **merge commit**, not from its base or from main: the merge commit is "base at the time the PR was last updated + the PR head", so any PR opened or pushed after the signal landed already carries it. A PR whose merge commit predates the signal gets no review-comment runs until something pushes to its branch (one push refreshes the merge ref). That only produces the *workflow file*; the work itself (Bot Reply, PR Review, Compliance) always runs from main and checks out the PR head at the recorded SHA. Full story: [design.md](../design.md#the-update-doctrine).

Several mechanics repeat across the agent workflows; documented once here, referenced everywhere:

- **Bot setup** (composite action `.github/actions/bot-setup/`) resolves the identity (account PAT or App token), configures git, writes the OpenCode config, applies per-agent model overrides, registers credential-leaf masks, installs the content packs, starts the opencode installer and the upstream skill fetch in the background, waits for the installer and restores opencode's plugin SDK from the runner cache (kept for both directories opencode installs it into, so a warm run skips the 20 to 70 second first-boot install), then starts the pack extensions and ends with a boot report: plugin errors and the names of the discovered skills. The heavy steps run one after another on purpose: on the runner's two cores a background job started while they run takes about three times longer, and a browser launch suffers most.
- **Trusted artifacts** (prompts, scripts, the security brief) are copied to `/tmp` *before* any PR-head checkout. After a checkout, the workspace belongs to the PR; `/tmp` stays main's.
- **The scrub** runs after every checkout (see [design.md](../design.md#the-trust-model-split-trust)).
- **Session sharing**: every agent run produces an encrypted session archive (`MRB3`, Actions artifact kept 90 days plus a sealed summary blob); an offline snapshot is stored separately only when the run has no live share (7 days). With the OpenShare secret set, sessions also stream live to the operator's worker. Output is piped through `share-filter.sh`, which redacts credential-shaped content and keeps share URLs out of public logs. See [security.md](../security.md#encrypted-session-sharing).
- **Config lifecycle**: config + plugins are deleted seconds after opencode boots; an `if: always()` step guarantees removal on every exit path. Each run's step summary carries a bare `opencode stats` usage block.
- **Reactions**: the post that triggered the run gets 👀 → 🚀/😕 everywhere: comments, inline review comments, PR and issue bodies, discussion subjects (GraphQL). The agent may add its own tasteful reactions.
- **Pause switch**: the `AGENT_PAUSED` variable makes every agent workflow skip visibly (gray). The stub and gate keep running so merges stay blocked while paused.
- **Merge orders**: a maintainer's explicit order to merge a PR ends through the merge endpoint (`/tmp/instructions/merge.md`): the agent's own approving review at the final head, the compliance status read (it may start the check with `/tmp/post/run-compliance.sh`, the one dispatch an agent session is allowed), then a merge pinned to that head. It never merges on its own initiative and never bypasses the ruleset.
- **Live check (temporary):** this PR exercises the stateful compliance lane and the automatic Magic Context staging (archive round-trip, standing orders, exception provenance). Safe to close.

Delta check line for the live state test.
