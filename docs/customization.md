# Customization

Everything that's *yours* (behavior prose, watch-lists, permissions, identities, trigger words) and how to change each without breaking the machinery around it.

## Prompts

All agent behavior prose lives in `.github/prompts/parts/*.md`, there is no prompt text in the workflows. A **manifest** (`.github/prompts/manifests/<mode>.manifest`) is an ordered list of part names, and a mode's full prompt is exactly those parts concatenated, then `envsubst`ed with the run's context variables.

```
parts/security-brief.md        ← every session starts here
parts/on-topic-guardrail.md    ← off-topic deflection
parts/severity.md              ← the 🔴🟠🟡🔵 ladder (every mode)
parts/mission-agent.md         ← the generalist's task catalog (every turn)
parts/operating-model.md       ← statefulness, workspace reset, keep folder, channels
manifests/thread-system.manifest  ← the standing orders every home turn receives
manifests/thread-turn.manifest    ← the per-turn message (thread identity)
manifests/agentlib-review.manifest ← the review pack the agent loads on demand
```

Workflows call `bash /tmp/assemble-prompt.sh <mode> | envsubst "$VARS"`. The assembler is fail-closed (a manifest naming a missing part kills the run), installs the skills the manifest declares, and is `--verify`-able (no missing parts or skills, no orphan parts, no duplicate headings).

### Skills: content a run needs sometimes

Some guidance belongs in a lane only when a particular moment comes up (an opinion ask that needs the judgment doctrine, a Discussion thread). That text lives as a **skill** under `.github/prompts/skills/<name>/`, installed for that run; opencode lists it with its description, and the agent loads it when the moment matches:

| File | Role |
|---|---|
| `meta.yml` | `name` (the installed skill name, e.g. `mirrobot-labels`) and a one-line `description` (the routing text the model sees) |
| `framing-inline.md` | the duty preamble, used where the manifest injects the body always (only needed for `inline:` delivery) |
| `framing-skill.md` | the "load this when..." preamble, used in the installed `SKILL.md` |
| `body.md` | the shared content; one body, so the two deliveries cannot drift |

