# Codebase Structure

*What the code is*: the file inventory and where things live. The *why* (principles, doctrine, reasoning) lives in [`docs/design.md`](docs/design.md).

## Directory Layout

```
[project-root]/
├── .github/                    # The platform: workflows, actions, scripts, prompts
│   ├── actions/                # Composite actions (shared setup steps)
│   │   ├── bot-setup/          # Identity mint + config layering + content packs + deps
│   │   └── requester-context/  # Factual trust-line output for the security brief
│   ├── ISSUE_TEMPLATE/         # Issue forms (bug/feature/support) feeding the triage agent
│   ├── prompts/                # Agent behavior, as composable prose
│   │   ├── parts/              # 38 instruction parts (the prose)
│   │   ├── manifests/          # 13 mode manifests (the assembly order)
│   │   ├── skills/             # On-demand prompt skills (one body, inline or installed per lane)
│   │   ├── appends/            # Conditional fragments (self-review tone, appended only when applicable)
│   │   ├── security-brief.md   # Read first in every home agent session
│   │   └── security-brief-guest.md  # Read first in every guest session
│   ├── labels.txt              # The label palette: ONE source for seeding and for the prompt's label block
│   ├── scripts/                # Bash scripts, the post/ posting toolkit, and Python helpers
│   ├── workflows/              # 12 GitHub Actions workflows
│   └── pull_request_template.md  # PR form: gain/purpose + Closes # + redaction hint
├── ARCHITECTURE.md             # Code-state mirror: layers, entry points, flows
├── STRUCTURE.md                # This file: the file inventory
├── docs/                       # Deep documentation (README stays the overview)
│   ├── index.html              # Informational landing page (GitHub Pages from /docs)
│   ├── excerpts.json           # Auto-harvested agent-post pool for the page's cards
│   ├── badge.svg / favicon.png / .nojekyll  # Page + Ask-Mirrobot badge assets
│   ├── design.md               # Principles: execution map, trust model, doctrine
│   ├── configuration.md        # Every variable and secret
│   ├── customization.md        # Forking, renaming, new modes
│   ├── getting-started.md      # First-contact guide
│   ├── security.md             # Threat model
│   ├── workflows/              # Workflow and lane pages + overview
│   └── plans/                  # Design plans
├── tools/                      # External Cloudflare Workers (deployed separately)
│   ├── mention-worker/         # Cross-repo mention relay (Durable Object alarm poll)
│   └── cron-probe/             # Cron-outage canary (delete when crons heal)
├── decrypt_share_link.py       # Share-link/archive decryptor TUI (run browser: live link from annotations, then MRB3 archive -> ./sessions; legacy MRB1; single-Enter paste; optional rich; token for private repos)
├── mrb3.py                     # MRB3 archive sealer, staged into session runs beside the exporter
├── minify_json_secret.py       # JSON → single-line secret string
├── "Opencode config schema.json"  # Schema reference for OPENCODE_CONFIG_JSON
```

Non-code directories: `.cortexkit/`, `__pycache__/` are tooling/local state; `.fixture-cache/` is the gitignored, machine-local battery template cache (newest keys kept, safe to delete).

## Directory Purposes

**`.github/workflows/`:**
- Purpose: Every entry point, dispatchers, stubs, and agent workflows (12 files)
- Contains: Workflow YAML with extensive security-model comment headers and editable `env:` knob blocks
- Key files: `agent-router.yml` (sole comment entrypoint), `thread-turn.yml` (the home general agent: one persistent session per issue/PR/discussion, triage + review + mentions + fixes + merge orders; the former PR Review, Bot Reply and Issue Analysis lanes are retired), `bot-reply-guest.yml` (the natively-guest foreign-repo lane, its own brief/manifest/checkout), `pr-review-trigger.yml` + `compliance-gate.yml` (the two zero-secret `pull_request_target` stubs), `review-comment-trigger.yml` + `review-comment-bridge.yml` (the zero-secret `pull_request_review_comment` signal for inline review-comment summons, plus its `workflow_run` bridge that finishes the dispatch when GitHub gives the signal a read-only token, i.e. fork PRs; GitHub runs the signal's file from a PR's merge commit, so it only delegates and the bridge re-fetches the comment from the API), `excerpts-refresh.yml` (landing-page pool harvest + Pages artifact deploy), `.github/compliance.toml` + `.github/compliance/*.md` (the audit standard: rule documents, scopes and prose; read from the default branch, never the PR)

