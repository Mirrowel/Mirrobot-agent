# Mirrobot Control Center

One TUI for setting up, checking and maintaining a Mirrobot deployment. It reads the repository it is launched in, resolves the file-backed secrets, and writes the Actions secrets, variables, labels, Actions policy and ruleset.

The default is a dry run. Nothing reaches GitHub until you turn dry run off.

## Run

`uv` is the recommended runner:

```bash
uv run --project tools/control-center mirrobot-control-center
```

Without `uv`:

```bash
cd tools/control-center
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/mirrobot-control-center
```

The commands work from any clone of a Mirrobot deployment:

```bash
mirrobot-control-center --doctor          # read-only report, no TUI
mirrobot-control-center --apply-all       # apply everything
mirrobot-control-center --init-config     # create control-center.toml
```

`--repo owner/name` overrides the detected repository. `--apply` turns dry run off for the TUI and the CLI.

## Configuration

The config lives in the repository root as `control-center.toml`, created from `control-center.example.toml`:

```bash
mirrobot-control-center --init-config
```

It holds only repository names, file paths, public variable values and repo-settings values. Secret values stay in the files below and are read at apply time. The file is gitignored.

```toml
[flags]
dry_run = true

[paths]
custom_providers = "custom_providers.json"
magic_context = "magic_context.config.jsonc"
openshare = ".github/plugins/openshare.ci.config.json"
bot_token = "token.txt"
artifact_pubkey = ""
state_key = ""
```

## Screens

- **Dashboard**: repository, root, dry-run state, how many secrets and variables are set.
- **Secrets**: every secret with its state and source. Values are never displayed.
- **Variables**: public values, editable one at a time.
- **Sources**: each file-backed secret, its path and validation state.
- **Doctor**: the read-only setup checks with a fix hint for every warning or failure.
- **Repo**: label seeding, the Actions policy, the ruleset and Agent Bootstrap.
- **Help**: the repository documentation map.

`r` refreshes, `d` runs the doctor, `a` previews the full apply, `q` quits.

## What it manages

**Secrets**: `OPENCODE_CONFIG_JSON`, `OPENCODE_MODEL`, `OPENCODE_API_KEY`, the identity pair (`ACCOUNT_GH_TOKEN` or `BOT_APP_ID` + `BOT_PRIVATE_KEY`), `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN`, `MAGIC_CONTEXT_CONFIG_JSON`, `OPENSHARE_CONFIG_JSON`, `SESSION_ARTIFACT_PUBKEY` and `SESSION_STATE_KEY`.

**Variables**: the 20 documented variables from `docs/configuration.md`, including `CONTENT_PACKS`, `OPENSHARE_PASSIVE`, `OPENSHARE_SNAPSHOT`, `OPENSHARE_BUNDLE_URL`, `GUEST_REPO_RULES` and `SESSION_STATE_KEEP_HISTORY`.

**Repository settings**: the `.github/labels.txt` palette (create-if-missing), the Actions event policy that allows `pull_request_target` for the two PR-event workflows on public repositories, the branch ruleset that requires `compliance-check`, and the Agent Bootstrap dispatch.

## Secret sources

| Secret | Source |
|---|---|
| `OPENCODE_CONFIG_JSON` | `custom_providers.json`, minified and validated |
| `MAGIC_CONTEXT_CONFIG_JSON` | `magic_context.config.jsonc`, JSONC comments removed and minified |
| `OPENSHARE_CONFIG_JSON` | `.github/plugins/openshare.ci.config.json`, minified |
| `ACCOUNT_GH_TOKEN` | `token.txt` |
| `BOT_PRIVATE_KEY` | a PEM file or the prompt |
| `SESSION_ARTIFACT_PUBKEY` | a PEM file, or `decrypt_share_link.py setup` |
| `SESSION_STATE_KEY` | generated 128 hex characters, or a prompted value |

`OPENCODE_MODEL`, `OPENCODE_API_KEY`, `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN`, `BOT_APP_ID` and an alternate `BOT_PRIVATE_KEY` are prompted on demand.

## Safety

- Writes go through `gh`; secret and variable values travel on stdin, never as process arguments.
- Secret values are never rendered in the TUI, written to the config or written to a log.
- Every apply is a dry run until `dry_run = false` in the config or `--apply` is passed.
- The doctor is read-only.
- Apply actions are grouped: secrets and variables first, then labels, then the policy, then the ruleset. The bootstrap is a separate button.

## Documentation

- [Configuration](../docs/configuration.md)
- [Getting started](../docs/getting-started.md)
- [Security](../docs/security.md)
- [Workflows](../docs/workflows/overview.md)
- [Design](../docs/design.md)
