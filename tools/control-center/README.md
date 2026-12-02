# Mirrobot Control Center

One TUI for setting up, checking and maintaining a Mirrobot deployment. It reads the repository it is launched in, edits the OpenCode and OpenShare configs without ever showing a key, writes the Actions secrets, variables, labels, Actions policy and ruleset, and leads with a doctor that points every problem at the screen that fixes it.

**Every save and every apply shows a diff first.** Nothing is written until you confirm it. The default is a dry run: with dry run on, confirming a diff is a preview and writes nothing; the CLI writes only with `--apply`.

![The doctor on the Status screen](../../docs/assets/control-center/dashboard.png)

More screens: [secrets](../../docs/assets/control-center/secrets.png), [variables](../../docs/assets/control-center/variables.png), [OpenCode](../../docs/assets/control-center/opencode.png), [permission profile](../../docs/assets/control-center/opencode-permission.png), [OpenShare](../../docs/assets/control-center/openshare.png), [repo](../../docs/assets/control-center/repo.png), [settings](../../docs/assets/control-center/settings.png), [a diff](../../docs/assets/control-center/diff.png). Captured from a demo workspace.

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
mirrobot-control-center --doctor            # read-only report, no TUI
mirrobot-control-center --apply-all         # show the full plan as a diff and exit
mirrobot-control-center --apply-all --apply # print the diff, ask, then write it (--yes skips the question)
mirrobot-control-center --reset-secrets     # with --apply-all: also re-set secrets that already exist
mirrobot-control-center --init-config       # create control-center.toml
```

`--repo owner/name` targets another repository; it refuses unless `control-center.toml` has a `[profiles."owner/name"]` table for it (see Profiles). `--apply` turns dry run off. `--config path` selects a different config file.

## Screens

| Screen | What it does |
|---|---|
| **Status** | The doctor, failures first. Fix applies a mechanical fix (policy, ruleset, labels) after a diff; Enter opens the screen that owns the check. Review full setup is the whole plan as one diff. |
| **Secrets** | Every secret with its state, source and last update. Set from source, set from prompt, delete. Values are never displayed. |
| **Variables** | Public values with validation. Edit, reset to default, delete. |
| **OpenCode** | The `OPENCODE_CONFIG_JSON` source as a form: models, plugins, instructions, providers and their API keys (hidden), the permission profile with **Use example**, **Add missing example rules** and **Check against the example**, and the Magic Context config. |
| **OpenShare** | The live-sharing config as a form: worker with a connection test, scoped token (mint one with your full token), viewer credentials, TTL, mode, labels, the plugin bundle target. Create from the example, save, seal the secret, or disable live sharing. |
| **Repo** | Labels, Actions policy, ruleset and Bootstrap, each with its live status and a reviewed apply. Two settings files are edited here with a diff: `.github/labels.txt` and `.github/compliance.toml`. |
| **Settings** | `control-center.toml`: repository, dry run, secret reset, file paths, the policy, the ruleset and the variable overrides. |

Keys: `1`-`7` switch screens, `r` refreshes, `a` reviews the full setup, `ctrl+d` runs the doctor, `?` help, `q` quit. In a diff, `y` applies and `esc` cancels.

Prompt parts, rule documents, workflows and scripts are edited in an IDE. The control center is for settings and setup.

## Preservation rules

- **Secrets that are already set are never rewritten by a plain apply.** A secret is written when it is absent, when you set that one secret explicitly, or when `reset_secrets = true` in `control-center.toml` (Settings). A stale file on disk therefore cannot silently replace a live value.
- **`SESSION_STATE_KEY` is never rotated by an apply.** It is generated only when absent. Settings has **Generate state key** for a deliberate rotation; keep the old value for the 30-day archive window.
- **Existing live variables are preserved** unless the name is listed under `[variables]`. This matches Agent Bootstrap's never-overwrite contract.
- **A plan with errors writes nothing.** A source or palette problem stops the plan before the first write.
- The OpenCode and OpenShare files are written minified only after their masked diff is confirmed; provider keys, the scoped token and the viewer password appear as `***`.

## OpenCode screen

`custom_providers.json` holds provider API keys, so it is never shown as text. The screen builds it from fields and writes it back minified.

- **Create from the permissions example** starts a missing file from `.github/actions/bot-setup/permissions.example.json`.
- **Providers**: the table lists id, base URL, models and key state. **Set API key** stages a key for the selected provider (hidden input), **Add provider** adds an id, base URL, key and models. Both are written on Save.
- **Permission profile**: the block as JSON text. **Use example permissions** replaces it with the example; **Add missing example rules** appends the example's missing rules (last-match-wins keeps them effective); **Check against the example** lists every pattern the live profile lets through where the example denies, using the repository's own `permission-drift.py`.
- **Save config** writes the file; **Save + set secrets** also seals `OPENCODE_CONFIG_JSON` and, when the Magic Context text is set, `MAGIC_CONTEXT_CONFIG_JSON`.
- **Magic Context**: `magic_context.config.jsonc` edited as text (it holds model names only), with **Create from the example** from the committed `magic_context.EXAMPLE.jsonc`.

## OpenShare screen

The live plugin config carries the scoped token and the viewer password. The form edits the public fields, keeps extra servers, meta labels and unknown keys, and masks the two secrets in every diff.

- **Test connection** calls the worker's public `/health`; the doctor reports the same result and warns when `ttlHours` exceeds the worker's maximum.
- **Mint a scoped token** asks for your full user token once, posts `{"kind":"scoped"}` to the worker, and puts the returned `osk_` token into the hidden field. The full token is never stored.
- **Save + set secret** writes the file and seals `OPENSHARE_CONFIG_JSON`. **Disable live sharing** deletes that secret.
- **Plugin bundle**: released master (default, deletes `OPENSHARE_BUNDLE_URL`), the official dev branch, or a custom URL.

The admin token, share freeze and the proxy config stay operator files; the tool does not read them.

## Repo screen

- **Seed / repair labels** creates missing labels and repairs color or description drift from `.github/labels.txt`; labels outside the palette are left alone.
- **Apply** on the policy and the ruleset merges: rules the tool does not manage are kept, while the configured workflows, branches, status checks and bypass role replace the old values. Other role bypass actors stay. An unchanged object produces no diff.
- **Dispatch** runs Agent Bootstrap on the default branch.
- **Repository settings files**: the palette and the compliance rule index, validated exactly as `render-labels.sh` and `compliance-rules.py` validate them at run time. Saving writes the checkout; commit and push to deploy.

## Settings

`control-center.toml` is created from `control-center.example.toml`. It holds repository names, file paths, public variable values, the policy and the ruleset. Secret values stay in the files and are read at apply time. Saving preserves unknown keys and comments.

```toml
[flags]
dry_run = true
reset_secrets = false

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

