# Customization

Everything that's *yours* (behavior prose, watch-lists, permissions, identities, trigger words) and how to change each without breaking the machinery around it.

## Prompts

All agent behavior prose lives under `.github/prompts/`: the shared and per-mode `parts/`, the two security briefs, the on-demand skills, and the appends. The workflows carry data and mechanics, not prompt prose. A **manifest** (`.github/prompts/manifests/<mode>.manifest`) is an ordered list of directives; its plain part lines are concatenated in order, then `envsubst`ed with the run's context variables. A `user:` prefix places a part in the per-turn channel only. The stateful lanes split the result: `--system` renders the rule side into the standing orders, and `--user` renders the per-turn data into the user message.

```
security-brief.md                  ← the home brief; every home lane starts here
security-brief-guest.md            ← the guest brief; the foreign lane starts here
parts/on-topic-guardrail.md        ← off-topic deflection
parts/severity.md                  ← the critical/major/minor/info severity ladder
parts/mission-agent.md             ← the generalist's task catalog
parts/operating-model.md           ← statefulness, workspace reset, keep folder, channels
manifests/thread-system.manifest   ← the standing orders every home turn receives
manifests/thread-turn.manifest     ← the per-turn message (thread identity)
manifests/agentlib-review.manifest ← the review pack the agent loads on demand
```

The guest lane and the on-demand instruction sets render their whole manifest; the thread lane and compliance use `--system` and `--user`. The home and guest lanes prepend their security brief (`security-brief.md` at home, `security-brief-guest.md` abroad) to the assembled prompt; the briefs are not manifest entries. The assembler is fail-closed (a manifest naming a missing part kills the run), installs the skills a manifest declares, and `--verify` reports missing parts or skills, orphan parts and skills, and duplicate headings.

The 13 manifests and what each one assembles:

| Manifest | Assembled for | Render |
|---|---|---|
| `thread-system` | the standing orders every home thread turn receives | `--system` |
| `thread-turn` | the per-turn thread identity | `--user` |
| `agentlib-review` | the review kit's instruction pack, loaded on demand | whole |
| `agentlib-investigate` | the investigation instruction set | whole |
| `agentlib-contribute` | the code contribution instruction set | whole |
| `agentlib-cross-repo` | the cross-repository assistance instruction set | whole |
| `agentlib-manage` | issue triage and repository management | whole |
| `agentlib-merge` | the maintainer-ordered merge endpoint | whole |
| `review-memory-instructions` | the previous-review memory block the review kit prepends | whole |
| `compliance-first` | a first compliance audit | `--system` and `--user` |
| `compliance-followup` | a follow-up compliance audit | `--system` and `--user` |
| `compliance-delta` | a resumed compliance turn carrying the change delta | `--system` and `--user` |
| `bot-reply-guest` | the whole guest lane | whole |

`whole` means the full manifest in order; `--system` and `--user` are the split channels described above.

The 38 parts group by job:

| Group | Parts | Role |
|---|---|---|
| Shared rules | `identity`, `voice`, `communication`, `posting`, `tool-restrictions`, `error-handling`, `working-style`, `on-topic-guardrail`, `scope-of-action`, `severity` | Who the agent is, how it writes, where it may act, and the severity ladder |
| Thread data | `thread-identity`, `thread-context`, `trigger-message`, `events-since-last-run`, `previous-reviews`, `agent-review-history`, `context-backup` | The per-turn facts: the thread, the request, what changed, and the memory of earlier reviews |
| Thread missions | `mission-agent`, `operating-model`, `mission-guest` | The generalist's task catalog, the operating model, and the guest mission |
| Review | `mission-review`, `protocol-review`, `review-verdicts`, `review-submission` | The review mission, its protocol, verdict levels and submission flow |
| Instruction sets | `agentlib-investigate`, `agentlib-contribute`, `agentlib-manage`, `agentlib-cross-repo`, `agentlib-merge`, `mission-analyst` | The on-demand `/tmp/instructions/` packs for investigation, contribution, management, cross-repo work and merging |
| Compliance | `mission-compliance`, `compliance-facts`, `compliance-rules`, `compliance-context`, `compliance-delta-context`, `compliance-history`, `protocol-compliance-first`, `protocol-compliance-followup` | The compliance mission, the rendered rules, the facts and context, and the first and follow-up protocols |

