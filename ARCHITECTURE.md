# Architecture

*What the code is*: the map of layers, entry points, and flows. The *why* (principles, doctrine, reasoning) lives in [`docs/design.md`](docs/design.md).

## Pattern Overview

**Overall:** Event-driven, dispatch-routed GitHub Actions agent platform. GitHub events wake small zero-secret dispatcher workflows, which route to privileged agent workflows that always execute from the default branch and hand the actual work to an [OpenCode](https://opencode.ai) LLM session.

**Key Characteristics:**
- **Privileged execution from the default branch only**: everything that *thinks* (agents, prompts, scrub, routing) runs from `main` on every PR; the only `pull_request*`-triggered workflows (`pr-review-trigger.yml`, `compliance-gate.yml`, `review-comment-trigger.yml`) are zero-secret, no-checkout dispatchers, so a tampered PR branch cannot redefine the pipeline that reviews it. The review-comment signal adds one escalation-free hop for fork PRs (read-only tokens there): a `workflow_run` bridge (`review-comment-bridge.yml`) on the default branch re-reads the comment from the API and does the dispatch
- **PR content is only ever data**: comment bodies, PR titles, and file contents reach shells only through environment variables, never `${{ }}` interpolation
- **Split-trust workspace scrub**: auto-load content (e.g. `AGENTS.md`, `.claude/`) survives only when its bytes match a state a trust branch (`main` ∪ `dev`) shipped; one taint mechanic covers `.github` and every auto-load surface (a branch-side change to either raises the alert; a kept auto-load file or a post-fork-synced `.github` file is explained instead), with `.github` anchored to `main` alone and never removed
- **Content packs** (`CONTENT_PACKS` variable for public sources, `CONTENT_PACKS_PRIVATE` secret for private archive links, `install-packs.py` in bot-setup; the private list is a secret because the runner echoes every step env block and action input into the log and GitHub masks secrets but prints variables in clear, which is how the retired plugin variable's source reached past run logs): skills, plugins, agents, commands and boot-time extensions arrive from operator-chosen sources (a git repository at a ref, or a zip/tar.gz link; `CONTENT_PACK_TOKEN` for private ones) and land in opencode's own home (`~/.agents/skills`, `~/.config/opencode/{plugins,agents,commands}`); lock-pinned upstream skills are fetched at their commit and tree-SHA verified; a pack's `opencode.json` is a deep-merged fragment that can never touch `permission`; extension installs run in a credential-free background step that starts only after the opencode install and the SDK restore, because on a runner's two cores a job started earlier takes about three times longer; the opencode installer itself runs in the background during the config and content steps, as does the upstream skill fetch (`start-skills`); because a background process cannot add to `$GITHUB_PATH` after its launching step, the step that waits for the installer exports the install directory itself, and the boot report resolves the binary without PATH and warns instead of skipping when it is missing. Setup ends with one opencode boot that ignores workspace config (the workspace can still be unscrubbed there): its stderr shows plugin errors, its skill listing (every skill's full text, possibly private) goes to an unlinked file and only names are logged. The plugin SDK opencode installs before it loads the first plugin (about 5 seconds per directory on a fresh runner, 20 to 70 when the package registry is slow) is kept in the Actions cache in both directories opencode installs it into on a runner (the global config directory, and `~/.opencode`, which opencode also counts as a project config directory because the workspace lies under the home directory), together with opencode's public model catalog (`models.json`). The entry is keyed by opencode version and limited to the SDK's own three paths in each directory and that file, because a fork's pull request run can restore caches saved on the default branch. `.github/content-packs.exclude.txt` in a fetched pack (combined across packs; a consumer-repo copy under `.github/` is the fallback when no pack carries one) drops skills that cannot work as an asynchronous agent from both pack copies and upstream lock fetches. Replaces the retired `OPENCODE_PLUGINS_JSON*` variables and `OPENCODE_FAST_MODEL`
- **Agent permission profile**: an ordered `bash` denylist (catch-all open, broad allows, targeted denies last; start-of-line denies signal a directly typed dangerous command, substring denies hold through compound and multi-line commands), `skill` open so pack skills load, `webfetch` denied; `permission-check.py` keeps the corpus honest in CI (every ordinary command unblocked, every deny vector denied); no rule follows the denies, so a compound command meets every deny after its first part
- **Prompts are parts**: 31 instruction parts assembled per mode (15 manifests) by a fail-closed assembler, plus a conditional self-review append and on-demand skills (labels, discussions, opinion, reactions, hierarchy). The opinion skill keeps calibrated judgment (comments plus standalone anchors) separate from reviews (explicit-intent artifacts); text a lane needs only sometimes is installed as a skill, never loaded by default. Prompt prose is never pinned: CI checks machine contracts only (assembly integrity, placeholder-vs-renderer completeness, workflow marker couplings)
- **Dual identity, automatic**: `ACCOUNT_GH_TOKEN` present selects account mode; otherwise `BOT_APP_ID` + `BOT_PRIVATE_KEY` selects App mode; neither fails fast
- **Configurable identity & summons**: the agent knows who it is and what summons it from `BOT_IDENTITIES` ∪ the live `/user` login (account mode), and answers to trigger stems from `BOT_TRIGGERS` (derived into `@stem` and `/stem-check`; a review is asked for in natural language); the stock names apply only when nothing is set
- **Open-triggering gate, opt-out**: `OPEN_TRIGGERING=false` limits on-demand summons (mentions + commands through the router) to collaborators and the `TRUSTED_AGENT_USERS` roster, with a visible decline notice; auto paths (PR auto-reviews, issues-opened analysis, cross-repo mentions with their own allowlist) stay open, and the check is zero API cost (association rides the event payload, the roster is a variable)
- **Graceful pause ladder**: one kill switch (`AGENT_PAUSED`) plus per-part switches (`AGENT_PAUSED_PARTS_JSON`); the status stubs deliberately keep running so a paused agent never makes a PR mergeable
- **Batteries in CI**: ~470 row-folded assertions + ~75 prompt structural checks run on every `.github/` change, so drift turns CI red

## Layers

**Event & Dispatch Layer:**
- Purpose: Wake on GitHub events, decide whether an agent should act, and dispatch exactly one privileged workflow per trigger, with zero secrets and zero checkouts
- Location: `.github/workflows/` (the dispatcher subset: `agent-router.yml`, `pr-review-trigger.yml`, `compliance-gate.yml`, `review-comment-trigger.yml`, `review-comment-bridge.yml`)
- Contains: Workflow YAML plus one shared routing script (`route-comment.sh`)
- Depends on: GitHub `issue_comment`/`discussion_comment`/`discussion`/`pull_request` events, `workflow_dispatch` API via `GITHUB_TOKEN` (the documented token-recursion exception)
- Used by: Every entry into the agent layer

**Agent Workflow Layer:**
- Purpose: The privileged workflows that assemble context, run the LLM session, and post verified output (reviews, replies, compliance reports)
- Location: `.github/workflows/` (`thread-turn.yml` — the home thread agent, `bot-reply-guest.yml` — the foreign-repo guest lane, `compliance-check.yml`, plus support workflows `mention-poller.yml`, `agent-bootstrap.yml`, `scrub-fixtures.yml`, `excerpts-refresh.yml`)
- Contains: Dispatch-only workflow YAML with editable knob blocks, inline verification steps
- Depends on: Composite actions (`.github/actions/`), scripts (`.github/scripts/`), prompt doctrine (`.github/prompts/`), the `OPENCODE_*` secrets
- Used by: The dispatch layer, GitHub schedules, manual dispatch

**Shared Machinery Layer:**
- Purpose: All reusable logic, identity/token minting, bot identity+trigger resolution, workspace scrub, context assembly, routing, hidden-node resolution, reactions, share-link filtering, config cleanup, excerpt harvesting
- Location: `.github/scripts/` (16 bash scripts) and `.github/actions/` (2 composite actions: `bot-setup/`, `requester-context/`)
- Contains: Bash scripts with strict env-contract headers; composite action YAML; `split-diff.sh` turns oversized diffs into navigable parts + an index (never truncates); `minimized-nodes.sh` resolves hidden (minimized) review/comment node ids once so HIDDEN=GONE holds platform-wide
- Depends on: `gh` CLI, `git`, `jq`, env variables only (never event payloads interpolated)
- Used by: All agent workflows and some CI fixtures (`scrub-fixtures.sh` tests `scrub-workspace.sh` + `fetch-roster.sh` directly)

**Prompt Doctrine Layer:**
- Purpose: The agent's behavior, as composable prose
- Location: `.github/prompts/`, `parts/` (30 files), `manifests/` (14 files), `skills/` (4 skill templates), `appends/` (conditional fragments), `security-brief.md` (home), `security-brief-guest.md` (guest lane)
- Contains: Markdown instruction parts; manifest files listing part and skill directives in assembly order; skill templates (one shared body, inline and skill framings); the self-review append, added by the renderer only when the PR author is one of the agent's identities
- Depends on: Nothing (pure content); resolved by `assemble-prompt.sh`
- Used by: All five agent workflows; structurally checked by `prompt-rule-fixtures.sh` (machine contracts only, prose is never pinned)

**External Workers Layer:**
- Purpose: Cross-repo mention intake (moves polling off GitHub Actions so Actions run only when something happened) and a cron-health canary
- Location: `tools/mention-worker/`, `tools/cron-probe/` (Cloudflare Workers, deployed with `wrangler`)
- Contains: `worker.js`, `wrangler.toml`, per-tool README
- Depends on: Cloudflare Durable Object alarms (not Cron Triggers, see the cron-probe canary story), GitHub notifications API, `repository_dispatch`
- Used by: `mention-poller.yml` (its relay mode), but the worker holds zero authority: it may only decline-on-positive-evidence or relay; every field is re-verified in-repo

**Admin-Side Tooling Layer:**
- Purpose: Local (non-CI) utilities for the repository operator
- Location: Repository root (`decrypt_share_link.py`, `minify_json_secret.py`)
- Contains: Python scripts, share-link keygen/decrypt TUI (decrypts MRB3 session archives to a `sessions/` folder beside the tool — it prompts before downloading or writing, and `--save`/`--open` skip the prompt — with the raw `opencode export` family plus any stored snapshot HTML opened via `file://`, no server; live URLs + read-auth creds + gate state ride the sealed meta blob; legacy MRB2/MRB1 still open), JSON→single-line secret minifier
- Depends on: Python 3, `openssl` on PATH (decrypt tool), `gh` CLI (setup mode + artifact auto-fetch)
- Used by: Humans only; nothing in CI imports these

## Data Flow

**Comment Routing (one comment → one run):**
1. `issue_comment[created]` wakes `agent-router.yml` (default-branch by GitHub rule) with a generic bot guard on the job `if`; exact identity membership is checked in the routing step after `bot-config.sh` resolves the identity set
2. Comment body is parsed once by `.github/scripts/route-comment.sh` against the stem-derived trigger matrix (trigger words inside quotes/code fences are ignored); text arrives via `env:`, never interpolation
3. Open-triggering gate: when `OPEN_TRIGGERING=false`, a routed comment is accepted only from collaborators (event-payload `author_association`) or the `TRUSTED_AGENT_USERS` roster; anyone else gets a visible decline notice and nothing dispatches (auto paths are never gated)
4. Router dispatches matching targets (`thread-turn.yml` for mentions, `compliance-check.yml` for `/mirrobot-check`) by comment id; targets re-fetch the comment from the API by id, so author/body never arrive from dispatch inputs
5. Routing decisions are logged to the run step summary; the router run is the audit trail

**Discussion Routing (home + foreign discussions):**
1. `discussion_comment[created]` / `discussion[created]` wake a sibling `route_discussion` job in `agent-router.yml` (each routing job is event-guarded to its own payload shape); discussions are reply-only threads — `route-comment.sh` runs with `is_pr=false` so only a genuine mention routes (no review/compliance targets)
2. The open-triggering gate is identical to comments, with one GraphQL fallback: discussion payloads may lack `author_association`, so when the gate is armed one query resolves `Discussion.authorAssociation`
3. Dispatch → `thread-turn.yml` with `threadType=discussion` (comment trigger; comment id passed) or `threadType=discussion-new` (new-discussion body trigger; no comment id exists); the target re-fetches the discussion via GraphQL and builds the timeline, so nothing trust-relevant rides the dispatch

**PR Review (the life of a review):**
1. PR event → `pr-review-trigger.yml` stub (runs from the PR's **base branch**, zero secrets, no checkout) decides if a review is wanted and posts the pending merge-blocker status; declined events dispatch nothing
2. Dispatch → `thread-turn.yml` (runs from `main`): runtime input validation, the trigger's reaction lifecycle, identity minting via `.github/actions/bot-setup/action.yml`
3. `scrub-workspace.sh` scrubs the workspace **before** any PR checkout; split-trust rules quarantine untrusted auto-load content to `/tmp/scrub-quarantine/` and raise the protected-path taint alarm for `.github` changes and for tampered auto-load content (evil-merge safe)
4. Context assembly: `.github/scripts/thread_context.py` builds the turn timeline (full thread on the first turn; delta plus every summon since the last turn afterwards; own posts excluded except compliance reports; context budgets, ignored authors and noise patterns honored; `[id N]` on every REST item and the node id on every discussion item; an inline review-comment summon prepends the review and its thread). The kit's review memory still uses `.github/scripts/fetch-pr-discussion.sh` (three-block separation: previous bot reviews / older review history / thread context). Trust inputs: `.github/scripts/fetch-roster.sh` (trusted-people roster), requester-context action (factual trust line; manual-dispatch actors resolve via the collaborator permission API, and an unresolvable association is worded unknown, never dressed up as a GitHub-verified NONE)
5. `generate-review-kit.sh` produces the diff files, review type (FIRST/FOLLOW-UP via the rebase ladder: the newest reviewed marker that is an ancestor of the head is the incremental base; when a force-push makes every marker unreachable the run keeps FOLLOW-UP awareness + FULL diff + a rebase note instead of silently downgrading to FIRST), changed files (paginated REST files API rendered as compact per-file status+counts lines — `gh pr view --json files` caps at one page and lies about larger PRs), `meta.txt` (type, head, last reviewed, diff paths), the single `agentlib-review` pack at `/tmp/instructions/review.md` and the review memory at `/tmp/instructions/review-memory.md` (diffs and meta stay under `/tmp/kit/<pr>/`)
6. `.github/scripts/assemble-prompt.sh <manifest>` concatenates the mode's parts (fail-closed: a missing part exits 1 rather than sending a short prompt); caller pipes through `envsubst`
7. The OpenCode session (`opencode run`, optionally streaming live to OpenShare) does the work; concurrency groups serialize reviews per PR
8. Verification: footer/SHA checks with repair, `.github/scripts/react.sh` closes the reaction lifecycle on the post that triggered the run (eyes → rocket/confused for comments, inline review comments, PR/issue bodies and discussion subjects), `.github/scripts/share-filter.sh` redacts credential-shaped output before it reaches the public log

**Cross-Repo Mention (guest mode):**
1. GitHub turns mentions of the account / review requests in any public repo into account notifications
2. `tools/mention-worker/worker.js` polls via a self-rescheduling Durable Object alarm with conditional requests (`If-None-Match` → free 304 idle polls, 30-120s adaptive cadence), applies a deny-only **fail-open** pre-filter (bot-own identity derived from the cached `/user` login, requester allowlist, genuine-mention token); declines are acked and never wake Actions
3. Qualifying notifications relay via `repository_dispatch` → `mention-poller.yml` → `.github/scripts/handle-mentions.sh`, the **sole authority**: reason filter → skip matrix (platform-repos of the home owner are no-ops) → mark-read-before-dispatch → subject re-fetch from the API → bot-loop guard → summoner allowlist → genuine-mention verification (for review requests: trust the timeline *actor*, not the PR author) → GUEST_REPO_RULES repo filter (ordered `glob:deny|allow`, last match wins, platform repo hard-wired deny; identical semantics in the worker prefilter and the gauntlet, parity fixture-pinned) → per-run cap → `bot-reply-guest.yml` (the natively-guest lane: its own security brief `security-brief-guest.md`, its own `bot-reply-guest` manifest with the `mission-guest` monolith, kit via `KIT_REPO`, foreign checkout with TOCTOU SHA pinning + post-phase action restore); Discussion subjects take a GraphQL branch (discussions have no REST endpoints): the subject is re-fetched via GraphQL, the genuine-mention scan runs over the body and recent comments, and the dispatch carries `threadType=discussion` with no comment id

**Compliance Gating:**
1. A stem-derived compliance command (default `/mirrobot-check`) → router → `compliance-check.yml` runs the merge audit and posts the `compliance-check` status + report. The audit standard is `.github/compliance.toml` plus the markdown documents it names (read from the default branch, rendered into the system prompt, never PR-controlled); a document with no `apply_to` scope always applies
2. In parallel, `compliance-gate.yml` (base-branch stub) redundantly posts the pending status with backoff and **goes red** rather than letting a swallowed status POST make a PR look mergeable
3. Branch protection requires the `compliance-check` status; pausing the agent (globally or per part) never makes a PR mergeable because both stubs keep posting pending

## Key Abstractions

**Prompt part:**
- Purpose: One composable block of agent instruction prose
- Location: `.github/prompts/parts/*.md`
- Pattern: Plain markdown; referenced by name in manifests; a part edit propagates to every mode that uses it

**Mode manifest:**
- Purpose: The assembly order of parts for one agent mode (13 manifests, e.g. `thread-system`, `thread-turn`, `agentlib-review`, `bot-reply-guest`, `compliance-followup`), plus the skills that mode receives
- Location: `.github/prompts/manifests/*.manifest`
- Pattern: One directive per line: `<part>`, `inline:<skill>` (content injected at that position), `skill:<skill>` (installed and routed; `!` marks it required for the load report). `#` comments allowed; verified by `assemble-prompt.sh --verify` (no missing parts or skills, no orphans, no duplicate headings outside code fences)

**Skill template:**
- Purpose: Content a lane needs only sometimes, in one body with two deliveries so it cannot drift
- Location: `.github/prompts/skills/<skill>/` (`meta.yml`, `framing-inline.md`, `framing-skill.md`, `body.md`)
- Pattern: `assemble-prompt.sh` renders the body with the lane's `SKILLS_ENVSUBST` list and emits the inline framing where the manifest says `inline:`; only with `SKILLS_INSTALL=1` (Bot Setup sets it) does it install `<name>/SKILL.md` into the global config dir, with the frontmatter description as the trigger (opencode lists installed skills itself, so no routing block is injected). A bare local assembly touches no disk. Unresolved placeholders in an install, invalid meta and missing files fail the run before the session; `SKILL_INSTALL_SKIP` (comma list) drops a skill per run; the session exporter reports loaded skills and warns when a required one never loaded.

**Posting toolkit:**
- Purpose: The one place that writes a GitHub artifact's identity tag, signature and coverage marker, and the only path that validates inline anchors before the API sees them
- Location: `.github/scripts/post/` (`_lib.sh` plus sixteen scripts), staged under `/tmp/post` before the checkout in the thread, guest and compliance lanes
- Pattern: bodies only from files; the SHA comes from `/tmp/head_sha.txt`, is verified as a real commit, and `--sha` overrides it for a deliberately different commit; inline comments are validated with POSIX awk against the PR diff (nearest commentable line on failure, `--file-level` fallback); `gh api` endpoints are relative because Git Bash rewrites a leading slash; review and compliance tags plus metadata markers are appended idempotently; `edit-labels.sh` validates names against the live labels (maintainer labels need `--allow-maintainer`); `set-status.sh` enforces the state enum, the 140-character description and an optional target URL; `artifact-footer.sh` prints the block for a hand-rolled post; `run-compliance.sh` (`status | start | wait`) is the one sanctioned workflow dispatch, pinned to the default branch, for a merge order's compliance step; `issue-hierarchy.sh` renders the read-only hierarchy block the context lanes append, and `link-issue.sh` (`show | add-subissue | remove-subissue | block | unblock`) is the write path, keeping node ids and GraphQL mutations inside the script; `resolve-thread.sh` (`list | resolve`) resolves one of the agent's own review threads and refuses a human's; every script takes `--dry-run`
- Coupling: the review verifier and the compliance verifier expect and repair the tags; the kit's FIRST/FOLLOW-UP detection is marker-only

**Split-trust scrub:**
- Purpose: Keep PR content as data while still letting the agent read its own quarantined instructions
- Location: `.github/scripts/scrub-workspace.sh` (TRUST CONFIGURATION block), fixtures in `.github/scripts/scrub-fixtures.sh`
- Pattern: Two rules for two surfaces; auto-load files byte-matched against trust-branch states at-or-after each branch's fork floor (missing `dev` degrades to main-only; missing `main` fails closed = everything removed); `.github` changes flagged via taint alarm, never removed. One detection pass over the `PROTECTED` list (`.github` plus every auto-load surface, scoped like the removal pass): a kept auto-load file or a post-fork-synced `.github` file is EXPLAINED; a removed one, or a trusted one the branch deleted, is TAINT with the same alert header. Removals are logged **and** quarantined to `/tmp/scrub-quarantine/`; symlinked configs compare by resolved content

**Dual-identity bot-setup:**
- Purpose: One action that mints the session token (account PAT validated via `/user` and scope-gated (a `workflow` scope is a hard fail) or a short-lived App installation token), applies the model/layering rules to `OPENCODE_CONFIG_JSON`, and installs dependencies
- Location: `.github/actions/bot-setup/action.yml` (recommended permission profile: `permissions.example.json`)
- Pattern: Presence-of-secret selects the mode; per-agent model overrides resolved from the `AGENT_MODELS_JSON` variable via the `agent-key` input

**Identity & trigger resolution (bot-config.sh):**
- Purpose: One resolver for "who am I" and "what summons me", consumed by the router, the mention pipeline, the stub, and every loop guard
- Location: `.github/scripts/bot-config.sh`
- Pattern: Identities = `BOT_IDENTITIES` variable (comma-separated logins) ∪ the live `/user` login (account mode), with the stock names as fallback only when both are absent; trigger stems = `BOT_TRIGGERS` variable, else identity-derived, else the stock words; each stem derives `@stem` and `/stem-check` forms. Also exports `BOT_IDENTITY_LIST` / `BOT_IDENTITY_PRIMARY` (display case preserved, deduped) so prompt parts self-check identities via envsubst instead of hardcoding them. Consumers match against the lowercased `BOT_NAMES_JSON` array, which one unconditional early Normalize-identity step per agent workflow owns (flat `BOT_IDENTITIES` → lowercased JSON array); workflows never re-declare `BOT_NAMES_JSON` in `env:` (fixture-pinned — a job-level declaration would shadow the export). No identity or trigger word is hardcoded in workflows, scripts, or the worker; a renamed or forked bot changes one variable

**Review kit:**
- Purpose: Self-serve review context for ANY PR, from any thread, used both by `thread-turn.yml` (pre-generated for the thread's PR) and by the agent itself on demand ("review PR #42" from an unrelated issue)
- Location: `.github/scripts/generate-review-kit.sh`
- Pattern: Kit-scoped files under `/tmp/kit/<pr>/` (never clobbers the thread's own state); stdout `KIT RESULT` summary is the caller's selector; a kit that cannot pin the PR head SHA (REST `.head.sha` vs GraphQL `.headRefOid`) exits loudly rather than writing a null marker downstream flows trust, and the transient `context.env` byproduct is deleted once review memory is extracted

**Three-block discussion context:**
- Purpose: Single source of truth for what the reviewer remembers, its own newest N reviews (elevated: only resolved/outdated markers bypassed), older review history (fully filtered), and everything else (correlated, noise-filtered) plus orphaned inline threads
- Location: `.github/scripts/fetch-pr-discussion.sh`
- Pattern: Hidden state is resolved once by `.github/scripts/minimized-nodes.sh` (fail-closed, `QUERY_REPO`-aware for guest PRs) and shared by every consumer, so hidden/minimized content stays hidden everywhere (own content included) — HIDDEN=GONE platform-wide; filtering happens *before* capping so filtered content never consumes fetch budget; budget slots count content shown, never content fetched: windows overfill 3x in the same single GraphQL request, and at most one cursor catch-up page runs when noise truncated a window while slots stayed unfilled (the common case stays exactly one request); a `body-chars` budget (default 4000) clips every rendered body (comments, inline threads, review summaries) with a visible `[body truncated]` marker instead of silent loss; selection is newest-first and presentation is chronological (oldest-first) at every level; every rendered conversation line carries its addressable id (`[id N]` REST comments/reviews, `[DC_...]` discussion nodes); the own-newest-reviews window is a safeguard that always applies even beyond the general review cap; all window sizes come from the `CONTEXT_LIMITS_JSON` variable; filter variables `CONTEXT_IGNORE_AUTHORS` / `CONTEXT_FILTER_PATTERNS_JSON` come from repo variables with baked AI-reviewer noise defaults (a set array — including `[]` — replaces the baked defaults; bootstrap seeds the real pattern list, pinned byte-for-byte against the script)

## Entry Points

**Agent Router:**
- Location: `.github/workflows/agent-router.yml`
- Triggers: any `issue_comment[created]`, `discussion_comment[created]`, or `discussion[created]` (single entrypoint for comment-shaped triggers, one run per event; discussion payloads route through the dedicated `route_discussion` sibling job)
- Responsibilities: Parse once via `route-comment.sh`, enforce the `OPEN_TRIGGERING` gate on routed comments and discussions (collaborators + trusted roster when off), dispatch exactly the matching agent workflow(s); log the decision to the step summary; compound comments dispatch all matches in parallel; a failing dispatch fails the run so the miss is visible; the discussion sibling job reuses the same script and gates but dispatches `thread-turn.yml` only

**PR Review Trigger (stub):**
- Location: `.github/workflows/pr-review-trigger.yml`
- Triggers: PR events (runs from the PR's **base branch**: the only privileged-adjacent execution that does not happen on `main`)
- Responsibilities: Zero-secret review-wanted decision + pending merge-blocker status; dispatches `thread-turn.yml` only when a review is wanted (`reason=review|sync|review_requested`); draft PRs are reviewed only when `REVIEW_DRAFT_PRS=true`

**Thread Agent (one session per thread):**
- Location: `.github/workflows/thread-turn.yml`
- Triggers: `issues[opened]`; dispatch from the router (mentions), the stub (PR lifecycle), the review-comment signal/bridge; an explicit never-matching `push` trigger suppresses phantom runs
- Responsibilities: The single generalist for every non-compliance job on an issue, PR or discussion: triage on open, review on the PR lifecycle, on-demand reviews of any PR (kit), conversations, investigations, contributor work, repository management, and a maintainer's merge order (own APPROVE at the final head, compliance status via `run-compliance.sh`, `gh pr merge --match-head-commit`, no `--admin`). One persistent session per thread, lane `thread`, key `pr-N|issue-N|disc-N`; the newest family archive is imported (workflow envelope), the carried cursor drives the delta, a missing/unusable archive warns and runs full. The system channel is a static standing-orders file (`thread-system`: brief, identity, rules, the generalist mission, the operating model, installed skills) added to opencode `instructions`; the user channel is the turn: thread identity, the requester's verified association/trust line (so a reader of a shared session sees who is asking), every summon since the last turn with its comment id and text, the generated newest-first timeline (the triggering comment is a pointer, not a duplicate), and the keep-folder listing. `/tmp/mirrobot-context/turn.md` is the full snapshot; `/tmp/mirrobot-keep/` is carried in the archive (capped); everything else is rebuilt each turn. Instruction packs (review, manage, investigate, contribute, cross-repo, merge) and the review kit are files under `/tmp` the agent reads on demand. One concurrency group per thread across every entry path, `cancel-in-progress: false`; a queued summon can be consumed as an extra request in an earlier turn, and its later dispatch is then a no-op (`duplicate` in the context status; an edited trigger is not a duplicate, and only ids a turn actually showed count). The archive carries that shown-request map (`requests`, id -> update stamp) beside the cursor. Untrusted values that ride the environment (a review comment's file path) are newline-stripped and capped before any `GITHUB_ENV`/`GITHUB_OUTPUT` write. Review turns clear the agent's stale PENDING reviews before submitting; review footers are verified/repaired after review turns across every API page. Foreign-repo work stays in `bot-reply-guest.yml`

**Guest Bot Reply:**
- Location: `.github/workflows/bot-reply-guest.yml`
- Triggers: dispatch only (the Mention Poller's gauntlet; manual); never `pull_request*`, and an explicit never-matching `push` trigger suppresses phantom runs
- Responsibilities: The guest lane — agent sessions in **foreign** repositories, natively guest so no home-mode conditional can leak. It assembles from `/tmp` trusted artifacts staged **before** the foreign checkout replaces the workspace (assembler, scrub, kit, reactions, share filter, `bot-config.sh`), carries its own `security-brief-guest.md` and `bot-reply-guest` manifest (the `mission-guest` monolith plus the universal parts), runs the review kit with `KIT_REPO="$TARGET_REPO"`, points `gh`/`GH_REPO` at the summoned repo, checks out the foreign tree at an API-recorded SHA (PR head, else default-branch HEAD — never a moving ref; a fetch failure is loud), and runs the scrub `--foreign` (nothing abroad is auto-load-trusted; the removal count feeds `SCRUB_REMOVALS_SUMMARY`). The `threadType` input selects `issue` (default), `discussion`, or `discussion-new`; every signal is re-fetched and re-verified from the foreign repo's APIs — the poller's decision is never trusted on its own

**Compliance Check / Compliance Gate:**
- Location: `.github/workflows/compliance-check.yml`, `.github/workflows/compliance-gate.yml`
- Triggers: dispatch (routed `/mirrobot-check`) / `pull_request_target` PR events (the workflow file always executes from the base branch; fork PRs run immediately — no maintainer-approval hostage window, no fork skip)
- Responsibilities: End-of-life merge audit + status posting; the gate is the redundant second poster of the pending status, status insurance against API outages. Stateful per PR: the newest `state-compliance-pr-<n>-*` family archive is imported with the workflow envelope (`SESSION_STATE_KEY`) and the root session continues with a delta computed against the cursor the archive carries (new, edited and deleted comments and reviews, metadata, commits or an explicit rewritten-branch notice, whitelisted timeline events); a missing or unusable archive starts fresh, a run that lost an existing archive says so in its summary, archives are kept 30 days, and an upload that continues the same session prunes the thread's superseded ones unless `SESSION_STATE_KEEP_HISTORY=true` (a failed upload or a fresh fallback prunes nothing). The system channel (security brief + rule parts, `assemble-prompt.sh --system`) is written to `/tmp/mirrobot/standing-orders.md` and added to opencode `instructions` before boot, so rules survive compaction; the user channel (`--user`) carries the turn's data and is mirrored to `/tmp/mirrobot-context/turn.md`, a read-only backup the agent consults only if its context appears lost. Verification is a **separate job** (`compliance-verify`) on a fresh runner from the default branch: it receives the identity array, run start and head SHA as job outputs captured before the agent ran, selects the tagged report created after that start, checks the footer markers and exception provenance (`post/verify-exceptions.sh`), repairs a broken marker, and on any failure demotes the `compliance-check` status and fails the job. An Accepted exception needs a waiver comment on this PR, authored by an exact roster member who is not the agent, naming the same finding id the ruling accepts; one comment may be cited once.

**Mention Poller:**
- Location: `.github/workflows/mention-poller.yml`
- Triggers: `repository_dispatch` from the mention-worker, manual `workflow_dispatch` (on-demand poll), documented opt-in schedule
- Responsibilities: Runs the `handle-mentions.sh` gauntlet on relayed/polled notifications (issues/PRs and foreign Discussions) and dispatches `bot-reply-guest.yml` for validated summons; single writer of notification read-state

**Agent Bootstrap:**
- Location: `.github/workflows/agent-bootstrap.yml`
- Triggers: `workflow_dispatch` (write access) only
- Responsibilities: One-time setup, seeds every variable with safe defaults/templates (never overwrites), including the identity/trigger defaults derived from the repo's own bot identity and the built-in noise-filter pattern list (an empty array would disable filtering, so bootstrap seeds the real list instead); seeds the label palette from `.github/labels.txt` on the default branch, read through the API (create-if-missing; a live label that differs in color or description is reported and never overwritten; no file = labeling off); prints the secrets checklist and the palette's label table into the run summary; state-silent (logs can never reveal which variables or secrets exist)

**Scrub Fixture Suite:**
- Location: `.github/workflows/scrub-fixtures.yml`
- Triggers: any `.github/` change
- Responsibilities: The batteries, ~470 row-folded assertions (`scrub-fixtures.sh`: behavior families report by family and print every failing row), ~75 prompt structural checks (`prompt-rule-fixtures.sh`, machine contracts only), strict YAML validation; local speed flags (`--only`/`--quick`/`--parallel`/`--list`/`--timing`) and the `.fixture-cache/` template cache keep dev loops fast. Full battery runs at batch end and in CI, not per edit

**Excerpts Refresh:**
- Location: `.github/workflows/excerpts-refresh.yml`
- Triggers: weekly schedule + manual dispatch (default branch only; no PR triggers)
- Responsibilities: Rebuilds the informational landing page's card pool — `.github/scripts/harvest-excerpts.sh` collects the agent's own posts across the home repos (search + GraphQL, read-only), drops hidden content, applies a quality gate, and writes the capped newest-first pool `docs/excerpts.json`; then deploys `docs/` to GitHub Pages as a workflow artifact, so the regenerated pool never needs a push to `main` (the repo's branch rules stay untouched); zero secrets (`GITHUB_TOKEN` only). Repo-local page tooling, not part of the agent's trust boundary

## Error Handling

**Strategy:** Fail closed, and make every decision auditable.

- **Fail-closed machinery:** the prompt assembler exits 1 naming the missing part (a silently short prompt must never reach an agent); the scrub removes everything when `main` cannot be established; missing tokens fail fast with a clear error, never a silent fallback
- **Fail-open only where denial is the danger:** the mention-worker pre-filter is deny-only and fails open (any uncertainty relays anyway), because the in-repo gauntlet is the authority and re-verifies everything
- **Redundancy over hope:** the compliance pending status is posted by two independent paths; the gate fails with a red job rather than letting a transient API outage make a PR look mergeable
- **Isolated dispatches:** one failing router target does not silently kill the remaining routes for compound comments, warn, record, keep routing, then fail the run if any dispatch failed
- **Platform-bug workarounds are explicit:** phantom push runs on dispatch-only workflows are suppressed with a never-matching push trigger + runtime input validation; `secrets`-in-`if` limitations are worked around via a derived job-env boolean
- **Graceful degradation with visible signals:** a missing trust branch (no `dev`) degrades to main-only scrubbing; roster API failure emits an explicit "unavailable" line plus a step-summary note instead of a fabricated roster; bootstrap without a usable bot token degrades to copy-paste instructions in the summary

## Cross-Cutting Concerns

**Secrets & masking:** Credential leaves inside `OPENCODE_CONFIG_JSON` (provider keys, MCP headers, credential-bearing URLs) — plus opencode's own `auth.json` (oauth refresh/access tokens, provider `key` entries) whenever it exists — are each `::add-mask::`ed at boot by bot-setup; the config is written `chmod 600` outside the workspace, and (together with the staged OpenShare bundle and its config) deleted seconds after opencode boots (once-at-boot semantics; `opencode-cleanup.sh` provides the waiter/now cleanup with an `if: always()` guarantee). Git auth never materializes a credential: bot-setup installs gh's credential helper (reads `GH_TOKEN` from the session environment on demand) and token-bearing fetches ride an in-process extraheader, so nothing credential-shaped lands in a URL, a config value, or printed output (never `.git/config`); `persist-credentials: false` on every token-bearing checkout.

**No untrusted interpolation:** Untrusted text reaches shells only as environment variables; a pinned CI audit proves it. Dispatch inputs never carry requester content; targets re-fetch from the API by id.

**OpenShare session sharing (live + passive):** bot-setup fetches the released OpenShare plugin bundle from the OpenShare repo (ref overridable via the `OPENSHARE_BUNDLE_URL` variable — dev while ahead of released master; sha256 logged), stages it under `~/.mirrobot-plugins/` with the `OPENSHARE_CONFIG_JSON` secret adjacent (config-as-secret lifecycle: deleted after boot like the opencode config; credential leaves add-masked), and registers it in the plugin array — a **scoped** CI token (reaches only its own shares) is the recommended credential, with `authLogin`/`authPassword` gating every share and `meta` labels (repo/run/lane) interpolated from runner env into the worker's admin listing. Session steps carry `OPENSHARE_URL_FILE`/`OPENSHARE_SPOOL_DIR` under runner temp; URLs never reach public logs (machine-readable JSON urlFile lines: `{id,url,status,gated}`); the post-run step warns loudly on `gated:false` when read auth is configured, and the plugin itself alarms on an ack mismatch. Every run also produces the passive archive (`OPENSHARE_PASSIVE=false` opts out): `export-session.py` resolves the newest ROOT session and its real family (Magic Context hidden children are filtered by title), `opencode export`s each member, strips per-environment session fields (permission, workspace, revert, share, cost, tokens), and seals `{meta, sessions}` -> xz -> MRB3 (one payload, two envelopes: operator RSA + `SESSION_STATE_KEY`) -> `state-<lane>-<thread>-<runid>-<attempt>.enc` (30 days; after a successful upload that continues the same session, the thread's superseded archives are pruned unless `SESSION_STATE_KEEP_HISTORY=true`; a failed upload or a fresh fallback deletes nothing) plus a sealed meta blob in the run summary. A snapshot artifact is built separately and only when policy says so (`OPENSHARE_SNAPSHOT=auto` stores one only when there is no live share; `always`; `never`), kept 7 days, and sealed for the operator; the decryptor fetches it on demand. A failed export records its reason and the summary step prints it, so the summary can never degrade to silence. A runner dying mid-session cannot leave a stuck-live share: the worker finalizes silent lives to `interrupted`. Removing the secret = pure offline mode (plugin dormant, artifacts continue).

**Share-link hygiene:** Share URLs and read-auth credentials never reach public output (the plugin writes URLs to a runner-temp file; only the encrypted meta blob carries them); the opencode model-header line is stripped from the output stream and the model token masked; a shape-based redaction layer catches credential-shaped content no registered mask anticipated (GitHub token families, provider key prefixes such as `cr_`/`sk-`/`xai-`, JSON key/value credential pairs) and replaces it with `[REDACTED]` before it can reach the public log (share content is the session itself; the read-auth gate and the artifact encryption, not filtering, protect it); only the admin-side private key (`decrypt_share_link.py`, key never leaves the admin machine) recovers them.

**Auditability:** The router's step summary is the dispatch decision record; agent usage surfaces as a bare `opencode stats` report in the run summary (model stats stay hidden); reactions follow a mechanical workflow-owned lifecycle (`react.sh`) distinct from the agent's discretionary reactions.

**Documentation doctrine:** Deep documentation lives in `docs/` (`docs/design.md` is the principles and update doctrine; `docs/workflows/` has one page per workflow); the README stays the overview; `ARCHITECTURE.md` + `STRUCTURE.md` at the root mirror the current code state (layers, entry points, file inventory). Platform changes land on `main`; integration-branch sync rules for the two base-branch workflows are documented in the design doc.