**`.github/scripts/`:**
- Purpose: All shared logic, callable from any workflow or the agent's own tooling
- Contains: Bash scripts, each with a strict contract header (env in/out, files written, exit semantics)
- Key files: `bot-config.sh` (identity + trigger resolution, the single "who am I / what summons me" source, exports `BOT_IDENTITY_LIST` / `BOT_IDENTITY_PRIMARY` for prompt prose), `assemble-prompt.sh` (fail-closed parts assembler; installs the skills a manifest declares, only on request (`SKILLS_INSTALL=1`) and into the standard global config dir), `post/` (the posting toolkit: `post-review`, `post-inline`, `post-inline-reply`, `post-comment`, `edit-comment` (conversation comment, `--review-comment`, `--discussion` by node id), `post-discussion`, `edit-labels`, `set-status`, `post-compliance`, `create-pr`, `create-issue`, `artifact-footer` on `_lib.sh`; owns the identity tags, signatures and coverage markers, and validates inline anchors against the diff), `render-labels.sh` (joins the repository's live labels with the `labels.txt` classes and exports the prompt's `LABEL_PALETTE`; the agent never lists or invents labels), `run-summary.sh` (the one run-summary renderer: facts from `summary.json`, live state without the URL, cumulative and per-turn token/cost totals, collapsed encrypted meta and run-details blocks, an open failure block, Markdown to stdout), `scrub-workspace.sh` (split-trust scrub), `route-comment.sh` (shared routing decision, comments and discussions alike), `handle-mentions.sh` (the guest gauntlet, sole authority for cross-repo mentions: issues/PRs plus foreign Discussions via a GraphQL subject branch and inline review comments via `/pulls/comments/{id}`; the latter are answered by the guest lane, while the platform repo stays denied here and its inline mentions go through the review-comment stub; enforces the `GUEST_REPO_RULES` ordered `glob:deny|allow` repo filter, parity with the worker prefilter), `generate-review-kit.sh` (review context for any PR, `KIT_REPO`-aware for foreign-repo runs; its rebase ladder and `REBASE_CONTEXT` drive the review type, and `compliance-check.yml` implements the same fallback for its own marker), `minimized-nodes.sh` (single source of hidden/minimized review + comment node ids; fail-closed, `QUERY_REPO`-aware for guest PRs), `fetch-pr-discussion.sh` (three-block context, `CONTEXT_LIMITS_JSON` budgeting, fill-loop slots that count content shown, `body-chars` per-body clips defaulting to 4000, chronological rendering, addressable `[id N]` conversation lines), `fetch-roster.sh`, `react.sh` (reaction lifecycle: REST for issues/comments, GraphQL mutations for discussion nodes), `share-filter.sh` (stream log hygiene: model-header masking, boot sentinel, shape-based credential redaction), `session-state.py` (downloads the newest `state-<lane>-<thread>-*` archive, opens the workflow envelope with `SESSION_STATE_KEY`, imports the root and its real family, verifies the root, writes the id, the carried delta cursor and a found/restored status so a lost archive is warned about; archive-controlled ids are validated before they become paths; any failure means a fresh session), `thread_context.py` (the one delta engine for the thread lane and compliance: newest-window fetches located from the `Link` last page (truncation notes; deletions outside the window are never claimed), full thread on the first turn, delta plus every summon since the last turn afterwards, requests carry their comment ids and are skipped in the timeline, own posts and own commits/labels/events excluded except compliance reports (which compliance drops), AI reviewer summaries collapsed, review threads hidden when resolved or outdated (resolution never announced, outdated transitions one compact line, the called-in thread always shown), PR state in the cursor (base, draft, milestone, mergeStateStatus, Projects v2 snapshot, review threads) and issue hierarchy (full block on the first turn, relation changes after), labels/milestone/projects/pinning as actor events, compact one-line items; `--lane compliance` drops summons and the trigger comment; writes the next cursor and the full backup), `post/review-threads.sh` and `post/project-items.sh` (read-only GraphQL snapshots the engine consumes; review threads follow the cursor past 100, and Projects v2 resolves a PR number through `issueOrPullRequest`), `post/verify-exceptions.sh` (compliance exception provenance: exactly one Exceptions heading at any level, every Accepted ruling must cite a waiver comment on the audited PR and repository that the API confirms was written by an exact roster member (never the agent) and really contains the quote; each waiver names its finding id; the lane demotes the compliance-check status when verification fails), `prune-state-artifacts.sh` (deletes a thread's superseded state archives after upload unless `SESSION_STATE_KEEP_HISTORY=true`; slug-aware, best-effort; every lane gates it on a successful enveloped upload, the stateful lanes also on a resumed session), `split-diff.sh` (oversized diffs → navigable parts + index, never truncated), `harvest-excerpts.sh` (builds `docs/excerpts.json`, the landing page's quality-gated card pool), `opencode-cleanup.sh` (config/plugin delete-after-boot), plus the two CI batteries `scrub-fixtures.sh` and `prompt-rule-fixtures.sh`

