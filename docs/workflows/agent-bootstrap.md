# Agent Bootstrap

One-dispatch setup: makes the platform's control panel *exist*.

**Triggers:** `workflow_dispatch` only; summoning requires write access, so arbitrary users cannot invoke it.
**Executes from:** the dispatch ref, normally the default branch. **Permissions: `{}`** (it grants GITHUB_TOKEN nothing).

## What it does

Seeds eleven **variables** with their safe defaults or prefilled templates:

| Variable | Seeded value |
|---|---|
| `AGENT_PAUSED` | `false` |
| `AGENT_PAUSED_PARTS_JSON` | `{"pr-review":false,"bot-reply":false,"bot-reply-guest":false,"compliance-check":false,"issue-analysis":false}` |
| `AGENT_MODELS_JSON` | `{"thread-turn":{"model":"","fast":""},"bot-reply-guest":{"model":"","fast":""},"compliance-check":{"model":"","fast":""}}` |
| `BOT_IDENTITIES` | Account mode: the `/user` login. App mode: `mirrobot-agent, mirrobot-agent[bot]`. |
| `BOT_TRIGGERS` | `mirrobot, mirrobot-agent` |
| `CONTEXT_LIMITS_JSON` | `{"comments":30,"reviews":15,"own-reviews":5,"threads-per-review":25,"thread-comments":10,"orphan-threads":20,"orphan-thread-comments":10,"discussion-threads":40,"discussion-replies":30,"body-chars":4000}` |
| `CONTEXT_FILTER_PATTERNS_JSON` | The baked AI-reviewer noise pattern list (13 regexes), not `[]`. |
| `FOREIGN_MENTIONS_ENABLED` | `false` |
| `ELEVATED_REVIEWS_COUNT` | `1` |
| `OPENSHARE_PASSIVE` | `true` |
| `OPEN_TRIGGERING` | `true` |

The seeded `AGENT_MODELS_JSON` template spells the guest key `bot-reply-guest`, but the guest lane reads `bot-reply`; put a guest override under `bot-reply`.

`OPENSHARE_BUNDLE_URL`, `GUEST_REPO_RULES` and `CONTENT_PACKS` are deliberately NOT seeded (absence is their documented default); the run summary's manual commands show how to set them. The optional `REVIEW_DRAFT_PRS`, `OPENSHARE_SNAPSHOT` and `SESSION_STATE_KEEP_HISTORY` are also left absent, with their documented defaults.

Then it seeds the **label palette** from one file, `.github/labels.txt` on the default branch, read through the API (create-if-missing, same never-overwrite contract). A live label whose color or description differs from the file is named in a notice and left alone: the file is the source, the repository is never rewritten. No file means labeling is off.

Then it writes a **static checklist** into the run summary: the variable and secret reference, the label table (generated from the same palette file), and copy-paste `gh variable set` commands as the manual fallback.

Deliberately **not** created: the three empty-default variables (`CONTEXT_IGNORE_AUTHORS`, `TRUSTED_AGENT_USERS`, `FOREIGN_MENTIONS_USERS`). GitHub variables cannot hold empty values (the API rejects empty values with a 422, verified against a live run) and absence already means empty everywhere. Set them only when you have content.

## The token reality

GITHUB_TOKEN **cannot** reach the Actions variables API (even with `actions: write` it 403s with "Resource not accessible by integration"; the endpoint is reserved for user/installation tokens, verified against two live runs). So seeding authenticates with the repo's existing **bot identity**: `ACCOUNT_GH_TOKEN` when present, else the App installation token (the App needs its *Variables: write* permission granted). With neither, the workflow still succeeds and prints the manual commands instead. A token that exists but lacks access makes the seeding step fail; no existing value is modified.

## State-silence

Logs and summary never reveal which variables or secrets exist, are missing, or hold what. Per-variable outcomes are never printed; the summary is static (the label table comes from the committed palette file), so it reveals no live state. (It also *cannot* probe: the secrets API needs a user token no workflow here holds.) Re-running is always safe: existing values are left byte-for-byte intact, only absent ones are created.

## When it goes red

The seeding step failed with the bot token (usual cause: App without Variables:write). No values were modified; the summary carries the manual path. A malformed `.github/labels.txt` also fails the run, before any label is touched.

## Testing it

Run it twice. First run: variables appear. Second run: instant success, zero changes; that is the never-overwrite contract working.