### Skills: content a run needs sometimes

Some guidance belongs in a lane only when a particular moment comes up (an opinion ask that needs the judgment doctrine, a Discussion thread). That text lives as a **skill** under `.github/prompts/skills/<name>/`, installed for that run; opencode lists it with its description, and the agent loads it when the moment matches:

| File | Role |
|---|---|
| `meta.yml` | `name` (the installed skill name, e.g. `mirrobot-labels`) and a one-line `description` (the routing text the model sees) |
| `framing-inline.md` | the duty preamble, used where the manifest injects the body always (only needed for `inline:` delivery) |
| `framing-skill.md` | the "load this when..." preamble, used in the installed `SKILL.md` |
| `body.md` | the shared content; one body, so the two deliveries cannot drift |

The five skills, their installed names, and where each is delivered:

| Skill | Installed as | Used for | Delivery |
|---|---|---|---|
| `labels` | `mirrobot-labels` | Grades, conclusions and the live label palette | `inline:` in `agentlib-review` and `agentlib-manage`; installed by `thread-system` |
| `discussions` | `mirrobot-discussions` | Discussion replies, edits and nested threads | installed by `thread-system` and `bot-reply-guest` |
| `hierarchy` | `mirrobot-hierarchy` | Reading and writing issue structure | installed by `thread-system` |
| `opinion` | `mirrobot-opinion` | Quality asks that are not reviews | installed by `thread-system` and `bot-reply-guest` |
| `reactions` | `mirrobot-reactions` | Comment and discussion reactions | installed by `thread-system` and `bot-reply-guest` |