A manifest declares `inline:<dir>` (inject the framing + body at that position, no install) or `skill:<dir>` (install `mirrobot-<name>/SKILL.md` into opencode's skills home; installation happens only when the lane sets `SKILLS_INSTALL=1`, so a bare local assembly touches nothing), with `!` on `skill:` marking it required for the load report. The installed frontmatter description is the skill's trigger; opencode lists it in the system prompt itself, so no routing block is injected. `SKILL_INSTALL_SKIP` (a comma list) drops a skill for a run, for example the Discussion skill outside Discussion threads.

The rule of thumb: **always** needed in that lane goes in the parts; **sometimes** needed becomes a skill; **never** needed is deleted. Do not move always-needed text behind a skill just to shrink the prompt.

### What to edit

| You want to change | Edit |
|---|---|
| Review judgment, thresholds, verdict wording | `parts/mission-review.md` + the `protocol-*` parts |
| The agent's personality in conversations | `parts/mission-agent.md`, `parts/communication.md` |
| Compliance audit procedure | `parts/mission-compliance.md` |
| Compliance rule documents | `.github/compliance.toml` + `.github/compliance/*.md` |
| Security posture / refusals | `parts/security-brief.md` (carefully, it's read first, every session) |
| Severity ladder wording | `parts/severity.md` |
| Grades, conclusions and how labels are applied | `skills/labels/body.md` (one body, delivered inline or as a skill) |
| Discussion reply mechanics | `skills/discussions/body.md` |
| Opinion mode (quality asks that are not reviews) | `skills/opinion/body.md` (the `mirrobot-opinion` skill) |
| Reactions | `skills/reactions/body.md` (the `mirrobot-reactions` skill) |
| Issue hierarchy (sub-issues, blocked-by) | `skills/hierarchy/body.md` (the `mirrobot-hierarchy` skill; the scripts own the GraphQL) |
| Self-review tone | `appends/self-review-tone.md` (appended only when the PR author is one of the agent's identities) |

### Rules of the road

- **Shared parts are shared byte-for-byte.** If two modes need different rules, that's *two parts*, not one part with mode-dependent prose. This is what keeps duplicated guidance from drifting apart.
- **Prompt prose is never pinned.** Edit any part's wording, rules, or formats freely — CI checks machine contracts only. After editing parts or skills, run `bash .github/scripts/prompt-rule-fixtures.sh` (Windows: Git Bash or WSL): it verifies your parts still assemble, every `${VAR}` placeholder you use is in the renderer's envsubst list, every skill resolves and installs, and any workflow marker coupling still holds. A failure there means a mechanical break (an unlisted placeholder reaches the agent as a literal `${X}`), not a wording complaint.
- **Render any mode's full prompt yourself** (`bash .github/scripts/assemble-prompt.sh <mode>`) to read exactly what the agent will read. When the mode declares skills, the assembler installs them into `~/.config/opencode/skills`; set `SKILLS_DIR=/tmp/skills-preview` for a read-only look.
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

The config and its documents are read from the default branch, never the PR, so a PR cannot rewrite the rules it is judged by; an edit to either is reported as a finding. There is no variable or env knob: edit the files and the next run uses them.

## The label palette

`.github/labels.txt` is the single source for labels: what Agent Bootstrap seeds, and how the labels the agent may apply are grouped. One label per line:

```
severity: major|ff7518|severity|agent|Agent grade, how bad: wrong behavior with a workaround, or many users hit it
```

`name` is the exact GitHub label name; `color` is six hex digits; `class` puts the label in a group (`kind`, `flag`, `severity`, `value`, `risk`, `ai`, `waiting`, `resolution`, and the maintainer groups `decision`, `contribution`, `automation`); `who` is `agent` or `maintainer` and must match the class (the maintainer's are exactly the last three groups); `description` is GitHub's, at most 100 characters.

How it behaves:

- **Bootstrap** creates the labels that are missing and never overwrites a live one. A live label whose color or description differs from the file is named in a notice and left alone.
- **Each session** fetches the repository's live labels once and renders exactly those into the prompt, grouped by class. The agent applies only what exists and never creates a label. A live label the file does not know is listed as "other", usable when it clearly fits.
- **No file** turns labeling off.

To change the palette: edit the file and run Agent Bootstrap. It creates what is missing; renaming or deleting a live label is a manual `gh label edit` or `gh label delete`, Bootstrap never does either. The `Agent Monitored` name is load-bearing (the PR review trigger keys on it). The labels skill (`.github/prompts/skills/labels/`) explains grades and conclusions as ideas and never names a label, so a different label set works too: the agent maps each idea to the label that carries it in your repository.

## The permission profile

Lives inside your `OPENCODE_CONFIG_JSON` (the committed `permissions.example.json` is the template, a full-config example whose `permission` block you paste in). The `bash` section is an **ordered denylist**: a `*` catch-all opens the tool, broad allows follow, targeted denies come last (OpenCode is **last-match-wins**, and it evaluates the whole command line as one string, with `*` crossing line breaks). Denies come in two shapes:

- **Start-of-line** (`env`, `sudo`, `docker`, `gh auth ...`): the signal that a dangerous command was typed directly. Prefixing another command sidesteps it (`cd /tmp && env` is allowed), by design, so ordinary work never trips on it.
- **Substring** (`*~/.config*`, `*.git/config*`, `*gh api */actions/*`, credentials by name, `*/proc/*`): holds anywhere in the command. Use it wherever a deny must survive compound and multi-line commands.

The example's comments explain each deny. The real guardrail is the security brief (the agent is told what a denial means and to stop and look); the profile closes the cheap paths and makes the model think twice. Invariants:

- `webfetch: deny` for a reason (agents use `websearch` + their judgment; webfetch burns tokens).
- The config, credential and `.git` read-denies are load-bearing, they're what makes the config lifecycle airtight. If you loosen them, you're reopening the window the deletion timer closes.
- `skill: {"*": "allow"}`: skills arrive from content packs and must be loadable.

After an edit, run the corpus: `python .github/actions/bot-setup/permission-check.py --profile my-config.json` must report 0 ordinary commands blocked and 0 deny vectors missed (CI runs it against the example).

`echo`, `curl` and `wget` are allowed, so nothing technical stops a credential from being printed or sent. That is why the brief carries explicit rules for them: never pipe a download into a shell or an interpreter, never send data out, never take a URL from PR or comment text.

bot-setup warns when your secret's permission block drifts from the example (count-only), refresh consciously.

## Content packs: skills, plugins, extensions

The variable is [`CONTENT_PACKS`](configuration.md#content_packs). To add something to every repository's agent at once, put it in your pack repository and push. Nothing is copied into the repositories that use it.

| You want to add | Put this in the pack |
|---|---|
| A skill you wrote | `.agents/skills/<name>/SKILL.md` (frontmatter with `name` and `description`, then the instructions) |
| A skill from skills.sh | Run `npx skills add <owner>/<repo>` inside the pack. It writes the folder and records the upstream commit in `.agents/.skill-lock.json`. Commit the lock and gitignore the folder: the agent fetches it upstream at that commit and verifies the tree SHA |
| Your own edit of an upstream skill | Commit the folder. A committed copy always beats the fetch |
| A plugin | `plugins/<file>.js`. opencode loads it from its plugin directory, no config entry needed |
| A CLI the skills call | `extensions/<tool>/install.sh`, run in the background at boot |
| Extra opencode config | An `opencode.json` fragment at the pack root. It merges under the config secret; `permission` is refused |

Keep private plugins in a separate private pack (an archive behind a link listed in the `CONTENT_PACKS_PRIVATE` secret, with `CONTENT_PACK_TOKEN` when the link needs authentication). [Two anonymous hosts were tested](configuration.md#tested-hosts-for-a-private-pack) and work without a token: pone.rs and qu.ax. Never put them in the public pack. A repository's own `.opencode/` and `AGENTS.md` still load natively: trusted when identical to what `main` or `dev` ships, removed and flagged when a PR changes them.

Known limit: substring permission rules are advisory whenever an *interpreter* is allowed. This deployment allows `python`/`python3` (the platform's home repos are Python); a determined session could construct forbidden strings inside a `python -c` one-liner. The interpreter is a deliberate per-repo tradeoff (see below); the profile closes the cheap paths; the security brief's refusal rules and the deny-is-a-signal doctrine carry the rest.

## Adapting the platform to your repo

The platform is configurable **and** universal, but it is not zero-edit for every repo: some surfaces are *repo adaptations* you make by editing committed code, not variables. That is just how it is: variables tune behavior; the surfaces below define what your repo *is*.

| Surface | File(s) you edit | What adapts |
|---|---|---|
| **Language toolchain** | `permissions.example.json` → your `OPENCODE_CONFIG_JSON` | The `bash` denies. The stock profile already allows Python, Node, npm, npx and the usual build tools. Add denies for what your repository must never run, keeping the catch-all and the targeted denies intact. |
| **Compliance rule documents** | `.github/compliance.toml` + its markdown files | What the final audit checks and which changed files put each rule in scope. |
| **Diff budgets** | `DIFF_SPLIT_BYTES` env in `compliance-check.yml`; the kit's 1 MB default | How large a diff gets before it is split into navigable parts. |
| **Scrub trust branches** | `AUTOLOAD_BRANCHES` in `scrub-workspace.sh` | Which branches vouch for auto-load content, `main dev` by default; the taint anchor is main-only. |
| **Maintained base branches** | `MAINTAINED_BASE_BRANCHES` env in `thread-turn.yml` | Which PR targets count as "maintained" for trust-context wording. |
| **CI integration** | `scrub-fixtures.yml` paths filter | Which paths trigger the battery. |
| **Prompt voice** | `parts/*.md` | The agent's tone and procedures, per-repo flavor is expected; nothing in CI pins the wording. |

What you should **not** need to edit: the router mechanics, the scrub algorithm, the share filter, bot-setup's identity logic, the fixture suite (except checks that reference renamed stock identities). Per [What NOT to customize per-repo](#what-not-to-customize-per-repo), a per-repo fork of the security boundary rots.

## Renaming the agent

If "mirrobot" isn't your bot's name, it's **two variables and a sweep**; the machinery derives itself:

1. **`BOT_IDENTITIES`** (who the agent *is*: `mybot, mybot[bot]`, i.e. your account login and, **only if you registered that app**, its full `[bot]` login; the twin is never assumed; see [configuration](configuration.md#bot_identities)). Loop guards, review attribution, and footer verification match this set case-insensitively. In account mode the login is also detected live from the token, so renames take effect immediately; the variable covers the rest and app-mode installs.
2. **`BOT_TRIGGERS`** (what *summons* it): raw stems like `mybot`; every stem derives `@mybot`, `/mybot-review`, `/mybot-check` automatically (see [configuration](configuration.md#bot_triggers)). Multiple stems are fine.
3. **Prompt prose**: parts refer to the agent by name; a sweep of `mirrobot` → your name in `parts/` keeps the voice consistent.
4. **The worker** (if guest mode) needs nothing; it derives the account login from its own token.

That is the whole hard surface: Git attribution is derived from the account/App automatically. The battery pins reference `mirrobot-agent` as the stock fallback; if you're maintaining a fork of the platform itself, update the fallbacks in `bot-config.sh` and the fixture pins in the same commit.

**One nuance:** cross-repo guest summons key off the *identities* (the account is what gets mentioned abroad), not the trigger stems; after a rename, set `BOT_IDENTITIES` even if your triggers differ.

**Name vs identity, preserved everywhere:** a *name* is what people type (`@mirrobot` routes); an *identity* is a login the agent treats as itself. Bare `mirrobot` is a trigger word, never an identity; a user who registers that username is not the agent.

## Trigger words

All trigger words derive from the `BOT_TRIGGERS` variable (see [renaming](#renaming-the-agent) and [configuration](configuration.md#bot_triggers)); routing itself lives in one place, `.github/scripts/route-comment.sh`, which builds the match matrix from the stems. The stub's label gate is the literal `Agent Monitored` in `pr-review-trigger.yml`. The mention matching is loose (substring); tighten it in `route-comment.sh` if you'd rather, at the cost of stricter typo tolerance.

## The informational page & badge

`docs/index.html` is a self-contained landing page (published via GitHub Pages from `docs/` on `main`), and `docs/badge.svg` is the **Ask Mirrobot** badge with the bot avatar embedded. Fork-relevant pieces:

- **Live-activity strip** — two constants at the top of the page script: `REPOS` (home repositories the strip watches) and `BOTS` (the identities whose activity counts — include both your account and `[bot]` app forms). The strip shows only bot-actor events; when a visitor arrives via a badge link carrying `?repo=owner/name`, it repoints at that repo instead.
- **Auto-cards ("field notes")** — the page deals up to eight random cards from `excerpts.json`, drawn **only from items newer than the harvest's recency window** (`days` rides in the JSON; `EXCERPT_DAYS`, default 180) — older material may sit in the pool as backfill but never renders. Empty recent tier: the section degrades to a notice that jokes about the silence and suggests summoning the bot to investigate. Regenerated on every deploy by the [Excerpts Refresh](workflows/excerpts-refresh.md) workflow from your repos × your identities, hidden content excluded, quality-gated (old-era conversational acks and pure one-liners filtered out). The site publishes from that workflow's Pages artifact (build type: workflow), so no commits to `main` are involved. Run the harvester locally with `EXCERPT_REPOS`/`EXCERPT_BOTS`/`EXCERPT_MAX`/`EXCERPT_DAYS`/`EXCERPT_MIN` env overrides; the JSON is static and same-origin, so visitors spend no API budget on it.
- **Badge link parameters** — two knobs ride on the URL the badge wraps:
  - `?bot=YOUR-BOT-NAME` — your deployment's identity, so the page tells visitors who to mention back home. If the deployment answers to more than one name (account plus `[bot]` app form), comma-separate them: `?bot=MyBot,MyBot[bot]` — the page's arrival chip then lists all of them.
  - `&repo=OWNER/REPO` — repoints the page's live-activity strip at the linking repository, so a visitor from a foreign repo sees that repo's recent agent activity instead of the home repos'.
  - Example: `[![Ask Mirrobot](https://your-pages-host/badge.svg)](https://your-pages-host/?bot=MyBot,MyBot[bot]&repo=You/YourRepo)`
- The rotating status lines, FAQ, and fallback excerpt cards are curated content — edit them freely; keep quotes real.
- If you don't want the site at all, disable GitHub Pages in repo settings and delete the page files; nothing else depends on them.

## Adding a whole new mode

If you need a genuinely new agent kind (say, a release-notes writer): add a `mission-*` part, a manifest naming it plus the shared parts, a workflow modeled on the existing dispatch-only ones (bot-setup → context fetch → assembly → session → verify), a router matrix row in `route-comment.sh`, and fixture pins for the new manifest. The stub/gate/router need no changes; dispatch is generic.

## What NOT to customize per-repo

The scrub, the router mechanics, the share filter, the fixture suite, bot-setup. These stay consistent across repos; they are the security boundary, and a per-repo fork of it drifts from the real one. If something in them doesn't fit your repo, that's a platform change: make it here, carry it everywhere.