**`.github/prompts/`:**
- Purpose: The agent's behavior and security doctrine as content, not code
- Contains: `parts/*.md` (one instruction block each; `mission-guest.md` is the guest monolith), `manifests/*.manifest` (ordered part and skill directives per mode), `skills/<name>/` (a shared body with the framing(s) its delivery uses), `appends/*.md` (conditional fragments the renderer adds only when they apply), the top-level `security-brief.md` (home) and `security-brief-guest.md` (guest lane)
- Key files: prompt prose is never pinned; `prompt-rule-fixtures.sh` checks machine contracts only (assembly render, placeholder-vs-renderer completeness, skill install and fail-closed behavior, workflow marker couplings); `security-brief.md` is read first in every home session, `security-brief-guest.md` in every guest session

**`.github/actions/`:**
- Purpose: Composite actions shared across workflows
- Contains: `bot-setup/action.yml` (identity mint, model/config layering — model from `OPENCODE_MODEL` or the config secret's own `model` field, one of the two required; `AGENT_MODELS_JSON` resolution; credential-leaf masking (config leaves plus opencode's own `auth.json`) and credential-helper git auth (no token in any URL or config value); an effective-verdict permission drift check that warns with a count only, never rule names; `install-packs.py` (content packs: fetch, background extension start, install, config-fragment merge, upstream skill fetch, boot report that logs plugin errors and skill names only, runs only on a cold cache and beside the extensions); a plugin-SDK cache (both directories plus the cache lock/version files and model catalog, keyed by opencode version) and a config-plugin package cache (`~/.cache/opencode/packages`, keyed by the opencode version plus the final sorted plugin list, saved after the boot that installs it); `permission-check.py` (the corpus: ordinary commands unblocked, deny vectors denied)) with `permissions.example.json` (the recommended profile: an ordered `bash` denylist plus `read`/`edit`/`write` denies); `requester-context/action.yml` (association + roster line, secrets-free)

**`tools/`:**
- Purpose: Cloudflare Workers deployed outside GitHub, each self-contained with its own README and `wrangler.toml`
- Key files: `mention-worker/worker.js` (conditional-request notification polling, deny-only fail-open pre-filter, `repository_dispatch` relay), `cron-probe/worker.js` (a canary for the cron-trigger outage, delete when it starts firing)
- Removed: `share-plugin/`, `share-worker/`, `share-viewer/` — OpenShare now lives in its own repo (`Mirrowel/OpenShare`, local clone `C:\Projects\OC Plugins\openshare`); the agent fetches the released plugin bundle at boot (bot-setup; ref overridable via the OPENSHARE_BUNDLE_URL variable, snapshot tools fetched from the same ref at export time) and never vendors share code again

**`docs/`:**
- Purpose: The deep documentation: `getting-started.md`, `design.md` (principles, execution map, split-trust model, update doctrine), `configuration.md`, `customization.md`, `security.md`, `workflows/*.md` — plus the static landing page `index.html` (deployed to GitHub Pages by `excerpts-refresh.yml`, cards fed by `excerpts.json`)

## Key File Locations

**Entry Points:** `.github/workflows/*.yml`, all 12 workflows; GitHub events and dispatches start here. The comment path always enters via `agent-router.yml`; cross-repo mentions enter via `mention-poller.yml` → `bot-reply-guest.yml`.
**Core Logic:** `.github/scripts/*.sh` (identity/triggers, routing, scrubbing, context assembly, prompt assembly, verification, excerpt harvesting), `.github/actions/bot-setup/action.yml` token minting and config lifecycle, and root `mrb3.py` (archive sealer staged into session runs).
**Configuration:** Secrets and variables live in GitHub (not in the repo); behavior knobs are variables (`AGENT_PAUSED`, `AGENT_PAUSED_PARTS_JSON`, `BOT_IDENTITIES`, `BOT_TRIGGERS`, `CONTEXT_LIMITS_JSON`, `AGENT_MODELS_JSON`, `OPEN_TRIGGERING`, `GUEST_REPO_RULES`, `FOREIGN_MENTIONS_USERS`, `CONTENT_PACKS`, `OPENSHARE_BUNDLE_URL`, `OPENSHARE_PASSIVE`, roster/filter lists, see `docs/configuration.md`). The committed config surface is `.github/actions/bot-setup/permissions.example.json` (full-config template), `.github/plugins/openshare.ci.EXAMPLE.json` (OpenShare live-sharing template; the filled copy is gitignored), and per-workflow `env:` knob blocks (e.g. `MAINTAINED_BASE_BRANCHES` in `thread-turn.yml`, `DIFF_SPLIT_BYTES` diff split threshold), and `.github/compliance.toml` with `.github/compliance/*.md` for the audit standard. 
**Tests:** `.github/scripts/scrub-fixtures.sh` (~586 assertions reported as behavior families: the scrub, roster transforms, router decision matrix, mention/discussion pipelines, lane matrices for workflow contracts, the run-summary renderer and router run links, credential-shape redaction, the unified taint matrix, the content-pack installer and its pack-primary exclusion precedence, the opencode caches (SDK plus config-plugin packages) and boot-report contracts, the posting toolkit's footers and diff-validated anchors, the merge endpoint's compliance dispatch and bounded wait, and the permission corpus plus the bash/read/edit/write deny matrices; a family prints every failing row with its lane or vector) and `.github/scripts/prompt-rule-fixtures.sh` (~67 machine-contract checks: assembly render, placeholder-vs-renderer completeness, skill install and gating, workflow marker couplings, manifest membership), wired to CI via `.github/workflows/scrub-fixtures.yml`; a failing suite after an edit means the suite disagrees with the change — update the check or the behavior, never silently delete the check.

