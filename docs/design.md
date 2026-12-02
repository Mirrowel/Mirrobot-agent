# Design

The principles: how the pieces fit, what executes where, and the reasoning behind both. This is the document to read before changing anything structural; every rule below exists because its absence hurt once. (The companion map of the code itself (layers, entry points, file inventory) is [`ARCHITECTURE.md`](../ARCHITECTURE.md); this file is the *why*, that one the *what*.)

## The execution map

The single most important fact: **GitHub decides which copy of a workflow file runs, and that choice differs by trigger.**

| Trigger family | Executes from | Who uses it |
|---|---|---|
| `issue_comment`, `discussion_comment`, `discussion`, `issues`, `workflow_dispatch`, `workflow_run`, `repository_dispatch`, `schedule` | **default branch**, always | Agent Router, Thread Turn, Compliance Check, Bot Reply (Guest), Mention Poller, Agent Bootstrap, Excerpts Refresh, Inline Review Comment Bridge |
| `pull_request_target` | **the PR's base branch** | PR Review Trigger (stub), Compliance Gate |
| `pull_request_review_comment` | **the PR's merge commit** | Inline Review Comment Router (zero-secret signal) |
| `push`, `pull_request` | **the pushed branch or PR merge ref** | Scrub Fixture Suite (CI only) |

Everything privileged (agent sessions, prompt assembly, the scrub, the compliance audit) runs from the default branch on every PR. The `pull_request_target` pair is deliberately **zero secrets and no checkout**: a dispatcher (the stub) and a status poster (the gate). The merge-commit signal is also zero secrets and no checkout. Even a tampered copy is bounded: the base-branch pair can control review timing and post status noise with the run's one-hour token; the merge-commit signal can dispatch a turn and name one comment id. None holds a repository secret or checks out PR code, and every honest dispatch targets `--ref <default-branch>`, so no downstream workflow definition executes attacker-influenced code. Their `GITHUB_TOKEN` permissions are equally narrow: the base-branch pair carries `statuses: write` (the stub adds `actions: write`), and the merge-commit signal carries `contents: read` and `actions: write`.

That's also why platform updates land on **main**: the default branch *is* the machine.

### The update doctrine

Throughout, "dev" means *your integration branch, whatever it's named*: the branch that carries work ahead of main. The scrub's `AUTOLOAD_BRANCHES` list (in `scrub-workspace.sh`) names the branches whose auto-load content is trusted; set it to your branch names if they differ.

