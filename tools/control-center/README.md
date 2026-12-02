# Mirrobot Control Center

One TUI for setting up, checking and maintaining a Mirrobot deployment. It reads the repository it is launched in, resolves the file-backed secrets, edits `control-center.toml`, and writes the Actions secrets, variables, labels, Actions policy and ruleset.

The default is a dry run. The TUI writes only after dry run is off and you confirm; the CLI writes only when `--apply` is passed.

## Run

`uv` is the recommended runner:

```bash
uv run --project tools/control-center mirrobot-control-center
```

Without `uv`:

```bash
cd tools/control-center
python -m venv .venv
# Windows
.venv\Scripts\pip install -e .
.venv\Scripts\mirrobot-control-center
# POSIX
.venv/bin/pip install -e .
.venv/bin/mirrobot-control-center
```

Commands:

```bash
mirrobot-control-center --doctor          # read-only report, no TUI
mirrobot-control-center --apply-all       # plan the whole setup; add --apply to write it
mirrobot-control-center --init-config     # create control-center.toml
```

`--repo owner/name` overrides the detected repository. `--apply` turns dry run off for the TUI and the CLI. `--config path` selects a different config file.

## Configuration

The config lives in the repository root as `control-center.toml`, created from `control-center.example.toml`:

```bash
mirrobot-control-center --init-config
```

It holds repository names, file paths, public variable values, the policy values and the ruleset values. Secret values stay in the files below and are read at apply time; the `[values]` table is legacy input and is removed on save. The file is gitignored. Saving preserves unknown keys and comments; only the known fields are edited.

```toml
[flags]
dry_run = true

[paths]
custom_providers = "custom_providers.json"
magic_context = "magic_context.config.jsonc"
openshare = ".github/plugins/openshare.ci.config.json"
bot_token = "token.txt"
bot_private_key = ""
artifact_pubkey = ""
state_key = ""

[policy]
name = "Allow pull_request_target for agent PR triggers"
workflows = [".github/workflows/pr-review-trigger.yml", ".github/workflows/compliance-gate.yml"]
allowed_events = ["pull_request_target"]
enforcement = "active"

[ruleset]
name = "Base branch protection"
branches = ["~DEFAULT_BRANCH", "refs/heads/main", "refs/heads/dev"]
required_status_checks = ["compliance-check"]
required_approvals = 0
bypass_role = 5
required_status_integration_id = 0
enforcement = "active"

[variables]
# Name = "value" overrides a live variable on apply.
```

## Screens

- **Dashboard**: repository, root, dry-run state, how many secrets and variables are set.
- **Secrets**: every secret with its state and source. Values are never displayed.
- **Variables**: public values, editable one at a time, validated before writing.
- **Sources**: each file-backed secret, its path and validation state.
- **Doctor**: the read-only setup checks, each with a fix hint and, where the fix is safe, a **Fix selected** action for the policy, ruleset or label drift.
- **Repo**: label seeding and drift repair, the Actions policy, the ruleset and Agent Bootstrap.
- **OpenShare**: the live-sharing editor: worker, scoped token, viewer credentials, TTL, mode, model label, meta, the starter config, the secret and the bundle target.
- **Files**: the public configuration editor for the label palette, the compliance rule index and documents, and the agent prompt parts and security briefs.
- **Settings**: the config editor: repository, dry run, every file path, the policy, the ruleset and the variable overrides.
- **Help**: the documentation map.

`r` refreshes, `ctrl+d` runs the doctor, `a` applies (a confirmation appears when not in dry run), `q` quits. Buttons act on the selected row; Enter opens the prompt/edit for the selected secret or variable.

## What it manages

**Secrets**: `OPENCODE_CONFIG_JSON`, `OPENCODE_MODEL`, `OPENCODE_API_KEY`, the identity pair (`ACCOUNT_GH_TOKEN` or `BOT_APP_ID` + `BOT_PRIVATE_KEY`), `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN`, `MAGIC_CONTEXT_CONFIG_JSON`, `OPENSHARE_CONFIG_JSON`, `SESSION_ARTIFACT_PUBKEY` and `SESSION_STATE_KEY`.

**Variables**: the 20 documented variables from `docs/configuration.md`, including `CONTENT_PACKS`, `OPENSHARE_PASSIVE`, `OPENSHARE_SNAPSHOT`, `OPENSHARE_BUNDLE_URL`, `GUEST_REPO_RULES`, `BOT_IDENTITIES` and `SESSION_STATE_KEEP_HISTORY`.

**Repository settings**: the `.github/labels.txt` palette (create missing labels and repair color/description drift), the Actions event policy, the branch ruleset and the Agent Bootstrap dispatch.

**OpenShare**: `OPENSHARE_CONFIG_JSON`, `OPENSHARE_BUNDLE_URL`, `OPENSHARE_PASSIVE`, `OPENSHARE_SNAPSHOT`, and a starter config copied from the committed example.

**Public files**: the label palette, `.github/compliance.toml` and its rule documents, the agent prompt parts and both security briefs.

## Apply behavior