## Naming Conventions

**Files:** `kebab-case` everywhere, with type-signaling extensions: workflows are named for their function (`thread-turn.yml`, `compliance-check.yml`), scripts end in `.sh`, prompt parts are bare `.md` nouns (`severity.md`, `error-handling.md`), manifests carry `.manifest` and mirror their mode name (`thread-system.manifest` ↔ mode `thread-system`).
**Directories:** `kebab-case` (`bot-setup`, `mention-worker`); `.github` subdirectories are fixed by convention (`workflows/`, `actions/`, `scripts/`, `prompts/`).

## Where to Add New Code

**New agent behavior:** `.github/prompts/parts/<new-part>.md`, then reference it from the relevant `.github/prompts/manifests/*.manifest` files; a part edit propagates to every mode that lists it. Text a lane needs only *sometimes* belongs in `.github/prompts/skills/<name>/` (one `body.md`, a framing per delivery) and is referenced as `skill:<name>`; text a lane *always* needs stays a part. Prompt prose is never pinned: run `bash .github/scripts/prompt-rule-fixtures.sh` (assembly, placeholder-vs-renderer, skill install and gating, marker couplings) and `bash .github/scripts/assemble-prompt.sh --verify` before committing.
**New skill:** create `.github/prompts/skills/<dir>/` with `meta.yml`, `framing-skill.md`, `body.md` (add `framing-inline.md` only when the skill is declared `inline:`), and declare `skill:<dir>` (or `inline:<dir>` where the need is constant). Keep `${VAR}` placeholders inside the renderer's list; the assembler renders with `SKILLS_ENVSUBST` and fails closed on a leftover placeholder.
**New agent mode:** create a `.github/prompts/manifests/<mode>.manifest` ordering existing (and new) parts; map the mode to its renderer's envsubst list in `prompt-rule-fixtures.sh` (`mode_list` — an unmapped mode fails the battery loudly). Verify with `bash .github/scripts/assemble-prompt.sh --list`.
**New shared script:** `.github/scripts/<kebab-name>.sh`, start from an existing script's contract header (env in/out, files, exit semantics); never interpolate untrusted text into the shell except via `env:`.
**New workflow:** `.github/workflows/<name>.yml`; dispatch-only agent workflows must declare the phantom-suppressing never-matching `push` trigger and runtime input validation (see `thread-turn.yml`); anything `pull_request`-triggered must stay zero-secret with no checkout. Never add `pull_request*` triggers to agent workflows. For sessions that run in **foreign** repositories, model the lane on `bot-reply-guest.yml`: natively guest (no home conditionals), its own security brief + manifest, `KIT_REPO` for the kit, a foreign checkout pinned to an API-recorded SHA, and the scrub in `--foreign` mode.
**New composite action:** `.github/actions/<action-name>/action.yml`; keep it secrets-free if it can ever run on a base branch.
**New external worker:** `tools/<worker-name>/` with `worker.js` + `wrangler.toml` + README; follow the mention-worker pattern: pre-filters are deny-only and fail-open, and never hold authority (re-verify every relayed field in-repo).
**New landing-page content:** `docs/index.html` plus static assets; `excerpts-refresh.yml` deploys `docs/` to GitHub Pages as a workflow artifact, so the regenerated excerpt pool rides the deploy (never a push to `main`); tune the harvest via the `EXCERPT_*` knob block in the workflow.
**New fixtures/tests:** extend `.github/scripts/scrub-fixtures.sh` (scrub/roster/permissions, cross-repo workflow contracts) or `.github/scripts/prompt-rule-fixtures.sh` (machine contracts: structure, behavior, coupling — never prose pins); the CI battery picks them up automatically. Use `--only`/`--quick`/`--parallel` for local speed; `FIXTURES_REBUILD=1` forces a fresh `.fixture-cache/` template snapshot.
**Local admin tooling:** repository root as Python (`*.py`), used by humans only; CI must not depend on these root admin scripts (`mrb3.py` is the exception: the session lanes stage it).