### Profiles

This checkout's palette, compliance files and paths belong to its own repository. To apply them to another repository on purpose, add a profile: **Save as profile for this repository** stores the current settings under `[profiles."owner/repo"]`, and `--repo owner/repo` then loads it. A profile may override `flags`, `paths`, `policy`, `ruleset` and `variables`.

### Identities

`ACCOUNT_GH_TOKEN` (account mode) and `BOT_APP_ID` + `BOT_PRIVATE_KEY` (App mode) may both be set: the account runs the lanes and the App is reserved for the compliance gate. Set **Ruleset required status integration id** to the App ID after the compliance verify job posts as the App; `0` leaves the required check open to any source.

## Doctor

The doctor is read-only. It checks gh auth, the required workflows, the compliance rule index, the Actions policy, the ruleset (required status, App pin, pull request rule, approvals, last-push approval, deletion and force-push protection, bypass role, branches, enforcement), the label palette against the live labels, every secret source, the identity pair, the Magic Context pairing, every live variable against its validator, and the OpenShare worker's health.

## Safety

- Writes go through `gh`; secret and variable values travel on stdin, never as process arguments.
- Secret values are never rendered, logged or written to the config. The OpenCode and OpenShare diffs show `***`.
- Every `gh` call has a timeout; the worker health check and token mint use an 8-second timeout.
- The doctor is read-only.

## Known limits

- The compliance verify job still posts its status with the account token; switching it to the App is a workflow change.
- No bootstrap run watch: the Repo screen dispatches it and reports the run URL when `gh` returns it.
- No OpenShare admin operations (token revoke, share freeze) and no proxy config editing.

## Documentation

- [Configuration](../../docs/configuration.md)
- [Getting started](../../docs/getting-started.md)
- [Security](../../docs/security.md)
- [Workflows](../../docs/workflows/overview.md)