A manifest declares `inline:<dir>` (inject the framing + body at that position, no install) or `skill:<dir>` (install the skill under its `meta.yml` name in opencode's skills home; installation happens only when the lane sets `SKILLS_INSTALL=1`, so a bare local assembly touches nothing), with `!` on `skill:` marking it required for the load report. The installed frontmatter description is the skill's trigger; opencode lists it in the system prompt itself, so no routing block is injected. `SKILL_INSTALL_SKIP` (a comma list) drops a skill for a run, for example the Discussion skill outside Discussion threads.

The rule of thumb: **always** needed in that lane goes in the parts; **sometimes** needed becomes a skill; **never** needed is deleted. Do not move always-needed text behind a skill just to shrink the prompt.

### What to edit

| You want to change | Edit |
|---|---|
| Review judgment, thresholds, verdict wording | `parts/mission-review.md` + the `protocol-*` parts |
| The agent's personality in conversations | `parts/mission-agent.md`, `parts/communication.md` |
| Compliance audit procedure | `parts/mission-compliance.md` + the `protocol-compliance-*` parts |
| Compliance rule documents | `.github/compliance.toml` + `.github/compliance/*.md` |
| Security posture / refusals | `.github/prompts/security-brief.md` and `.github/prompts/security-brief-guest.md` (carefully, they are read first, every session) |
| Severity ladder wording | `parts/severity.md` |
| Review and compliance footer markers (identity tag, AI signature, reviewed or checked SHA) | `.github/scripts/post/_lib.sh` (the canonical definitions; the posting scripts and `artifact-footer.sh` use them, and the workflows verify the result) |
| Posting mechanics (comments, reviews, inline replies, labels, status) | `.github/scripts/post/*.sh` (the prompts call these; markers come from `_lib.sh`) |
| Grades, conclusions and how labels are applied | `skills/labels/body.md` (one body, delivered inline or as a skill) |
| Discussion reply mechanics | `skills/discussions/body.md` |
| Opinion mode (quality asks that are not reviews) | `skills/opinion/body.md` (the `mirrobot-opinion` skill) |
| Reactions | `skills/reactions/body.md` (the `mirrobot-reactions` skill) |
| Issue hierarchy (sub-issues, blocked-by) | `skills/hierarchy/body.md` (the `mirrobot-hierarchy` skill; the scripts own the GraphQL) |
| Self-review tone | `appends/self-review-tone.md` (appended only when the PR author is one of the agent's identities) |

### Rules of the road

- **Shared parts are shared byte-for-byte.** If two modes need different rules, that's *two parts*, not one part with mode-dependent prose. This is what keeps duplicated guidance from drifting apart.
- **Prompt prose is never pinned.** Edit any part's wording, rules, or formats freely. CI checks machine contracts only. After editing parts or skills, run `bash .github/scripts/prompt-rule-fixtures.sh` (Windows: Git Bash or WSL): it verifies your parts still assemble, every `${VAR}` placeholder you use is in the renderer's envsubst list, every skill resolves and installs, and any workflow marker coupling still holds. A failure there means a mechanical break (an unlisted placeholder reaches the agent as a literal `${X}`), not a wording complaint.
- **Render any mode's full prompt yourself** (`bash .github/scripts/assemble-prompt.sh <mode>`) to read exactly what the agent will read. A bare render touches nothing; add `SKILLS_INSTALL=1` to install the mode's skills into `~/.config/opencode/skills` (set `SKILLS_DIR=/tmp/skills-preview` to redirect them).
- Envsubst variables are per-mode whitelists in the workflow (`VARS='...'`), a new `$SOMETHING` in a part or a skill needs the variable added to the mode's list (the assembler also renders skills with `SKILLS_ENVSUBST`), or it ships literally.

## The compliance rule documents

`.github/compliance.toml` is the audit standard: a list of documents, each with a name, a markdown file anywhere in the repository, and an optional `apply_to` list of globs. A document without a scope always applies; a document whose scope matches a changed file applies.

```toml
[[document]]
name = "Auth surface"
apply_to = ["src/auth/**", "middleware/auth*.py"]
path = "docs/compliance/auth.md"
```

`docs/compliance/auth.md` holds the instructions in prose: what to verify when auth code changes, which companion files must move with it, what a good change looks like. Write it like a brief for a new maintainer. A short rule can use `instructions = """..."""` instead of `path`.

The stock configuration names four documents: `.github/compliance/agent-platform.md` (changed workflows or actions), `.github/compliance/prompts-and-scripts.md` (changed prompts or scripts), `.github/compliance/documentation.md` (changed `README.md` or `docs/` files), and `.github/compliance/repository-practices.md` (always applies).

The config and its documents are read from the default branch, never the PR, so a PR cannot rewrite the rules it is judged by; an edit to either is reported as a finding. The runner validates the config and renders the documents with `.github/scripts/compliance-rules.py`; a missing, out-of-repository or oversized document fails the run before the session starts. There is no variable or env knob: edit the files and the next run uses them.

How a run behaves:

- **One report.** The audit posts exactly one comment, the report, through the posting toolkit; the `compliance-check` status links to it. It owns that status and no other.
- **Exceptions need an external waiver.** A request that arrives with the summon is an argument, not authority. The agent may accept it only when a trusted-roster member's own comment on the PR asks for it, and the report must cite that comment as `**Waiver:** @login <comment-url> "<exact quote>" (C-n)` under a matching `**Ruling:** **Accepted** - C-n`. The verifier checks the author, repository, PR, quoted text and finding id against the API. An accepted exception downgrades a finding to a warning; it never makes a blocked PR compliant.
- **A separate job verifies.** After the agent job, a `compliance-verify` job runs on a fresh runner from the default branch and parses the report plus every waiver. A failure demotes the `compliance-check` status to failure. The agent's job cannot verify its own report.

The lane reference is [Compliance Check](workflows/compliance-check.md).

## The label palette

`.github/labels.txt` is the single source for labels: what Agent Bootstrap seeds, and how the labels the agent may apply are grouped. One label per line:

```
severity: major|ff7518|severity|agent|Agent grade, how bad: wrong behavior with a workaround, or many users hit it
```

`name` is the exact GitHub label name; `color` is six hex digits without a leading `#`; `class` puts the label in a group (`kind`, `flag`, `severity`, `value`, `risk`, `ai`, `waiting`, `resolution`, and the maintainer groups `decision`, `contribution`, `automation`); `who` is `agent` or `maintainer` and must match the class (the maintainer's are exactly the last three groups); `description` is GitHub's, at most 100 characters and no `|` (it would split the line).

How it behaves:

- **Bootstrap** creates the labels that are missing and never overwrites a live one. A live label whose color or description differs from the file is named in a notice and left alone.
- **Each home thread turn** fetches the repository's live labels once and renders exactly those into the prompt, grouped by class. The agent applies only what exists and never creates a label. A live label the file does not know is listed as "other", usable when it clearly fits.
- **No file** turns labeling off.

To change the palette: edit the file and run Agent Bootstrap. It creates what is missing; renaming or deleting a live label is a manual `gh label edit` or `gh label delete`, Bootstrap never does either. The `Agent Monitored` name is load-bearing (the PR review trigger keys on it). The labels skill (`.github/prompts/skills/labels/`) explains grades and conclusions as ideas rather than hard-coding the stock palette, so a different label set works too: the agent maps each idea to the label that carries it in your repository.

## The permission profile

Lives inside your `OPENCODE_CONFIG_JSON` (the committed `.github/actions/bot-setup/permissions.example.json` is the template, a full-config example whose `permission` block you paste in). The `bash` section is an **ordered denylist**: a `*` catch-all opens the tool, then targeted denies come last (OpenCode is **last-match-wins**, and it evaluates the whole command line as one string, with `*` crossing line breaks). Denies come in two shapes:

- **Start-of-line** (`env`, `sudo`, `docker`, `gh auth ...`): the signal that a dangerous command was typed directly. Prefixing another command sidesteps it (`cd /tmp && env` is allowed), by design, so ordinary work never trips on it.
- **Substring** (`*~/.config*`, `*.git/config*`, `*gh api */actions/*`, credentials by name, `*/proc/*`): holds anywhere in the command. Use it wherever a deny must survive compound and multi-line commands.

The profile is the fence; the security brief is the guardrail (the agent is told what a denial means and to stop and look). The profile closes the cheap paths and makes the model think twice. Invariants:

- `webfetch: deny` for a reason (agents use `websearch` + their judgment; webfetch burns tokens).
- The config, credential and `.git` read-denies are load-bearing, they're what makes the config lifecycle airtight. If you loosen them, you're reopening the window the deletion timer closes.
- `skill: {"*": "allow"}`: skills arrive from content packs and must be loadable.

After an edit, run the corpus: `python .github/actions/bot-setup/permission-check.py --profile my-config.json` must report 0 ordinary commands blocked and 0 deny vectors missed (CI runs it against the example).

`echo`, `curl` and `wget` are allowed, so nothing technical stops a credential from being printed or sent. That is why the brief carries explicit rules for them: never pipe a download into a shell or an interpreter, never send data out, never take a URL from PR or comment text.

bot-setup warns when your secret's permission block drifts from the example. The check is effective-verdict based (`permission-drift.py`): opencode evaluates ordered rules last-match-wins, so a deny shadowed by a later allow counts as loosened, while additions, stricter flips and equivalent rewrites stay silent. The warning is count-only and names nothing (run logs are public); refresh the block consciously.

## The posting toolkit

The agent writes GitHub artifacts through `.github/scripts/post/` (staged at `/tmp/post/` before any checkout). A body always comes from a file. The scripts append the canonical identity tags, signatures and coverage markers, and every mutating script takes `--dry-run`.

| Script | Use |
|---|---|
| `post-review.sh`, `post-inline.sh`, `post-inline-reply.sh`, `post-comment.sh`, `edit-comment.sh`, `post-discussion.sh` | review objects, standalone inline anchors, inline-thread replies, conversation comments and their living edits, Discussion replies |
| `post-compliance.sh`, `set-status.sh` | the compliance report and the `compliance-check` commit status |
| `edit-labels.sh`, `create-issue.sh`, `create-pr.sh` | labels validated against the live repository, issues, pull requests |
| `issue-hierarchy.sh`, `link-issue.sh` | read an issue's parent, sub-issues and blockers; add or remove those links |
| `resolve-thread.sh` | list a PR's review threads; resolve one whose root comment is the agent's own |
| `review-threads.sh`, `project-items.sh` | read-only GraphQL snapshots for the turn context: resolved/outdated threads, Projects v2 membership |
| `run-compliance.sh`, `verify-exceptions.sh` | start and read the compliance check; the verify job's exception provenance check |
| `artifact-footer.sh` | the marker block for a hand-rolled post |

A new inline anchor is validated against the PR diff before the API sees it, and a failure names the nearest commentable line. A review of another PR needs that PR's kit or an explicit `--sha`, so it cannot post at the wrong commit. The marker definitions live in `_lib.sh`; the workflows and the verifiers grep for them, so change them only together with the workflows. Scripts are defaults, not a cage: a hand-rolled post takes its footer from `artifact-footer.sh`.

## Content packs: skills, plugins, extensions

The variable is [`CONTENT_PACKS`](configuration.md#content_packs). To add something to every repository's agent at once, put it in your pack repository and push. Nothing is committed into the repositories that use it.

| You want to add | Put this in the pack |
|---|---|
| A skill you wrote | `.agents/skills/<name>/SKILL.md` (frontmatter with `name` and `description`, then the instructions) |
| A skill from skills.sh | Run `npx skills add <owner>/<repo>` inside the pack. It writes the folder and records the upstream commit in `.agents/.skill-lock.json`. Commit the lock and gitignore the folder: the agent fetches it upstream at that commit and verifies the tree SHA |
| Your own edit of an upstream skill | Commit the folder. A committed copy always beats the fetch |
| A plugin | `plugins/<file>.js`. opencode loads it from its plugin directory, no config entry needed |
| An agent or a command | `agents/<name>.md` or `commands/<name>.md`; installed under `~/.config/opencode/agents` and `commands` |
| A CLI the skills call | `extensions/<tool>/install.sh`, fetched with the pack and run in the background at boot. It is not committed to the consuming repository |
| Extra opencode config | An `opencode.json` fragment at the pack root. It merges under the config secret; `permission` is refused at any depth |
| A skill kept out | `content-packs.exclude.txt` at the pack root: skill directory names, one per line |

The exclusion list is pack-primary: the installer combines the list from every fetched pack, and falls back to the consuming repository's `.github/content-packs.exclude.txt` only when no pack carries one (an empty pack list is authoritative). [Details](configuration.md#content_packs).

Keep private plugins in a separate private pack (an archive behind a link listed in the `CONTENT_PACKS_PRIVATE` secret, with `CONTENT_PACK_TOKEN` when the link needs authentication). [Two anonymous hosts were tested](configuration.md#tested-hosts-for-a-private-pack) and work without a token: pone.rs and qu.ax. Never put them in the public pack. A repository's own `.opencode/`, `.agents/skills/` and `AGENTS.md` still load natively and pass the same scrub: kept when their bytes match a state `main` or `dev` shipped at or after the merge-base, removed and flagged otherwise.

Known limit: substring permission rules are advisory whenever an *interpreter* is allowed. This deployment allows `python`/`python3` and `node` (the platform's home repos are Python); a determined session could construct forbidden strings inside a `python -c` one-liner. The interpreter is a deliberate per-repo tradeoff (see below); the profile closes the cheap paths; the security brief's refusal rules and the deny-is-a-signal doctrine carry the rest.

## Adapting the platform to your repo

The platform is configurable **and** universal, but it is not zero-edit for every repo: some surfaces are *repo adaptations* you make by editing committed code, not variables. That is just how it is: variables tune behavior; the surfaces below define what your repo *is*.

| Surface | File(s) you edit | What adapts |
|---|---|---|
| **Language toolchain** | `.github/actions/bot-setup/permissions.example.json` → your `OPENCODE_CONFIG_JSON` | The `bash` denies. The stock profile already allows Python, Node, npm, npx and the usual build tools. Add denies for what your repository must never run, keeping the catch-all and the targeted denies intact. |
| **Compliance rule documents** | `.github/compliance.toml` + its markdown files | What the final audit checks and which changed files put each rule in scope. |
| **Diff budgets** | `DIFF_SPLIT_BYTES` in `compliance-check.yml` (and `bot-reply-guest.yml`); the review kit uses the same 1 MB default | How large a diff gets before it is split into navigable parts. |
| **Scrub trust branches** | `AUTOLOAD_BRANCHES` in `scrub-workspace.sh` | Which branches vouch for auto-load content, `main dev` by default; the taint anchor is main-only. |
| **Maintained base branches** | `MAINTAINED_BASE_BRANCHES` env in `thread-turn.yml` and `compliance-check.yml` | Which PR targets count as "maintained" for trust-context wording. |
| **CI integration** | `scrub-fixtures.yml` paths filter | Which paths trigger the battery. |
| **Prompt voice** | `parts/*.md` | The agent's tone and procedures, per-repo flavor is expected; nothing in CI pins the wording. |

What you should **not** need to edit: the router mechanics, the scrub algorithm, the share filter, bot-setup's identity logic, the fixture suite (except checks that reference renamed stock identities). Per [What NOT to customize per-repo](#what-not-to-customize-per-repo), a per-repo fork of the security boundary rots.

## Renaming the agent

If "mirrobot" isn't your bot's name, it's **two variables and a short sweep**; the machinery derives itself:

1. **`BOT_IDENTITIES`** (who the agent *is*: `mybot, mybot[bot]`, i.e. your account login and, **only if you registered that app**, its full `[bot]` login; the twin is never assumed; see [configuration](configuration.md#bot_identities)). Loop guards, review attribution, and footer verification match this set case-insensitively. In account mode the login is also detected live from the token, so renames take effect immediately; the variable covers the rest and app-mode installs.
2. **`BOT_TRIGGERS`** (what *summons* it): raw stems like `mybot`; every stem derives `@mybot`, `/mybot-check` and the `_check` spelling automatically (see [configuration](configuration.md#bot_triggers)). Multiple stems are fine. The old `/stem-review` command is retired; a review is asked for in natural language.
3. **Prompt prose**: parts refer to the agent by name; a sweep of `mirrobot` → your name in `parts/` keeps the voice consistent.
4. **The worker** (if guest mode) needs nothing; it derives the account login from its own token.
5. **App-mode commit attribution**: `.github/actions/bot-setup/action.yml` sets the stock `Mirrobot-Agent[bot]` name and the `APP_ID+Mirrobot-Agent@users.noreply.github.com` email; change them in the same sweep. Account mode derives both from the account login and token ID.

That is the whole hard surface in account mode: Git attribution follows the account automatically. App mode keeps the stock attribution strings in bot-setup, as above. The battery pins reference `mirrobot-agent` as the stock fallback; if you're maintaining a fork of the platform itself, update the fallbacks in `bot-config.sh` and the fixture pins in the same commit.

**One nuance:** cross-repo guest summons key off the *identities* (the account is what gets mentioned abroad), not the trigger stems; after a rename, set `BOT_IDENTITIES` even if your triggers differ.

**Name vs identity, preserved everywhere:** a *name* is what people type (`@mirrobot` routes); an *identity* is a login the agent treats as itself. Bare `mirrobot` is a trigger word, never an identity; a user who registers that username is not the agent.

## Trigger words

All trigger words derive from the `BOT_TRIGGERS` variable (see [renaming](#renaming-the-agent) and [configuration](configuration.md#bot_triggers)); routing itself lives in one place, `.github/scripts/route-comment.sh`, which builds the match matrix from the stems. Trigger words count only outside fenced code, inline code and quoted lines, and `/stem-check` routes only on pull requests. The stub's label gate is the literal `Agent Monitored` in `pr-review-trigger.yml`. The mention matching is loose (substring); tighten it in `route-comment.sh` if you'd rather, at the cost of stricter typo tolerance.

## The informational page & badge

`docs/index.html` is a self-contained landing page, published to GitHub Pages from the `docs/` folder on the default branch by the Excerpts Refresh workflow (build type: workflow), and `docs/badge.svg` is the **Ask Mirrobot** badge with the bot avatar embedded. Fork-relevant pieces:

- **Live-activity strip**: two constants in the page script, `REPOS` (home repositories the strip watches) and `BOTS` (the identities whose activity counts; include both your account and `[bot]` app forms). The strip shows only bot-actor events; when a visitor arrives via a badge link carrying `?repo=owner/name`, it repoints at that repo instead.
- **Auto-cards ("field notes")**: the page deals up to eight random cards from `excerpts.json`, drawn **only from items newer than the harvest's recency window** (`days` rides in the JSON; `EXCERPT_DAYS`, default 180). Older material may sit in the pool as backfill but never renders. Empty recent tier: the section degrades to a notice that jokes about the silence and suggests summoning the bot to investigate. Regenerated on every deploy by the [Excerpts Refresh](workflows/excerpts-refresh.md) workflow from your repos × your identities, hidden content excluded, quality-gated (old-era conversational acks and pure one-liners filtered out). The site publishes from that workflow's Pages artifact (build type: workflow), so the weekly harvest itself commits nothing to `main`. Run the harvester locally with `EXCERPT_REPOS`/`EXCERPT_BOTS`/`EXCERPT_MAX`/`EXCERPT_DAYS`/`EXCERPT_MIN` env overrides; the JSON is static and same-origin, so visitors spend no API budget on it.
- **Badge link parameters**: two knobs ride on the URL the badge wraps:
  - `?bot=YOUR-BOT-NAME`: your deployment's identity, so the page tells visitors who to mention back home. If the deployment answers to more than one name (account plus `[bot]` app form), comma-separate them: `?bot=MyBot,MyBot[bot]`. The page's arrival chip then lists all of them.
  - `&repo=OWNER/REPO`: repoints the page's live-activity strip at the linking repository, so a visitor from a foreign repo sees that repo's recent agent activity instead of the home repos'.
  - Example: `[![Ask Mirrobot](https://your-pages-host/badge.svg)](https://your-pages-host/?bot=MyBot,MyBot[bot]&repo=You/YourRepo)`
- The rotating status lines, FAQ, and fallback excerpt cards are curated content. Edit them freely; keep quotes real.
- If you don't want the site at all, disable GitHub Pages in repo settings and delete the page files; no agent lane depends on them (the Excerpts Refresh deploy will fail until Pages is re-enabled).

## Adding a whole new mode

If you need a genuinely new agent kind (say, a release-notes writer): add the `mission-*` (or skill) parts, a manifest naming them plus the shared parts, a lane workflow modeled on the existing ones (bot-setup → context fetch → assembly → session, plus a verifier job where the lane writes a report), a route token in `route-comment.sh` and its dispatch branch in `agent-router.yml`, and fixture pins for the new manifest. The PR-event stubs and the compliance gate need no changes; the router does, because dispatch is explicit.

## What NOT to customize per-repo

The scrub, the router mechanics, the share filter, the fixture suite, bot-setup. These stay consistent across repos; they are the security boundary, and a per-repo fork of it drifts from the real one. If something in them doesn't fit your repo, that's a platform change: make it here, carry it everywhere.
