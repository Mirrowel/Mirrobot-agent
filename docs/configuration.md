# Configuration reference

Every knob the platform reads, with syntax, examples, and the reasoning. Two shelves: **variables** (non-sensitive tuning, editable in repo settings without re-encrypting anything) and **secrets** (credentials and anything sensitive).

## Variables

Set under `Settings → Secrets and variables → Actions → Variables`:

```bash
gh variable set AGENT_PAUSED -R <owner>/<repo> --body "true"
```

**Variable formats follow one doctrine** (so every knob reads the way its data is shaped):

| Data shape | Format | Examples |
|---|---|---|
| Lists of simple tokens (logins, stems) | comma-separated | `BOT_IDENTITIES`, `BOT_TRIGGERS`, `TRUSTED_AGENT_USERS`, `FOREIGN_MENTIONS_USERS`, `CONTEXT_IGNORE_AUTHORS`, `CONTENT_PACKS` |
| Ordered allow-deny rule lists | comma-separated `glob:verdict` (last match wins) | `GUEST_REPO_RULES` |
| Lists whose elements can contain commas or quotes (regex) | JSON array | `CONTEXT_FILTER_PATTERNS_JSON` |
| Maps (key to value, sometimes nested) | JSON object | `CONTEXT_LIMITS_JSON`, `AGENT_MODELS_JSON` |
| Prefilled editable menus (flip, don't construct) | JSON object, seeded by Bootstrap | `AGENT_PAUSED_PARTS_JSON` |
| Scalars | plain string | booleans like `AGENT_PAUSED`, integers like `ELEVATED_REVIEWS_COUNT` |

A `_JSON` suffix appears only on variables that actually are JSON.

### `AGENT_PAUSED`
**Default:** `false` (seeded). **Type:** kill switch.

`true` pauses the agent's brain: the router dispatches nothing, the mention poller stays silent, and the agent workflows skip with a visible gray "skipped" (manual dispatches included). What keeps running: the PR Review Trigger stub and Compliance Gate, so open PRs keep their pending merge-blocker status; **pausing never makes a PR mergeable**.

*When to use it:* incidents, migrations, "the bot is being weird and I want it quiet while I look." Flip back to `false` (or delete the variable) to resume.

### `AGENT_PAUSED_PARTS_JSON`

Lane keys: `pr-review` (PR review, sync and review-requested turns), `bot-reply` (mentions, inline summons and discussions), `issue-analysis` (issue triage), `compliance-check`, `bot-reply-guest` (the foreign-repo lane). The three home keys map to turn reasons in the merged thread lane; the key names are kept so existing variables keep working.
**Default:** all `false` (seeded). **Type:** per-part pause.

```json
{ "pr-review": false, "bot-reply": false, "bot-reply-guest": false, "compliance-check": false, "issue-analysis": false }
```

Pause one agent part: `true` = that part skips visibly (gray), whether triggered by an event, routed by the comment entrypoint, or dispatched by hand. Missing keys (or the whole variable) mean *not* paused. Malformed JSON fails the run with a visible error: a broken kill switch must not be silently ignored. `AGENT_PAUSED` stays the global kill above all parts.

### `REVIEW_DRAFT_PRS`
**Default:** unset (`false`). **Type:** boolean.

When `true`, a draft PR is reviewed on creation like a non-draft one (and on pushes when `Agent Monitored` is applied). The default reviews non-draft PRs only. Pushes are still re-reviewed only on PRs labeled `Agent Monitored`.

### `OPEN_TRIGGERING`
**Default:** `true` (seeded). **Type:** perimeter toggle.

By default any GitHub user may summon the agent on demand (mentions and the `/<stem>-check` command). Set `false` and those on-demand summons are accepted only from collaborators and [`TRUSTED_AGENT_USERS`](#trusted_agent_users) members; everyone else dispatches nothing, and the run records the decline. Automatic paths stay open either way: PR auto-reviews, new-issue analysis, and cross-repo mentions (those carry their own `FOREIGN_MENTIONS_USERS` allowlist). Inline review-comment summons apply the same gate in the signal and its fork bridge. For issue comments the check costs no API calls: the author association rides the event. A discussion payload without one resolves a single lookup.

*When to use it:* public repos where you want the agent reviewing PRs but not answering strangers' questions; incident mode alongside `AGENT_PAUSED` (which silences everything, this only gates the front door).

### `BOT_IDENTITIES`
**Default:** seeded by Bootstrap, the account login in account mode, the stock names in app mode. **Type:** comma-separated logins.

**Who the agent is**: the logins treated as *self* by loop guards, review attribution, FIRST/FOLLOW-UP markers, and footer verification. A comma-separated list. List **only identities you control**: an account login, plus an app login *only if you registered that app*:

```
mybot, mybot[bot]
```

**The `[bot]` twin is never assumed.** GitHub app slugs and usernames are *separate namespaces*: someone else can register an app named exactly like your account. The platform therefore never synthesizes a `name[bot]` twin from your account name: an app identity is trusted only when you list its **full name including `[bot]`** in this variable (that listing is your explicit claim that you control that app). A wrong twin here would make the agent adopt a stranger's reviews as its own previous work; it is the most dangerous silent misconfiguration there is.

Resolution at runtime: this variable (comma-separated; logins cannot contain commas, which is why this one is a plain list) **∪** the account login detected live via the API (account mode, credential-proven, so a rename self-heals instantly). The stock fallback (`mirrobot-agent, mirrobot-agent[bot]`) applies only when both are absent; both are identities this project verifiably controls. The zero-secret dispatchers (Agent Router, PR Review Trigger, Inline Review Comment Router and Bridge) hold no bot token, so they match this variable only; the live `/user` union applies in the agent workflows. Bare `mirrobot` is *not* an identity (the username is taken; a spoofed account must never be treated as self); it remains a trigger word.

### `BOT_TRIGGERS`
**Default:** `mirrobot, mirrobot-agent` (seeded). **Type:** comma-separated raw stems.

**What summons the agent.** Raw names, no `@` or `/` prefixes; the prefixes are the derivation. Every stem yields:

- `@<stem>`, mention routing (a review is asked for in natural language)
- `/<stem>-check` and `/<stem>_check`, compliance command

So the default value gives you `@mirrobot`, `@mirrobot-agent`, `/mirrobot-check`, `/mirrobot-agent-check`, all working. Setting the variable **replaces** the set: rename your bot by setting `BOT_TRIGGERS="mybot"` and the mirrobot words stop routing. When unset, stems derive from the resolved identity (account mode answers to its account name); when nothing is set anywhere, the mirrobot words apply. The zero-secret dispatchers cannot detect the account login; there, an unset variable derives stems from `BOT_IDENTITIES` or the stock words.

### `CONTEXT_LIMITS_JSON`
**Default:** *(full budget template, seeded)*. **Type:** context budget.

```json
{
  "comments": 30,
  "reviews": 15,
  "own-reviews": 5,
  "threads-per-review": 25,
  "thread-comments": 10,
  "orphan-threads": 20,
  "orphan-thread-comments": 10,
  "discussion-threads": 40,
  "discussion-replies": 30,
  "body-chars": 4000
}
```

How much thread context the agent reads, per fetch. The thread lane reads `comments`, `reviews`, `threads-per-review`, `thread-comments`, `discussion-threads`, `discussion-replies`, `requests` and `body-chars`; the shared PR discussion fetch (the compliance and guest PR context, and the review kit's memory) also reads `own-reviews`, `orphan-threads` and `orphan-thread-comments`.

| Key | Controls |
|---|---|
| `comments` | Conversation comments (the flat PR/issue discussion), newest first |
| `reviews` | Review objects (verdict submissions), newest first |
| `own-reviews` | **Safeguard** (shared PR discussion fetch): the agent's own newest reviews are *always* included, even beyond the `reviews` window, so its memory of its own findings never falls out |
| `threads-per-review` | Inline (code-anchored) threads allocated per fetched review |
| `thread-comments` | Replies per fetched thread (oldest dropped) |
| `orphan-threads` | Review-less threads ("Add single comment" notes), newest first (shared PR discussion fetch) |
| `orphan-thread-comments` | Replies per orphaned thread (shared PR discussion fetch) |
| `discussion-threads` | Newest top-level comment-threads rendered in a discussion session (GitHub Discussions) |
| `discussion-replies` | Newest replies rendered per discussion comment-thread. Threads with more content than shown carry an explicit "N replies not shown" marker so the agent can retrieve the rest |
| `requests` | Summons listed in the turn's requests section: the triggering request stays pinned and the newest extras fill the rest, with older ones reported as not shown. Not part of the seeded template; `20` when unset (thread lane) |
| `body-chars` | Per-post body cap (comments AND review summaries). Longer bodies are cut with a visible `[body truncated]` marker. Count caps alone cannot bound a single 50KB comment; this does |

Everything is *up to*, newest-first, deduped. **The shared PR discussion fetch filters before capping:** filtered posts never consume a slot, and resolved/outdated content stays hidden outside the elevated block. That fetch also overfills its windows and runs at most one cursor catch-up page when noise truncates one; the thread lane reads the newest pages of each collection directly and filters what it renders. Either way the numbers count *content shown*, never content wasted on posts dropped before rendering. Lower the numbers on noisy repos for smaller first prompts; this is the primary cost knob alongside per-agent models. Malformed JSON falls back to per-key defaults; the shared fetch logs a warning.

**Diff size is handled differently:** diffs are never truncated. Diff files larger than `DIFF_SPLIT_BYTES` (workflow `env:` knob, default `1000000` = ~1MB) are split into navigable part files with an index at the original path; the prompts teach the agent to read the index and open only relevant parts.

**Two knobs that sound alike, one distinction:** `own-reviews` (here) is how many of the agent's own reviews are *included at all*, the always-include safeguard. `ELEVATED_REVIEWS_COUNT` is how many of those render *unfiltered* (the elevated block). Include more, elevate fewer.

### `AGENT_MODELS_JSON`
**Default:** empty template (seeded). **Type:** per-agent model overrides.

```json
{
  "thread-turn":      { "model": "anthropic/claude-sonnet-4", "fast": "anthropic/claude-haiku-4" },
  "bot-reply":        { "model": "openai/gpt-5" },
  "compliance-check": { "model": "anthropic/claude-sonnet-4" }
}
```

Rules:
- The keys the lanes read are `thread-turn`, `bot-reply` (the guest lane uses this key) and `compliance-check`.
- Empty string = not set → falls back to the global model: `OPENCODE_MODEL`, or the config's own `model` field. Missing keys: same fallback. Fill what you want, leave the rest.
- `"fast"` (optional) sets that agent's `small_model`. opencode uses `small_model` for session-title generation, so the override only matters for completeness.
- Malformed JSON **fails the run with a visible error**: never a silent global fallback.
- Model names never appear in any log; the run only says the override is active.
- Format is `provider/model`; the provider can be a **built-in** (anthropic, openai, …) when `OPENCODE_API_KEY` supplies its key, or an entry in your `OPENCODE_CONFIG_JSON`.

*When to use it:* one heavyweight reviewer + cheap triage is the classic split; also cost control after watching the per-run usage summaries.

### `CONTENT_PACKS`
**Default:** absent (the agent runs with opencode's built-ins only). **Type:** comma-separated content pack sources.

Where the agent's skills, plugins, agents, commands and boot-time extensions come from. Each entry is one **content pack**. Later entries win when two packs ship the same file. The variable carries public sources; private archive links go in the [`CONTENT_PACKS_PRIVATE`](#content_packs_private-optional) secret and follow the variable's entries.

```bash
gh variable set CONTENT_PACKS -R <owner>/<repo> --body "Mirrowel/agent-pack@main, https://files.example.com/my-public-pack.zip"
```

| Source form | How it is acquired |
|---|---|
| `owner/repo` or `owner/repo@ref` | shallow git fetch at that ref (the default branch when omitted) |
| `https://...` pointing at a zip or tar.gz | downloaded and extracted; a single wrapping folder is fine. The download carries a `Referer` from the link's own origin, so hosts with hotlink protection work |

**What a pack may contain.** Anything else in it is ignored:

| Path in the pack | What happens |
|---|---|
| `.agents/skills/<name>/` | Copied to `~/.agents/skills/`. opencode discovers the skills from there |
| `.agents/.skill-lock.json` | Entries with no committed folder are fetched from their upstream repository at the recorded commit and verified against the recorded tree SHA. A committed copy always wins |
| `plugins/<file>` | Placed in `~/.config/opencode/plugins/`, where opencode loads it with no config entry |
| `agents/`, `commands/` | Placed in `~/.config/opencode/agents/` and `commands/` |
| `extensions/<name>/install.sh` | Run in the background near the end of setup, after the opencode install; the run waits for it before the agent starts. Use it to install a CLI the skills need |
| `opencode.json` | A config **fragment**. Objects merge under your `OPENCODE_CONFIG_JSON`, arrays union, your config wins on scalars, and a `permission` key is refused |

One mechanism covers both audiences: a public repository for what you share, and a private archive for what you do not (a private plugin, for example). No plugin file needs a variable.

**Extensions run in the background.** Later steps see the files an extension creates, but not lines it appends to `$GITHUB_PATH` or `$GITHUB_ENV`: the runner reads those files when the launching step ends. A CLI therefore belongs where PATH already points (a global npm or pip install), not in a directory the script exports.

A repository's own `.opencode/`, `.agents/skills/` and `AGENTS.md` need no pack: they load natively and pass through the same trust check as before (see [security.md](security.md#the-scrub-split-trust)).

What keeps a pack from becoming a side door:

- Archives are extracted with path traversal, absolute paths and links refused, and a cap on file count and total size.
- A pack can never change the permission profile.
- Extension installs run in a step that holds no credentials.
- The log is an index: pack name, commit, file counts. The private list and the token are secrets, which GitHub masks everywhere; a repository variable would be printed in clear (see [security.md](security.md#content-packs)).
- On a cold cache, the setup log includes `skills discovered by opencode (N): <names>`: proof that the pack's skills loaded. It lists names, never skill content. A warm cache skips that boot.

*When to use it:* give every repository's agent the same skills and tools without copying them into each repository, and keep private plugins out of git.

**Private sources.** Private archive links go in the `CONTENT_PACKS_PRIVATE` secret, in the same format; its entries follow the variable's. A private repository, or a link that needs authentication, also uses the `CONTENT_PACK_TOKEN` secret. To make a private archive, zip the pack folder and host it anywhere that serves a direct download.

**What this installation excludes.** A pack may carry `content-packs.exclude.txt` at its root: skill directory names that must not load, one per line. Blank lines and `#` comments are ignored. The installer reads that file from **every fetched pack** and combines the lists, so the library owns the lens and an operator who edits the pack changes what both this agent and the proxy load, with no consumer-repo change. A pack that carries an empty list still counts as authoritative. Only when no fetched pack has the file does the consumer repository's `.github/content-packs.exclude.txt` apply, which is the path a fork uses without touching the library. This repository commits no exclusion file of its own, so with no pack list nothing is excluded. The bundled library excludes what cannot work as an asynchronous GitHub agent: `browse` (needs the operator's logged-in browser), `grilling`, `grill-with-docs` and `improve-codebase-architecture` (they interview a human), `domain-modeling` and `security-audit` (their own workflows). Everything else loads as-is; the boot report names what was discovered.

#### Tested hosts for a private pack

Two anonymous hosts were tested end to end on 2026-11-26 (upload, download, identical bytes, 20 to 40 downloads back to back, reachability from 57 other networks). Both give an unlisted link: anyone who has it can download the file, so keep the link in the `CONTENT_PACKS_PRIVATE` secret, or encrypt the archive.

| Host | Upload | Link for `CONTENT_PACKS_PRIVATE` | Notes |
|---|---|---|---|
| [pone.rs](https://pone.rs/faq) | `curl -sS -F "files[]=@pack.zip" https://pone.rs/upload` | the `url` in the answer, for example `https://u.pone.rs/uskifwfg.zip` | "Forever" retention. Uploading identical bytes again returns the same link; changed bytes get a new one. No delete token. One-person host since 2025, behind Cloudflare. |
| [qu.ax](https://qu.ax/tos) | `curl -sS -F "files[]=@pack.zip" -F "expiry=-1" https://qu.ax/upload` | the raw link, for example `https://qu.ax/x/qd2ds.zip` | `-1` asks for permanent storage, which their terms call best-effort. The raw link is on the file page and refuses downloads without a `Referer` from qu.ax; the installer sends one for every link pack, so it needs no extra setting. A `.tar.gz` is served as `/x/<id>.gz`. |

The upload answer of qu.ax names the file page (`https://qu.ax/<id>`), not the raw link. This prints the raw link for a zip:

```bash
id=$(curl -sS -F "files[]=@pack.zip" -F "expiry=-1" https://qu.ax/upload | jq -r '.files[0].url | split("/") | last'); echo "https://qu.ax/x/$id.zip"
```
```powershell
$r = curl.exe -sS -F "files[]=@pack.zip" -F "expiry=-1" https://qu.ax/upload | ConvertFrom-Json
"https://qu.ax/x/$((($r.files[0].url -split '/')[-1])).zip"
```

Every update of the pack means a new upload, and on both hosts a changed file means a new link, so `CONTENT_PACKS_PRIVATE` changes with it.

**Not suitable, also tested:** catbox.moe returned empty files for some uploads (a partial-upload failure their own blog documents), dropped new connections from one residential address for over an hour while every other network was served, and its terms forbid use as a CDN. put.re answered `503 Uploading disabled` to its documented API.

### `TRUSTED_AGENT_USERS`
**Default:** absent (= empty). **Type:** comma-separated logins.

Everyone who is a direct collaborator **already counts as friendly**: this variable only *adds* to that list (people who don't have write access but whose asks should carry friendly context in the agent's judgment). A trust *signal*: the agent still evaluates risk on its own; this never bypasses its judgment.

```bash
gh variable set TRUSTED_AGENT_USERS -R <owner>/<repo> --body "alice,bob"
```

### `CONTEXT_IGNORE_AUTHORS`
**Default:** absent (= empty). **Type:** comma-separated logins.

Posts from these logins never enter the agent's thread context at all; use this to exclude another bot you never want the agent reading. `[bot]` suffixes work.

### `CONTEXT_FILTER_PATTERNS_JSON`
**Default:** the baked AI-reviewer noise list (seeded). **Type:** JSON array of case-insensitive regexes.

Any match on a post's **body** drops that post from thread context. Setting the variable **replaces** the baked defaults (which target known noise classes: CodeRabbit rate-limit, skip, in-progress and too-many-files posts, "No actionable comments" notices, Greptile's status channel, Vercel deployment linkbacks, Linear linkbacks).

AI code reviewers get a second, separate rule: their top-level summary comments and formal review bodies are **collapsed to one line** (with their id, so the body can be fetched on demand) while their **inline review comments are kept**, because that is where the findings are. The recognized reviewers are CodeRabbit, Codex, Copilot, Greptile, Cursor/Bugbot, Claude, Sourcery, Qodo, cubic and Gemini Code Assist; the list ships in the setup action, ignores a trailing `[bot]`, and needs no variable of its own.

```json
["skip rationale I never want", "^<!-- deploy-status -->", "stale-bot marker [0-9]+"]
```

Regex metacharacters work; backslashes double as JSON escapes. Malformed JSON falls back to the defaults; the shared PR discussion fetch also logs a warning.

### `ELEVATED_REVIEWS_COUNT`
**Default:** `1` (seeded). **Type:** integer.

How many of the agent's own **newest** PR reviews are *elevated*, included unfiltered (only resolved/outdated markers are bypassed; hidden content stays hidden even here). This is the agent's working memory of its latest findings. Older own reviews are **not lost**: they still appear in the filtered history block (resolved/outdated/hidden threads dropped). Raise to `3` on long-lived PRs with many rounds for deeper unfiltered memory of its own feedback.

### `FOREIGN_MENTIONS_ENABLED`
**Default:** `false` (seeded). **Type:** cross-repo master switch.

Must be exactly `true` to arm the mention poller. Everything guest-mode: [workflows/mention-poller.md](workflows/mention-poller.md).

### `FOREIGN_MENTIONS_USERS`
**Default:** absent (= empty). **Type:** comma-separated logins.

Who may summon the agent *cross-repo* (unioned with home collaborators, owner included). Separate from `TRUSTED_AGENT_USERS`: cross-repo summoning is its own, stricter privilege; home trust does not travel.

### `GUEST_REPO_RULES`

**Default:** absent (= guest mode allowed everywhere except the platform repo itself). **Type:** comma-separated ordered rules, `<owner/repo glob>:deny` or `:allow`.

Which repositories guest mode may operate in: OpenCode-permission semantics, so entries evaluate in order, **last match wins**, default **allow**. The repo this workflow runs in (the platform repo) is hard-wired deny: its local instance always owns it, and no rule can re-allow it. Denied repos are skipped and their notification threads are acked (the worker also unsubscribes them), so they stop generating poller runs. Globs use `*` as the wildcard; both sides are case-insensitive (GitHub slugs). Malformed entries are logged and ignored individually (never a total lockout). The worker prefilter and the in-repo gauntlet implement the same rule list (parity is fixture-pinned).

```bash
# deny both deployed repos, guest mode everywhere else
gh variable set GUEST_REPO_RULES -R <owner>/<platform-repo> --body "Owner/MyAgent:deny, Owner/OtherRepo:deny"

# guest mode off everywhere except one repo
gh variable set GUEST_REPO_RULES -R <owner>/<platform-repo> --body "*/*:deny, anomalyco/opencode:allow"

# all your own repos local-only with one entry
gh variable set GUEST_REPO_RULES -R <owner>/<platform-repo> --body "Owner/*:deny"
```

When you install the platform on another repository, add that repository to the deny list (or deny `Owner/*` once), or mentions there will be handled twice: once by the local instance and once by guest mode.

### `OPENSHARE_PASSIVE`
**Default:** `true` (seeded). **Type:** toggle.

`false` disables the passive track entirely: no session export, no snapshot, no encrypted artifact at the end of the run. The passive artifact is the safety net for live sharing (and the only session record when live sharing is off); normally leave it on.

### `OPENSHARE_SNAPSHOT`
**Default:** `auto` (unset). **Type:** enum (`auto`, `always`, `never`).

Controls the stored snapshot artifact. `auto` stores one only when the run has **no live share**: the offline page replaces the live one, and a live share can be read later by the decryptor. `always` also builds and stores a page when a live share exists; that page comes from the worker, and a failed worker fetch falls back to a local build from the exports. Without a live share the page is always built locally from the exports. `never` stores none; the family archive is still uploaded and the decryptor recovers its raw session exports (or reads the live share). A failed snapshot build never fails the run: the archive keeps the raw exports and the reason is recorded. Stored snapshots are short-lived (7 days); the archive is kept for 30 days.

### `SESSION_STATE_KEEP_HISTORY` (optional)
**Default:** unset (superseded archives are pruned). **Type:** boolean.

Unset means the newest archive replaces the previous one for the same lane and thread: after a successful upload the superseded archives are deleted. A stateful lane (thread and compliance) prunes only when its run actually resumed the previous session and its upload carries the workflow envelope, because the newest archive then contains every earlier turn. The stateless guest lane prunes its superseded archives for the same foreign thread after every successful enveloped upload. No lane prunes after a failed upload. Set to `true` to keep them until their 30-day retention expires. Superseded snapshots for the thread are pruned the same way. Pruning is best-effort: `prune-state-artifacts.sh --dry-run` previews it, a listing or delete failure warns, and the 30-day retention remains the backstop.

### `OPENSHARE_BUNDLE_URL`
**Default:** absent (= the released master line of the [OpenShare](https://github.com/Mirrowel/OpenShare) repo). **Type:** URL.

Override for where the OpenShare plugin bundle **and** the passive snapshot tools are fetched from. Set it to the raw `dev`-branch bundle URL while dev is ahead of the released line; delete the variable to return to the self-updating master default. The passive export resolves its channel from the same ref (a `v` tag → exact release, dev → newest prerelease, master → newest stable).

## The label palette

Not a variable. One committed file, `.github/labels.txt`, one line per label (`name|color|class|who|description`), is the whole label system's source: [Agent Bootstrap](workflows/agent-bootstrap.md) seeds GitHub labels from it, and before each home thread turn the workflow fetches the repository's live labels and renders exactly those into the prompt, so the agent applies only what exists and never creates a label. No file means labeling is off. The format, the classes and how to change it: [customization.md](customization.md#the-label-palette).

## Secrets

`Settings → Secrets and variables → Actions → Secrets`. Minimal set: `OPENCODE_CONFIG_JSON` (carrying a `model` field, or with the separate `OPENCODE_MODEL` below) + at least one identity pair.

### `OPENCODE_MODEL`
Main model, `provider/model` (e.g. `anthropic/claude-sonnet-4`). Optional when your config carries a `model` field; when set it overrides that field. Per-agent overrides (above) beat this.

### `OPENCODE_CONFIG_JSON`
Your complete [OpenCode config](https://opencode.ai/docs/config), minified to one line: providers (with models and API keys), `small_model`, agents, MCP servers, the `plugin` array, and the `permission` profile. Start from the committed template `.github/actions/bot-setup/permissions.example.json`: it's a full-config example with a placeholder provider, an MCP entry, and the recommended permission block (an ordered denylist, see [customization.md](customization.md#the-permission-profile)). Plugins that live in a content pack need no entry in it.

```bash
python minify_json_secret.py my-config.json -o my-config.min.json   # RFC 8259-strict minifier (repository root)
gh secret set OPENCODE_CONFIG_JSON -R <owner>/<repo> < my-config.min.json    # bash, macOS, Linux
```
```powershell
Get-Content my-config.min.json | gh secret set OPENCODE_CONFIG_JSON -R <owner>/<repo>   # PowerShell
```

The minifier (`minify_json_secret.py`) reads a file or `-` for stdin, rejects invalid UTF-8 and NaN/Infinity, warns on duplicate object keys and when the minified value exceeds GitHub's 48 KB per-secret limit, and `-o` writes byte-exact UTF-8 with no trailing newline; stdout adds one newline. `--check` validates without emitting JSON, `-q` suppresses the notes, and the exit codes are 0 success, 1 runtime error, 2 usage error.

Runtime lifecycle: written `chmod 600`, every credential leaf inside it (provider API keys, MCP header values, credential-bearing URLs) registered with `::add-mask::` so no later step can echo one, then **deleted seconds after opencode boots** (opencode reads the config once at startup; the cleanup waiter deletes it after boot and an `always()` step removes it on every exit path). bot-setup warns when the secret's permission block drifts from the committed example. The comparison is **effective-verdict based** (`permission-drift.py` in the bot-setup action): opencode evaluates ordered rules last-match-wins, so a deny that exists as a key but is shadowed by a later allow counts as loosened, and a rewritten glob that still covers the example's space counts as intact. Your additions, stricter flips, and reordered-but-equivalent sections stay silent. The warning is count-only (run logs are public) and informational; the secret always wins.

### `OPENCODE_API_KEY` (optional)
API key for the main model's provider, injected as `provider.<main>.options.apiKey`. Redundant when the key lives inside your config (recommended).

### `CONTENT_PACK_TOKEN` (optional)
Token for private content pack sources in [`CONTENT_PACKS`](#content_packs): sent as the git credential for a private repository, or as a Bearer header for a link. It never appears in a URL, a log line or the agent's environment. Unset means public sources only.

### `CONTENT_PACKS_PRIVATE` (optional)
Private archive links for content packs, in the same format as [`CONTENT_PACKS`](#content_packs); its entries follow the variable's. A secret and not a variable on purpose: the run log prints repository variables in clear (see [security.md](security.md#content-packs)). A fork with only public packs never needs it.

```bash
gh secret set CONTENT_PACKS_PRIVATE -R <owner>/<repo>   # paste the link when prompted
```

### Identity pair, at least one of:

| | Secret(s) | Notes |
|---|---|---|
| **Account mode** (recommended) | `ACCOUNT_GH_TOKEN` | Classic PAT of the bot account, `public_repo` for a public repository (`repo` for a private one), and no unrelated scopes. The `workflow` scope is hard-rejected (it would remove GitHub's workflow-push backstop); missing `public_repo`/`repo` fails; a broken token fails fast, never silently falls back. Add `notifications` when enabling cross-repo guest mode; the worker's separate dispatch token needs Contents read/write and Variables read on this repository. |
| **App mode** | `BOT_APP_ID` + `BOT_PRIVATE_KEY` | Full PEM contents including BEGIN/END lines. App permissions: Contents read/write, Issues read/write, Pull requests read/write, Discussions read/write, Commit statuses read/write, Actions read/write; Variables: write if you want Bootstrap to seed via the App. |

Present account token → account mode; else App pair → app mode; else workflows fail with a clear error.

Both may be set. Bot Setup keeps the account active and ignores the App pair, so this is a supported split: the account runs the conversational lanes while the App is reserved for the compliance gate. Add the App's full `name[bot]` login to `BOT_IDENTITIES`; switch the compliance verify job to the App installation token; then set the ruleset required status integration id to the App ID so only that App can satisfy `compliance-check`. The control center exposes the integration id field and reports the split as valid.

### `SESSION_ARTIFACT_PUBKEY` (optional)
RSA **public** key (PEM) sealing the session archive, the snapshot artifact and the summary blob. The current format (`MRB3`) compresses the payload with xz, encrypts it once with AES-256-CBC + HMAC-SHA256, and wraps the content key for the operator (RSA-OAEP); the same file carries a second wrap for the workflow under `SESSION_STATE_KEY`. Without it, the passive track cannot produce encrypted artifacts. One-command setup: `python decrypt_share_link.py setup` generates the pair, offers to set the secret through `gh`, prints the manual steps otherwise, and keeps the private key local. The archive is authenticated before decryption, so a modified file or a wrong key fails instead of producing partial JSON. See [security.md](security.md#encrypted-session-sharing).

### `SESSION_STATE_KEY` (optional, required for resume)
128 hex characters (64 bytes), used by workflows to open the same archive the operator opens with the RSA key. Two envelopes around one payload, not two copies: the state key opens the same bytes as the operator key, and the workflow envelope is what lets a later run restore the session. Generate once and store as a repo secret:

```bash
openssl rand -hex 64 | gh secret set SESSION_STATE_KEY -R <owner>/<repo>
```

Without it the exporter warns and seals the archive for the operator only; the artifacts remain readable but no run can resume from them. Rotate by keeping the old value for the archive retention window (30 days), then replacing it. An archive opened with a wrong or rotated-out key fails authentication; the run falls back to a fresh session and reports why.

### `MAGIC_CONTEXT_CONFIG_JSON` (optional)
Magic Context is armed by a plugin entry, not a variable: add `@cortexkit/opencode-magic-context@<version>` to the `plugin` array inside `OPENCODE_CONFIG_JSON`. Bot Setup detects that entry, stages this config at `~/.config/cortexkit/magic-context.jsonc`, exports the runner's store path, and deletes the file after boot. Remove the plugin entry to turn Magic Context off and return the lanes to native compaction. When the plugin is listed and this secret is missing, Bot Setup fails loudly instead of running Magic Context with defaults.

The source lives gitignored at `magic_context.config.jsonc` (the `custom_providers.json` pattern) and is sealed into the secret. Start from the committed `magic_context.EXAMPLE.jsonc`, the compaction-only shape with a placeholder historian model; the control center's OpenCode screen creates the file from it and seals the secret. To seal by hand:

```bash
jq -c . magic_context.config.jsonc | gh secret set MAGIC_CONTEXT_CONFIG_JSON
```

Compaction-only shape; keep project docs and memory off so a PR checkout cannot feed them. The historian model must be a provider/model available to `OPENCODE_CONFIG_JSON` (the `closedrouter` routes use the private content-pack plugin, same as the main model):

```jsonc
{
  "enabled": true,
  "auto_update": false,
  "compaction": { "enabled": true },
  "system_prompt_injection": { "enabled": true },
  "prompt_surface": { "default": "light" },
  "historian": {
    "disable": false,
    "two_pass": false,
    "opencode": { "model": "provider/cheap-model" }
  },
  "dreamer": { "disable": true, "inject_docs": false },
  "memory": { "enabled": false, "auto_search": { "enabled": false }, "git_commit_indexing": { "enabled": false } },
  "smart_notes": { "enabled": false, "retina_handoff": false },
  "embedding": { "provider": "off" },
  "rerank": { "provider": "off" },
  "caveman_text_compression": { "enabled": false },
  "temporal_awareness": false,
  "commit_cluster_trigger": { "enabled": false },
  "mural": { "enabled": false },
  "keep_subagents": false,
  "fail_closed_blocking": false
}
```

`dreamer.inject_docs` must stay `false`: with it on, the project docs from the checked-out tree enter the prompt, and on a PR that tree is untrusted. The historian's model is the only model cost; a cheap provider model is expected.

### `OPENSHARE_CONFIG_JSON` (optional)
Live session sharing via [OpenShare](https://github.com/Mirrowel/OpenShare): the complete OpenShare plugin config as one JSON object. `.github/plugins/openshare.ci.EXAMPLE.json` (committed) is the annotated template; the filled copy lives gitignored at `.github/plugins/openshare.ci.config.json` and is sealed into the secret:

```bash
jq -c . .github/plugins/openshare.ci.config.json | gh secret set OPENSHARE_CONFIG_JSON
```

Shape highlights (see the EXAMPLE for every key):

```json
{
  "servers": { "https://<your-openshare-worker>": { "token": "osk_scoped_token_here" } },
  "authLogin": "<viewer-login>", "authPassword": "<viewer-password>",
  "ttlHours": 2160, "shareMode": "all",
  "urlFileFormat": "json",
  "meta": { "repo": "${GITHUB_REPOSITORY}", "run": "${GITHUB_RUN_ID}", "lane": "${GITHUB_WORKFLOW}" }
}
```

The EXAMPLE is never loaded; the workflows read only the sealed secret. The template also carries `modelLabel`, `announceStderr` and `urlFile`; leave `urlFile` unset because the workflows pass `OPENSHARE_URL_FILE`.

Use a **scoped** CI token (reaches only its own shares; mint with your user's full token via `POST /api/token {"kind":"scoped"}`). See the [OpenShare CI docs](https://github.com/Mirrowel/OpenShare). The `meta` values interpolate from the runner env, so every share is labeled with repo/run/lane in the worker's admin listing.

When set, bot-setup fetches the released OpenShare plugin bundle from the OpenShare repo, stages it under `~/.mirrobot-plugins/` with this config adjacent, and registers it in the opencode plugin array. Every agent session then streams live to your worker. URLs never touch public logs. **Mid-run**, a background watcher posts the RSA-encrypted share link as a notice annotation (`MRB1.<blob>`) the moment the plugin creates the share; `decrypt_share_link.py` reads that annotation from the run's job (no artifact download) and opens the live page while the session runs. At run end, the passive artifact plus one rendered run summary land as described in [security.md](security.md#encrypted-session-sharing), with the sealed meta collapsed. The bundle download runs in the background with retries spread over a minute, because raw.githubusercontent.com rate-limits hosted runners in bursts; if it still fails, the run goes on without live sharing and says so in a warning. The config file is deleted right after boot, exactly like the opencode config. Absent = plugin dormant: no live sharing, but when `SESSION_ARTIFACT_PUBKEY` is set the passive encrypted session artifact is still produced on every run.

Related variables: [`OPENSHARE_PASSIVE`](#openshare_passive) (opt out of the passive track), [`OPENSHARE_SNAPSHOT`](#openshare_snapshot) (stored snapshot policy) and [`OPENSHARE_BUNDLE_URL`](#openshare_bundle_url) (track the dev branch). Related secrets: [`SESSION_ARTIFACT_PUBKEY`](#session_artifact_pubkey-optional) (operator key) and [`SESSION_STATE_KEY`](#session_state_key-optional-required-for-resume) (workflow resume key).

**Rotation:** share viewer password = edit the gitignored config, re-run the `gh secret set` line above. Token = rotate via the OpenShare API, update the config, re-seal.

## Local session decryptor

`decrypt_share_link.py` is operator tooling, not a workflow knob. It needs Python 3 and `openssl` on PATH; `gh` is optional for repository and token discovery, and `rich` only improves the TUI. Its settings live in `~/.config/mirrobot/config.json`; the interactive settings screen and `python decrypt_share_link.py config set <key> <value>` write that file, and `config show` prints it with the token masked. `MIRROBOT_SHARE_KEY` overrides the private key path.

| Key | Default | Meaning |
|---|---|---|
| `private_key_path` | `~/.config/mirrobot/share-link.pem` | Operator RSA private key |
| `persist` | `false` | Write a decryption log; the file is created only when enabled |
| `log_path` | `~/.config/mirrobot/decryptions.jsonl` | Log destination |
| `session_cache_days` | `30` | Evict saved sessions older than this on each save; `0` keeps them |
| `library_dir` | `sessions/` beside the script | Decrypted archive library |
| `github_token` | empty | Private repositories and artifact downloads |
| `repo` | empty | `owner/name`; otherwise `gh repo` or the git remote |

Besides the interactive menu, `run <id>` inspects one run, `--file <path>` opens a downloaded `.enc` artifact, `--save` writes without opening a browser, `--open` writes and opens it, `library` lists saved sessions, `setup` manages the keypair, and `--self-test` round-trips both formats. `--token` and `--repo` override the saved values for one invocation. The default library is repo-local, and entries older than `session_cache_days` are evicted on the next save; a config still pointing `library_dir` at the pre-2026-11 global cache (`~/.cache/mirrobot/sessions`) migrates to the repo-local default.

## Interaction cheatsheet

| Want | Set |
|---|---|
| Different model per agent | `AGENT_MODELS_JSON` |
| Quieter/cheaper triage | `thread-turn` model, or pause `issue-analysis` |
| Smaller first prompts on noisy repos | `CONTEXT_LIMITS_JSON` |
| Mute another bot entirely | `CONTEXT_IGNORE_AUTHORS` |
| Drop a recurring noise post | `CONTEXT_FILTER_PATTERNS_JSON` (remember: replaces defaults) |
| Stop everything safely | `AGENT_PAUSED=true` |
| Stop just one part (e.g. reviews) | `AGENT_PAUSED_PARTS_JSON` |
| Rename the bot | `BOT_IDENTITIES` + `BOT_TRIGGERS` |
| Give the agent skills, plugins or a CLI | `CONTENT_PACKS` |
| Private plugin | a private content pack: archive link in the `CONTENT_PACKS_PRIVATE` secret (`+ CONTENT_PACK_TOKEN` when the link needs authentication) |
| Live session shares | `OPENSHARE_CONFIG_JSON` (+ `SESSION_ARTIFACT_PUBKEY` for the archive and `SESSION_STATE_KEY` for resume) |
| Agent follows me into other repos | `FOREIGN_MENTIONS_ENABLED` + `FOREIGN_MENTIONS_USERS` + PAT scopes + the worker |
