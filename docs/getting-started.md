# Getting started

This guide takes you from "I just found this repo" to "the agent is working in my repository", and tells you exactly which parts are yours to change and which to leave alone. Budget about 10 minutes of clicking for the setup itself.

If you want to understand *how* the platform works before installing it, read [design.md](design.md) first. If you know what you're doing and just want the knob reference, that's [configuration.md](configuration.md).

## What you end up with

After setup, your repository has an agent that:

- reviews every non-draft pull request automatically (and re-reviews on push, if you label the PR `Agent Monitored`),
- answers questions and takes instructions when mentioned in any issue, PR or discussion (`@mirrobot`),
- runs a final compliance audit before merge (`/mirrobot-check`) and blocks merging until it passes,
- triages newly opened issues with duplicate detection and labels,
- optionally follows you into *other* repositories when you mention it there (cross-repo guest mode, opt-in, see [workflows/mention-poller.md](workflows/mention-poller.md)).

## Step 0, copy the platform in

Copy this repo's `.github/` directory and its root `mrb3.py` into your repository, on the default branch. That is the runtime: workflows, prompts, scripts, the composite action that assembles everything per run, and the archive module the session exporter imports.

Optional companions:

| Also copy | Enables |
|---|---|
| `decrypt_share_link.py` | Decrypting the agent's encrypted session archives locally. Its run browser lists thread/compliance/guest runs newest first, with the thread label shown when it changes, and shows the live share first (from the run's annotation, no download), then the raw session family and the stored snapshot page opened straight from disk (`file://`). Paste decrypts on one Enter. It opens MRB3 archives and the older MRB1 link form. It asks before downloading or writing; files land in `sessions/` beside the tool (`--save`/`--open` skip the prompt), and cached sessions are pruned after 30 days by default. Listing runs and reading a live link need no token on a public repo; artifact downloads and private repos need one (Checks: read). Its `setup` mode generates the keypair and offers to set the `SESSION_ARTIFACT_PUBKEY` secret. Local settings live in `~/.config/mirrobot/config.json`. |
| `tools/mention-worker/` | Cross-repo guest mode, the agent answering mentions in repos it's not installed in |
| `minify_json_secret.py` | Minifying the `OPENCODE_CONFIG_JSON` secret to one line (RFC 8259-strict; warns above GitHub's 48 KB secret limit) |

> Forking the whole repository works too, but don't carry this repo's docs and plans into yours; you only need the paths above.

## Step 0b, optional: live session sharing (OpenShare)

By default, with the `SESSION_ARTIFACT_PUBKEY` secret set, every agent run seals an encrypted session archive (`python decrypt_share_link.py setup` creates the keypair and offers to set the secret); run resume also uses `SESSION_STATE_KEY`, which you mint once with `openssl rand -hex 64 | gh secret set SESSION_STATE_KEY -R <owner>/<repo>`. By default (`OPENSHARE_SNAPSHOT=auto`), a stored offline snapshot is kept only when a run has no live share. To also watch sessions **live** while they run, on your own infrastructure:

1. Deploy an [OpenShare](https://github.com/Mirrowel/OpenShare) worker (its repo has the deploy guide).
2. Create your user + a scoped CI token on the worker (reaches only its own shares): with your full token, `POST /api/token {"kind":"scoped"}`.
3. Copy `.github/plugins/openshare.ci.EXAMPLE.json` to `.github/plugins/openshare.ci.config.json` (gitignored), fill in your worker URL, the scoped token, and a viewer `authLogin`/`authPassword` (every share is login-gated).
4. Seal it: `jq -c . .github/plugins/openshare.ci.config.json | gh secret set OPENSHARE_CONFIG_JSON -R <owner>/<repo>`.

The control center's OpenShare tab does the same steps as a form: it writes the starter config from the committed example, edits the worker, scoped token, viewer credentials, TTL, share mode and meta, seals the secret, and sets the bundle target (blank = the released master line; the official dev URL tracks the dev branch).

From then on, bot-setup fetches the released plugin bundle at boot (deleted again right after), each session streams to your worker, and the run page shows an encrypted live-share link mid-run (decrypt it with `decrypt_share_link.py`, click, watch). Details: [configuration.md](configuration.md#openshare_config_json-optional).

## Step 1, pick an identity

The agent speaks to GitHub as an account or a GitHub App. Choose the shape that fits; setting both is also valid and is the compliance split (account for the conversational lanes, App for the compliance gate). Decide now, because it decides which secrets you'll add:

| | Bot account (recommended) | GitHub App |
|---|---|---|
| What it is | A normal user account you create for the bot | A GitHub App registration |
| Posts as | `your-bot-name` | `your-bot-name[bot]` |
| Token | One classic PAT, `public_repo` scope only (`repo` for a private repository) | Per-run installation tokens minted from the App key |
| Cross-repo mentions | Works (add `notifications` scope when you enable guest mode) | Not supported for guest mode |
| Effort | Create account, invite as collaborator | Register App, grant the six lane permissions, install on the repo |

Either way, the account/App needs **Write** on the repository (direct collaborator invite works; the poller worker setup covers the edge cases).

If you rename anything, read [customization.md](customization.md#renaming-the-agent); identity is matched case-insensitively in a couple of places you'll want to update.

## Step 2, add secrets (the config plus at least one identity pair)

`Settings → Secrets and variables → Actions → Secrets`:

| Secret | What |
|---|---|
| `OPENCODE_CONFIG_JSON` | Your complete [OpenCode](https://opencode.ai/docs/config) config (providers, API keys, permissions, `model`) minified to one line. Start from the committed template: `.github/actions/bot-setup/permissions.example.json` |
| `OPENCODE_MODEL` | Optional. Main model in `provider/model` format, e.g. `anthropic/claude-sonnet-4`. When set it overrides the config's `model`; omit it when the config carries one |
| `ACCOUNT_GH_TOKEN` *or* `BOT_APP_ID` + `BOT_PRIVATE_KEY` | The identity pair you picked in step 1; you may set both for the compliance split |

```bash
# minify the template (or your own config) to one byte-exact line first:
python minify_json_secret.py .github/actions/bot-setup/permissions.example.json -o config.min.json

gh secret set OPENCODE_MODEL       -R <owner>/<repo> --body "anthropic/claude-sonnet-4"   # only if the config has no "model"
gh secret set OPENCODE_CONFIG_JSON -R <owner>/<repo> < config.min.json   # bash/macOS/Linux
gh secret set ACCOUNT_GH_TOKEN     -R <owner>/<repo>   # paste when prompted
```
```powershell
Get-Content config.min.json | gh secret set OPENCODE_CONFIG_JSON -R <owner>/<repo>   # PowerShell
```

Every optional secret (the `SESSION_ARTIFACT_PUBKEY` artifact key, `SESSION_STATE_KEY` for resume, `OPENSHARE_CONFIG_JSON` for live sharing, `MAGIC_CONTEXT_CONFIG_JSON` for the optional context store, `CONTENT_PACKS_PRIVATE` and `CONTENT_PACK_TOKEN` for private content packs, and the full identity rules (PAT scope requirements, why the `workflow` scope is forbidden)) is documented in [configuration.md](configuration.md#secrets).

## Step 2b, optional: skills, plugins and tools (content packs)

The agent runs with its own prompt skills plus opencode's built-ins. To add skills, a plugin or a CLI, list content pack sources in the `CONTENT_PACKS` variable:

```bash
gh variable set CONTENT_PACKS -R <owner>/<repo> --body "Mirrowel/agent-pack@main"
```

That public pack is the one this agent is developed against; forks usually point at their own. A repository's own `.opencode/` and `AGENTS.md` need no pack. Private plugins go in a private archive behind a link, listed in the `CONTENT_PACKS_PRIVATE` secret (plus `CONTENT_PACK_TOKEN` when the link needs authentication). Details: [configuration.md](configuration.md#content_packs) and [customization.md](customization.md#content-packs-skills-plugins-extensions).

**Or skip the variable lookup entirely:** run **Agent Bootstrap** once (`Actions → Agent Bootstrap → Run workflow`, needs repo write access). It creates the tuning variables that have a non-empty default and prints the full secrets checklist into the run summary. Variables whose default is empty stay absent, because GitHub rejects empty values and absence already means empty. It never overwrites anything, and its logs can't reveal what exists (see [workflows/agent-bootstrap.md](workflows/agent-bootstrap.md)).

## Step 3, gate merges (recommended)

For the compliance audit to actually *block* merges, make it a required status check:

1. `Settings → Rules → Rulesets → New ruleset`, targeting your default branch (add `dev` there too if you use one).
2. Require a pull request before merging, and require status checks to pass → search for `compliance-check` → check it.
3. Two toggles stay off: "Restrict updates" (with an admin-only bypass it deadlocks bot merges entirely) and "Require approval of the most recent reviewable push" (enforced even at zero required approvals: after the bot pushes a fix, its own approval cannot cover its own push, and you cannot approve your own PR).

If you keep both the account and the App identity, the App can own the compliance gate: switch the compliance verify job to the App installation token, then set the required check's integration to the App ID so the account cannot post a passing `compliance-check`. The control center's ruleset field and doctor support this; the workflow switch is a separate change.

On a public repository, GitHub blocks `pull_request_target` by default unless an Actions event policy allows it. Both `PR Review Trigger` and `Compliance Gate` run on that event, so allow it under `Settings → Actions → Policies` (or at the organization level). Without that policy, automatic reviews and the pending `compliance-check` status never start.

With that in place you may tell the agent to merge a PR (`@mirrobot-agent merge`). It never merges on its own initiative, and under your order it still works the gate itself: its own approving review at the final head, the compliance status read, then the merge.

## Step 4, say hello

Open an issue or PR and write:

> `@mirrobot-agent what does this repository do?`

(The short `@mirrobot` works too; Bootstrap seeds both stock stems.)

Within about a minute you should see a 👀 reaction, then a reply. On a PR, the review chain fires on its own: you'll see `PR Review Trigger` decide, `Thread Turn` run, and a pending `compliance-check` status appear.

If nothing happens, check `Actions` in order: **Agent Router** ran (comments) or **PR Review Trigger** ran (PR events) → it dispatched **Thread Turn** (or **Compliance Check**) → that workflow ran. Also confirm the Actions event policy from Step 3 allows `pull_request_target`. The workflow pages explain what a failed run means.

## Optional: the setup control center

The repository ships a local TUI that does the setup work for you: it edits the OpenCode and OpenShare configs without showing a key, writes the Actions secrets and variables, seeds the labels, applies the Actions event policy and the branch ruleset, runs the doctor and can trigger Agent Bootstrap. It works from whatever Mirrobot clone you launch it in.

```bash
uv run --project tools/control-center mirrobot-control-center
```

Every save and every apply shows a diff first; nothing is written until you confirm it. It starts in dry-run mode, where confirming is a preview. The Status screen leads with the doctor and routes each problem to the screen that fixes it. The repository root gains a gitignored `control-center.toml` with the file paths, policy, ruleset and public values; the Settings screen edits it. A plain apply preserves secrets and variables that are already set. The screen guide, preservation rules and profiles are in [tools/control-center/README.md](../tools/control-center/README.md).

The doctor is also available without the TUI:

```bash
uv run --project tools/control-center mirrobot-control-center --doctor
```

## What's yours vs. what's machinery

| Yours to edit | Where | Notes |
|---|---|---|
| Compliance rule documents | `.github/compliance.toml` + `.github/compliance/*.md` | What the final audit checks, repo-specific. See [customization.md](customization.md#the-compliance-rule-documents) |
| Agent behavior / personality / rules | `.github/prompts/parts/*.md` | All prompt prose lives here. See [customization.md](customization.md#prompts) |
| Permission profile | inside your `OPENCODE_CONFIG_JSON` secret | What the agent may execute. Template in `permissions.example.json` |
| Models per agent | `AGENT_MODELS_JSON` variable | [configuration.md](configuration.md#variables) |
| Identity + trigger words | `BOT_IDENTITIES` + `BOT_TRIGGERS` variables | Only when renaming. [customization.md](customization.md#renaming-the-agent) |
| Everything else | | Machinery. It's consistent across repos; resist forking it per-repo unless you mean to maintain that fork. |

## Cost expectations

Every agent session is one `opencode run` against your provider. Typical events cost: an issue triage is a fresh session; a Q&A reply on an established thread resumes it and sends only the delta; a PR review scales with diff size (the reviewer navigates the diff rather than ingesting it whole); a compliance audit is one session per PR, and a resumed audit sends only the delta. Each run prints its token totals into the Actions step summary (the compliance and guest lanes also print `opencode stats`); check the summaries after a few days and tune `AGENT_MODELS_JSON` if one agent dominates your bill.

## Where to go next

- [design.md](design.md), what executes where, the life of a PR, the trust model
- [configuration.md](configuration.md), every variable and secret, with examples
- [security.md](security.md), the threat model this platform is built against (read it before you open it to strangers)
- [workflows/](workflows/), one page per workflow