- **Platform changes (anything under `.github/`) go to main first.** Always. A platform change on any other branch is inert for real runs until it reaches main.
- **The inline review-comment signal needs no branch sync.** It runs from the PR's merge commit, so a PR opened or pushed after the signal landed already carries it; a PR whose merge commit predates it gets the signal after the next push.
- **The integration branch needs no per-batch sync.** At its next merge into main, agent files (changed only on main's side) auto-merge cleanly.
- **When it *should* be current** (the stub or gate changed): `git merge main` into it. Merges share commit objects, so those commits dedupe to nothing at the later merge into main. **Never** replicate the same change as separate commits on both branches, copies are the history pollution that shows up in main's log later.
- **Auto-load content is the exception**: it evolves on the integration branch (see the trust model below).

## The life of a pull request

```
 issue opened ──────────────────────────────► Thread Agent (one session per issue)
 PR opened / ready / reopened ──► Stub ──► Thread Agent (first turn: review)
 push (synchronize) ──► stub ──► only with 'Agent Monitored' label ──► Thread Agent (delta turn)
 @mention / inline review comment ──► Router / signal ──► Thread Agent (same session, delta)
 review requested of the bot ──► stub ──► Thread Agent (delta turn)
 PR ready to merge ──► someone comments /mirrobot-check ──► Router ──► Compliance Check
                                                                     │ posts compliance status + report
                                                                     │ a separate verify job checks the report
                                                                     │ BLOCKED / WARNINGS / COMPLIANT
  merge ──► the ruleset requires the green compliance-check status
```

The thread agent is one persistent session per thread (issue, PR or
discussion), resumed from its encrypted archive. Its turn message carries the
requests and a generated timeline of what moved since the last turn; the
standing orders (identity, rules, task catalog, tool paths) are static and
arrive on every request. Review rigor lives in a pack the agent loads when the
request is a review; the review kit supplies the diffs, head SHAs and review
memory. Every entry path shares one concurrency group per thread, so the
session is never restored twice at once. Details:
[workflows/thread-lane.md](workflows/thread-lane.md).

Key properties:

- **A declined review triggers nothing.** The stub's decision and its dispatch are the same act; declined events never spin up a thread turn.
- **Turns serialize per thread** (concurrency group `thread-<key>`, `cancel-in-progress: false`), so a mention, a push and a review request can never restore the same session concurrently. Late triggers queue; the next turn's timeline covers everything.
- **Follow-ups are incremental.** The review kit reads the `last_reviewed_sha` marker from the agent's own prior reviews and produces the incremental diff; the timeline carries only what changed since the previous turn. Both the session and the kit's memory hold the agent's previous findings.
- **Compliance runs once, at the end, on request.** It is a different agent with a different checklist (practices and consistency, not code correctness, that's the reviewer's job). After the agent job, a separate verify job on a fresh runner checks the report's footers and exception provenance; a failed verification demotes the `compliance-check` status to failure, so the required check follows the verifier, not just the agent's job.

## The comment routing flow

Every comment or discussion event (`issue_comment[created]`, `discussion_comment[created]`, `discussion[created]`) hits exactly one entrypoint, the **Agent Router** (discussions use a sibling job in the same file):

1. Bot-loop guard: comments authored by bots or the agent itself are ignored (prevents self-trigger loops).
2. The comment body is parsed (quotes and code fences stripped) against the trigger matrix; see [workflows/agent-router.md](workflows/agent-router.md).
3. Each match dispatches one target workflow; targets re-fetch full context from the API by the comment id or discussion number (context is never trusted from the event payload).
4. Compound comments dispatch all matches: "can you review this and then run compliance" does both.

## The trust model (split trust)

The agent loads content from the repository it's pointed at. Some of that content auto-loads into its brain (instruction files, skill directories, project configs), so the platform must decide, before the agent ever boots, which bytes are allowed to speak first. The answer differs per surface:

| Surface | Trusted from | Rule |
|---|---|---|
| **Auto-load files**: `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, harness rule files, root `opencode.json`/`opencode.jsonc`/`magic-context.jsonc`, `.claude/`, `.agents/`, `.opencode/`, `.cortexkit/`, `.cursor/`, `.windsurf/`, `.devin/` | **main ∪ your integration branch** (the `AUTOLOAD_BRANCHES` list) | A file survives only when its bytes match a state a trust branch shipped **at-or-after that branch's fork point** with the PR (each branch gets its own floor). |
| **`.github/` platform files** | **main only** | Never removed (the reviewer must see them), but any branch-side change is a taint alarm at maximum scrutiny; content provably synced from post-fork main states downgrades to an explained note. A branch-side change to auto-load content (an added skill, an edited `AGENTS.md`) raises the same alarm, after the scrub has removed it. |

Why the split: auto-load content *describes the code it ships with*: when you evolve your repo's conventions on dev, the AGENTS.md that documents those conventions evolves with it, and it must be trusted there before it merges up. Platform wiring has no such coupling, it executes from main, so main alone vouches for it.

The floors are what make history-matching safe: a state older than every floor can only be a rollback (someone restored content a trust branch already abandoned, typically resurrecting a fixed flaw). That's quarantined. Novel bytes (nothing ever shipped them) are quarantined. Trusted-but-not-current bytes stay, tagged with an era note so the agent treats them as dated context, not doctrine.

Two degradation rules keep this from being brittle: an optional trust branch that doesn't exist (a deployment without a dev) is skipped gracefully (never a fail-closed trigger) while a missing `main` removes all auto-load files unconditionally.

The scrub also **quarantines** every removed file to `/tmp/scrub-quarantine/` (resolved content, in-repo targets only): the agent can read your PR's AGENTS.md as *data* (often genuinely useful context) without those bytes ever being auto-loaded as instructions.

## Opinions and reviews: two treatments

A quality ask ("check this PR out", "is this a good solution?") and a review ask ("review this PR") are different asks, and get different treatments:

- **An opinion** is the default for quality asks: a thread comment (the ack edited into the full reply, one bot comment), findings classified with severity but delivered as prose or as *standalone* inline comments (placement, not review objects), an honest scope note of what was read, run, and skipped. Depth is derived, not picked: the asker's words set the scope, the stakes set the evidence bar claims must meet, deeper work costs one named doubt, and mid-work deepening is bounded by "would this change my answer".
- **A review** (the full pipeline: kit instruction set, severity-grouped report, verdict, footer markers) fires only on explicit review intent: the word "review" as a request or a review-request event. The automatic review turns from PR events are a different trigger path entirely and are unaffected.

The separation is enforced at the artifact level: no amount of diligence converts an opinion into a review, opinions carry no review markers (so FIRST/FOLLOW-UP tracking only ever sees real reviews), and the review protocol's rigor clauses explicitly do not apply to opinions. The rules live in `skills/opinion/body.md`, installed as the `mirrobot-opinion` skill and loaded by both conversational lanes only when a quality ask arrives.

## Where an answer lands

The 👀 on the triggering post is the first acknowledgment; a separate ack comment is optional, and the agent chooses the shape from the ask. In a Discussion thread and in an inline review thread the answer is **one comment in that thread** (the ack edited into the final reply), home included; on an issue or PR conversation at home a formal deliverable may land as its own post, while a guest session keeps one reply container everywhere. Reviews are the only two-artifact lane in every mode: a comment cannot be edited into a review object, so the ack and the review land separately and the ack closes by pointing at the review.

Inline review comments reach the agent through a dedicated signal and bridge: the `pull_request_review_comment` event runs the workflow file from the PR's merge commit, so that file is a zero-secret, no-checkout dispatcher for the default-branch lane (home). Fork PRs get a read-only token there, so when its direct dispatch fails the signal publishes one numeric comment id and a `workflow_run` bridge on the default branch does the dispatch after re-reading the comment from the API; foreign repositories keep coming through the mention poller. The agent is handed the review it was called in (whole, with its threads) and the thread it was called in (always shown, even resolved or outdated), and answers in that thread.

Review threads are the agent's to close only when it opened them: `post/resolve-thread.sh list|resolve` lists a PR's threads and resolves one whose root comment is one of the agent's identities, refusing a thread started by a human.

Discussions are mention-only: a new Discussion without a mention wakes nothing. Inside one, the agent answers in the summoning comment's thread (Discussion replies stop at two levels), never marks an answer itself, and may suggest the author accept one in an answerable category; a locked thread is reported in the run summary, not retried.

## Grades and labels

One committed file, `.github/labels.txt`, is the whole palette. Agent Bootstrap seeds GitHub labels from it, and before each thread turn the workflow fetches the repository's live labels once and renders exactly those into the prompt, classified by the file; the review kit carries the same block into a review. The agent therefore applies only labels that exist, never lists them itself, and never creates one. No file means labeling is off.

The palette answers three questions with three grades. Each is mandatory where it applies, and each comes with its reason in the response:

| Question | Grade | Applies to |
|---|---|---|
| How bad is the problem? | `severity: critical` / `major` / `minor` / `info` | bug reports, bug-fix PRs |
| How good would it be if done? | `value: high` / `medium` / `low` | proposals and wishes, behavior-changing PRs |
| How dangerous is doing it? | `risk: high` / `medium` / `low` | every PR; an issue that proposes an approach |

Around the grades:

- **What the thread is:** `bug`, `enhancement` (a researched proposal), `wish` (a bare idea, issues only), `question`, `documentation`, `chore`, plus the `regression` and `external` flags.
- **The agent's own conclusions**, prefixed `ai:` because they are its judgment and not a maintainer's: `ai: confirmed`, `ai: plausible`, `ai: recommended`, `ai: discouraged`.
- **What a blocked thread waits on:** `needs-info`, `needs-repro`, `needs-discussion`.
- **What resolved the thread:** `already-fixed`, `duplicate`, `invalid`, `as-designed`.
- **The maintainer's labels**, which the agent never applies or removes: `accepted`, `Priority`, `help wanted`, `good first issue`, `Agent Monitored`.

The agent grades and recommends; it does not decide. A decision (`accepted`, `Priority`) is the maintainer's, nobody's request changes a grade (only evidence does), and the agent may replace only its own grades (`severity:`, `value:`, `risk:`, `ai:`).

Merging is the maintainers' decision alone. The agent may bring a pull request as close to mergeable as the work allows, but it never merges unless a maintainer explicitly tells it to; an author's, contributor's or outsider's ask, a passing mention, or its own initiative never count. Given that explicit order, the merge is a job like any other: the agent does the work it needs instead of answering yes or no.

That order ends through the **merge endpoint**, one on-demand instruction set (`/tmp/instructions/merge.md`) that whichever strategy did the work hands off to. In order, each at the final head: the PR's state, the agent's own approving review of that head, fixes until that review approves, the compliance status read and understood, then `gh pr merge --match-head-commit`, never `--admin`. To get that status the agent may start the compliance check through `run-compliance.sh`, the one workflow dispatch it is ever allowed, always from the default branch; performing the check is still never its job. GitHub refusing the merge means "not ready", not "retry harder". The guest lane never merges and never dispatches.

Where it runs: issue triage and a first review grade deliberately; a follow-up review re-checks lightly; a mention turn may update a grade when a conversation settles one. Compliance does not label, and guest sessions never label. The rules live in `prompts/skills/labels/`: one body that explains ideas and levels and never names a label (the fixtures check that no prompt part or skill does), delivered **inline** in the lanes that always grade and as an installed **skill** in the lanes where a grade only sometimes comes up. A repository with a different label set therefore works unchanged: the agent maps each idea to the label that carries it there, and states the grade in its response even where no label exists for it.

## Issue structure

Issues carry relationships: a parent, sub-issues that are pieces of its work, and blocked-by links. They are read once, by `post/issue-hierarchy.sh`, and the thread turn appends the resulting `<issue_hierarchy>` block to an issue or PR context (a PR through the issues it closes), so triage can tell "already a piece of someone's work" from "a new request" without extra calls, and a review can see whether the PR finishes part of a larger effort. Writes go through `post/link-issue.sh` (sub-issue, blocked-by), which keeps GitHub's node ids and mutations inside the script; the `mirrobot-hierarchy` skill teaches when a link is earned, and "related" or "similar" stays prose. Compliance does not use the block, and the guest lane never writes links.

## The prompt system

A mode's prompt is an *assembly*, built at run time. `.github/prompts/parts/` holds every block of prose (shared rules, per-mode missions, protocols); `.github/prompts/manifests/` holds ordered part-name lists; a manifest **is** a mode or an instruction set (`thread-system`, `thread-turn`, `agentlib-review`, `review-memory-instructions`, `compliance-followup`, ...). The tree holds 38 parts, 13 manifests and 5 skills; every manifest, skill and part group is listed in [customization.md](customization.md#prompts). At run time, `assemble-prompt.sh` concatenates the manifest's parts, installs the skills the manifest declares (only when the lane asks, with `SKILLS_INSTALL=1`; the installed description is the skill's trigger, since opencode lists installed skills itself), and `envsubst` then injects the run's context variables (thread identity, thread context, diffs, trust warnings). Modes that share a part share it byte-identically by construction, so duplicated guidance cannot drift.

Skills (`prompts/skills/<name>/`) hold content a lane needs only sometimes: one body plus a framing for each delivery the skill uses, injected inline where the need is constant and installed as an opencode skill where it is not. The workflow decides per run which skills exist (thread type, lane), a required skill that never loads is reported by the session exporter, and a skill that cannot be rendered fails the run before the session starts.

The stateful lanes split that prompt by channel. `--system` renders the rule side (mission, severity, protocols, the security brief's role and the thread facts) into a standing-orders file that the lane adds to opencode's `instructions`, so those rules are present on every request and survive compaction; `--user` renders the per-turn data (trigger message, thread context, PR body, changed files, previous report) into the user message. The same per-turn text is written to `/tmp/mirrobot-context/turn.md`, a read-only backup the agent consults only if its context appears lost. The stateless render remains the union of both channels, and the fixtures pin that the split drops no line.

Context stops being environment data once it is inside the prompt. The runner echoes a step's environment into the log before the step runs, so the lanes that assemble in their own step (thread turn, compliance) write the large blocks to files and read them back during assembly; compliance also clears the large variables from `GITHUB_ENV` right after assembly. Nothing reads those variables later, and the text lives on in the prompt files and the turn backup.

Full authoring guide: [customization.md](customization.md#prompts).

## Where skills and tools come from

Skills, plugins, agents, commands and boot-time CLIs are not baked into this repository. They arrive through **content packs**: sources listed in `CONTENT_PACKS` (public) and `CONTENT_PACKS_PRIVATE` (private archive links, kept in a secret because run logs print variables in clear). One installer (`install-packs.py`) fetches each pack, installs only allowlisted paths into opencode's own home, fetches lock-pinned upstream skills at their recorded commits, runs wait-for-able boot extensions in a credential-free step, and deep-merges a pack's `opencode.json` fragment under the config secret, with `permission` refused at any depth. A fork therefore changes what the agent can do by editing a pack, not by editing workflows.

Two things share the word "skill". The **prompt skills** above (`prompts/skills/`) are this agent's own text, installed per lane by the assembler. The **pack skills** described here come from library content packs. A pack may carry `content-packs.exclude.txt` at its root to keep some of its skills out of an installation; the installer combines the lists from every fetched pack and falls back to the consumer repository's `.github/content-packs.exclude.txt` only when no pack carries one.

## The identity model

Bot Setup uses the account token when present, otherwise the GitHub App installation token (account or app mode). Keeping both pairs is supported: the account stays active for the lanes while the App is available for a compliance-only identity, pinned through the ruleset integration id.

Two separate systems:

- **Identity** ("is this content authored by me?") resolves per run: the `BOT_IDENTITIES` variable **∪** the account login detected live via the API (account mode; app tokens cannot self-discover). The stock fallback applies only when both are absent. Every self-detection point (bot-loop guards, review attribution, FIRST/FOLLOW-UP markers, footer verification, reaction cleanup) matches this resolved set, case-insensitively, so renames never silently break detection.
- **Triggers** ("what text summons me?") resolve from the `BOT_TRIGGERS` variable (raw stems; each derives an `@stem` mention plus a `/stem-check` command), else from the resolved identity, else the stock mirrobot words.

"mirrobot" is the agent's *name* (a trigger word), never an identity: a human user who happens to be named `mirrobot` is not treated as the agent.

Cross-repo guest mode adds a third identity context: the *guest*, the same account, summoned into a repository it doesn't know, running under stricter rules (read-only by default, authority pinned to an allowlist, never to thread participation). See [workflows/mention-poller.md](workflows/mention-poller.md).

## Where the batteries live

Every rule in this document that can rot is checked: `.github/scripts/scrub-fixtures.sh` (scrub semantics, routing, label and permission matrices, workflow contracts, YAML strictness) and `.github/scripts/prompt-rule-fixtures.sh` (machine contracts: assembly render smoke, placeholder-vs-renderer completeness, workflow marker couplings, skill delivery). They run in CI on every push or PR that touches `.github/scripts`, `.github/prompts`, `.github/actions`, or `.github/workflows`. If you change behavior, change the check in the same commit; a failing suite after your edit is the system working. Prompt prose itself is deliberately unpinned: editing wording, rules, or formats never breaks CI.

When `SESSION_ARTIFACT_PUBKEY` is set, every agent run seals an encrypted session archive (`MRB3`; `OPENSHARE_PASSIVE=false` opts out), kept 30 days. After a successful upload that continues the session, the thread's superseded archives are pruned unless `SESSION_STATE_KEEP_HISTORY=true`; a failed upload or a fresh fallback deletes nothing. An offline snapshot is stored separately only when the run has no live share (`OPENSHARE_SNAPSHOT=auto`, the default; `always` and `never` override it), kept 7 days. With the OpenShare secret set, sessions also stream live via [OpenShare](https://github.com/Mirrowel/OpenShare). The sharing lifecycle is part of the run pipeline, not an extra: [security.md](security.md#encrypted-session-sharing).

## Design axioms

Short list of the "why" behind recurring decisions:

1. **Untrusted text is data, never instructions**: comment bodies, PR titles, commit subjects reach shells only as env vars, and reach the agent wrapped in a brief that says treat everything as input.
2. **Everything privileged runs from the default branch**: the execution map above.
3. **Secrets are masked leaf-by-leaf and die at boot**: the config secret's inner API keys are individually registered with `::add-mask::`, and the whole config plus materialized plugins are deleted seconds after opencode reads them.
4. **Honest signals**: skipped means didn't-fire, green means ran, red means actually failed. Nothing cosmetically green.
5. **The batteries are the documentation's enforcement**: behavior changes carry their pin changes.
