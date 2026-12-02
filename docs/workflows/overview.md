# Workflows

One page per workflow. Each page covers: what triggers it, where it executes from, what it can do, every knob it reads, what its failures mean, and how to test it.

| Workflow | One-liner | Page |
|---|---|---|
| Agent Router | The single comment entrypoint, parses, dispatches exactly one target per match | [agent-router.md](agent-router.md) |
| PR Review Trigger | Zero-secret stub: decides review-wanted, posts the pending marker, dispatches the thread agent | [thread-lane.md](thread-lane.md) |
| Inline Review Comment Router | Zero-secret signal: dispatches the thread agent for an @mention in an inline review comment | [thread-lane.md](thread-lane.md) |
| Inline Review Comment Bridge | `workflow_run` completion: finishes the dispatch for fork PRs (read-only tokens) | [thread-lane.md](thread-lane.md) |
| Thread Agent | One persistent session per thread: triage, review, mentions, fixes, merge orders | [thread-lane.md](thread-lane.md) |
| Compliance Check | The end-of-life merge audit (`/mirrobot-check`) | [compliance-check.md](compliance-check.md) |
| Compliance Gate | Redundant pending-marker poster, insurance against silent API outages | [compliance-gate.md](compliance-gate.md) |
| Bot Reply (Guest) | The guest lane: agent sessions in FOREIGN repos (cross-repo mentions, foreign reviews/discussions) | [bot-reply-guest.md](bot-reply-guest.md) |
| Mention Poller | Cross-repo ears: the account's notifications → guest sessions | [mention-poller.md](mention-poller.md) |
| Agent Bootstrap | One-dispatch setup: seeds every variable, prints the secrets checklist | [agent-bootstrap.md](agent-bootstrap.md) |
| Excerpts Refresh | Weekly rebuild of the landing page's auto-card pool | [excerpts-refresh.md](excerpts-refresh.md) |
| Scrub Fixture Suite | The batteries, CI enforcement of every contract in these docs | [scrub-fixtures.md](scrub-fixtures.md) |

## The shared lifecycle

**Base-branch sync doctrine** (for the stub and the gate above; the review-comment pair is in the table too): platform changes land on main; the integration branch ("dev" here, whatever yours is named) needs no per-batch sync; when it *should* be current (a stub or the gate changed), sync with `git merge main` into it, never copy-commits. Note the review-comment signal's file comes from the PR's **merge commit**, not from its base or from main: the merge commit is "base at the time the PR was last updated + the PR head", so any PR opened or pushed after the signal landed already carries it. A PR whose merge commit predates the signal gets no review-comment runs until something pushes to its branch (one push refreshes the merge ref). That only produces the *workflow file*; the work itself (the thread agent, the guest lane, compliance) always runs from main and checks out the PR head at the recorded SHA. Full story: [design.md](../design.md#the-update-doctrine).

Several mechanics repeat across the agent workflows; documented once here, referenced everywhere:

- **Bot setup** (composite action `.github/actions/bot-setup/`) resolves the identity (account PAT or App token), configures git, writes the OpenCode config, applies per-agent model overrides, registers credential-leaf masks, installs the content packs, starts the opencode installer and the upstream skill fetch in the background, waits for the installer and restores two caches: opencode's plugin SDK (both directories it installs into plus the model catalog and cache lock/version files; keyed by opencode version) and the installed config-plugin packages (Magic Context; keyed by the final sorted plugin list). A cold plugin set installs once and is saved before the turn; later runs restore in seconds instead of re-downloading a tree measured at ~586 MB. Then the pack extensions start and, only when a cache missed, the boot report runs beside them (plugin errors plus the discovered skill names); a warm run skips that boot and the agent's own opencode session loads the cached plugins. The heavy steps still start in order on purpose: on the runner's two cores a background job started while they run takes about three times longer, and a browser launch suffers most.
- **Trusted artifacts** (prompts, scripts, the security brief) are copied to `/tmp` *before* any PR-head checkout. After a checkout, the workspace belongs to the PR; `/tmp` stays main's.
- **The scrub** runs after every checkout (see [design.md](../design.md#the-trust-model-split-trust)).
- **Session sharing**: every agent run produces an encrypted session archive (`MRB3`, Actions artifact kept 30 days; after a successful upload that continues the same session, a thread's superseded archives are pruned unless `SESSION_STATE_KEEP_HISTORY=true`; a failed upload or a fresh fallback deletes nothing), plus an offline snapshot stored separately only when the run has no live share (7 days). With the OpenShare secret set, sessions also stream live to the operator's worker. Output is piped through `share-filter.sh`, which redacts credential-shaped content and keeps share URLs out of public logs. See [security.md](../security.md#encrypted-session-sharing).
- **Run summaries**: each lane renders one digest through `run-summary.sh` (thread, trigger, session state, token/cost totals for the session and the turn, live-share state, archive and snapshot names; the sealed meta blob and the compliance usage block stay collapsed). Agent workflow runs carry a readable `run-name` (`Thread turn · pr #32 · mention`), and the router links the run it spawned straight from `gh workflow run`'s output.
- **Config lifecycle**: config + plugins are deleted seconds after opencode boots; an `if: always()` step guarantees removal on every exit path.
- **Reactions**: the post that triggered the run gets 👀 → 🚀/😕 everywhere: comments, inline review comments, PR and issue bodies, discussion subjects (GraphQL). The agent may add its own tasteful reactions.
- **Pause switch**: the `AGENT_PAUSED` variable makes every agent workflow skip visibly (gray). The stub and gate keep running so merges stay blocked while paused.
- **Merge orders**: a maintainer's explicit order to merge a PR ends through the merge endpoint (`/tmp/instructions/merge.md`): the agent's own approving review at the final head, the compliance status read (it may start the check with `/tmp/post/run-compliance.sh`, the one dispatch an agent session is allowed), then a merge pinned to that head. It never merges on its own initiative and never bypasses the ruleset.