- Existing live variables are **preserved**. A variable is written only when it is absent or when its name is listed under `[variables]`. This matches Agent Bootstrap's never-overwrite contract.
- A policy or ruleset that already exists is merged: rules the tool does not manage are kept, while the configured workflows, branches, status checks, bypass role and required-status integration id replace the old values.
- Labels are created when missing and repaired when the color or description differs; labels outside the palette are left alone.
- `SESSION_STATE_KEY` is never rotated by a plain apply. It is generated only when absent. To rotate it, use **Generate state key**, a state key file in Settings, or the prompt; keep the old value for the 30-day archive window.
- A source or palette resolution error stops the apply before the first write; a single failed write later is reported and the remaining groups continue.
- The TUI apply and Repo buttons ask for confirmation when dry run is off.

## Identities

`ACCOUNT_GH_TOKEN` (account mode) and `BOT_APP_ID` + `BOT_PRIVATE_KEY` (App mode) are alternatives for one identity, but setting both is valid and useful: the account can run the conversational lanes while the App is reserved for the compliance gate. The doctor treats both as a supported split. To make GitHub enforce it, set **Ruleset required status integration id** to the App ID after the compliance verify job is switched to the App token; `0` leaves the required check open to any source.

## OpenShare

The OpenShare screen edits the live plugin config without ever showing the token or viewer password:

- **Worker URL** and **scoped token** (`osk_...`) for the worker from [Mirrowel/OpenShare](https://github.com/Mirrowel/OpenShare); the token reaches only its own shares.
- **Viewer login/password** gate every share.
- **TTL hours**, **share mode** (`all`/`manual`), **model label**, **announce on stderr** and the **meta** repo/run/lane labels.
- **Write starter config** copies `.github/plugins/openshare.ci.EXAMPLE.json` to the gitignored config path; **Save config** writes the file; **Save + set secret** also seals it into `OPENSHARE_CONFIG_JSON`.
- **Bundle target**: blank uses the released master line; the official dev URL is `raw.githubusercontent.com/Mirrowel/OpenShare/dev/share-plugin/ci/openshare.js`; a custom URL is allowed. Applying it sets or clears `OPENSHARE_BUNDLE_URL`.

Passive archives and snapshots are controlled from Variables (`OPENSHARE_PASSIVE`, `OPENSHARE_SNAPSHOT`). The OpenShare admin and proxy configs are operator files; the tool does not read or render them.

## Files

The Files screen edits the public sources that need to stay consistent:

- `.github/labels.txt` is the single label source; after saving, **Repair live labels** updates GitHub.
- `.github/compliance.toml` names and scopes the rule documents; the screen also lists each rule file for editing, and saving validates that every path exists and stays inside the repository.
- `.github/prompts/parts/*.md` and the two security briefs are the agent's standing instructions; they are listed for editing and saved as plain text.

Saving writes the local checkout. Commit and push the files to deploy them; the compliance workflow reads them from the default branch.

## Secret sources

| Secret | Source |
|---|---|
| `OPENCODE_CONFIG_JSON` | `custom_providers.json`, minified, validated, and checked against `permissions.example.json` |
| `MAGIC_CONTEXT_CONFIG_JSON` | `magic_context.config.jsonc`, JSONC comments removed and minified |
| `OPENSHARE_CONFIG_JSON` | `.github/plugins/openshare.ci.config.json`, minified |
| `ACCOUNT_GH_TOKEN` | `token.txt`, format-checked |
| `BOT_PRIVATE_KEY` | a PEM file, or the multi-line prompt |
| `SESSION_ARTIFACT_PUBKEY` | a PEM file, or `decrypt_share_link.py setup` |
| `SESSION_STATE_KEY` | a state key file, a prompted value, or generated only when absent |

`OPENCODE_MODEL`, `OPENCODE_API_KEY`, `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN` and `BOT_APP_ID` are prompted on demand. A file-backed secret can also be set from the prompt; Apply re-reads the file when it exists.

## Doctor

The doctor checks gh auth, the required workflows, the Actions policy, the ruleset (name, pull_request rule, required check, branches, integration id, enforcement), the label palette, every secret source, the identity pair, the Magic Context secret pairing, and every live variable against its catalog validator. It never writes. **Fix selected** applies the policy, ruleset or label repair when the selected check offers one; the other checks link to the screen that owns the value.

## Safety

- Writes go through `gh`; secret and variable values travel on stdin, never as process arguments.
- Secret values are never rendered in the TUI, written to the config or written to a log.
- Secret inputs are password fields or a transient modal; values never enter a table or the config.
- Every `gh` call has a timeout.
- The doctor is read-only.

## Known limits

- No per-repository profiles: `--repo` changes the target but the local paths, labels, policy and ruleset still come from the current checkout.
- No OpenShare keypair generation; use `decrypt_share_link.py setup`.
- The compliance verify job still posts its status with the account token; the App identity and the ruleset integration id are ready, but switching the job is a separate workflow change.
- No bootstrap run watch: the Repo screen dispatches it and prints the run URL when `gh` returns it.
- No separate config-lint command; Settings and Files validate on save and the doctor checks the live state.
- The initial refresh and an apply run synchronously; a very slow network can freeze the TUI briefly.

## Documentation

- [Configuration](../../docs/configuration.md)
- [Getting started](../../docs/getting-started.md)
- [Security](../../docs/security.md)
- [Workflows](../../docs/workflows/overview.md)
- [Design](../../docs/design.md)
