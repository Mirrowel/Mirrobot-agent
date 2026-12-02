# Scrub Fixture Suite

The batteries. CI enforcement of every machine contract the rest of these docs describe: if a doc says "X always happens," there is a check here that fails when X stops happening.

**Triggers:** `push`/`pull_request` touching anything under `.github/scripts`, `.github/prompts`, `.github/actions`, or `.github/workflows`, plus manual dispatch.
**Executes from:** wherever it runs (CI context), it tests the *checkout's* copy, which on PRs is exactly the risk.

## What runs

1. **`scrub-fixtures.sh`** (586 checks, reported as families):
   - a fixture repository (branches covering a stale base, a direct evil edit, a hidden evil merge, revert-then-hide, platform-sync content and deletion, pre-fork rollback, dev split trust, and the autoload variants) with the actual scrub script run against each, built once per content key and snapshotted into the local template cache (see below);
   - the full taint matrix: direct modify → alarm, modify-then-revert → alarm, evil merge → alarm, stale base → explained note, platform-sync content → explained, rollback-below-fork → alarm, auto-load tampering → the same alarm (one mechanic for `.github` and everything an agent auto-loads);
   - the autoload surface and split-trust matrices: dev-tip doctrine kept silently, dev-intermediate kept with era note, pre-fork rollback removed and quarantined, hostile skills/configs removed, trusted siblings kept, out-of-repo symlink targets never staged into quarantine;
   - graceful degradation: a bare clone with `dev` stripped simulates a deployment without a dev (notice, never fail-closed);
   - workflow contracts as lane matrices: pipefail, pause gates, boot-sentinel and cleanup waiters, stats discipline (no `--models` or `--days`), plugin wiring, content-pack wiring and installer contracts, the public toolchain caches (SDK plus config-plugin packages, no config, auth, binary or state) and boot-report contracts (the raw listing never reaches the log, the boot runs only when a cache missed and beside the extensions), the permission corpus (`permission-check.py`), deny-subset drift scope, bootstrap state-silence, share-filter sentinel, the YAML `#`-comment trap class, the stub-dispatch tripwires;
   - routing matrix, roster transforms, permission matrices (bash/read/edit/write deny patterns, ordered last-match-wins);
   - behavioral scripts against stubs: the posting toolkit in temp repos, `route-comment.sh`, the reaction lifecycle, `handle-mentions.sh`, the label renderer, `link-issue.sh`, `resolve-thread.sh`, `share-filter.sh` against live credential shapes;
   - strict YAML (duplicate-key-rejecting loader) over every workflow and action file.
2. **`prompt-rule-fixtures.sh`** (67 checks), **machine contracts only**:
   - every manifest assembles non-empty;
   - every braced `${VAR}` placeholder in assembled prose is in its renderer's envsubst list, and every listed variable is defined in the dummy environment; the lists are extracted from the workflows and the review kit at run time (single source, nothing duplicated in the battery);
   - a render leaves no unresolved `${VAR}`;
   - the workflow↔prompt marker couplings: tokens the workflows grep out of agent-posted content (the reviewed-SHA footer, the AI-attribution signature) are written by the posting toolkit, and every review mode submits through it. Tokens are extracted from the workflow files, so renaming a marker in workflow + toolkit together stays green;
   - skill delivery mechanics (inline renders and installs nothing; install sweeps stale dirs, honors the skip, namespaces and renders the body; invalid meta, unresolved placeholder, missing render list and missing skill each fail closed);
   - manifest membership for the on-demand sets (opinion/reactions/hierarchy/merge).
3. **`assemble-prompt.sh --verify`**: manifest integrity.

## Assertion families, not assertion piles

`scrub-fixtures.sh` reports by behavior family. A section sets `ROW_MODE=1`, its ordinary `check` calls accumulate
rows, and one `flush_rows "label"` reports the family: green prints the row count, red prints every failing row with
its lane or vector. Adding a lane to a matrix loop is a one-line change; there is no second check to keep in sync.

```
PASS: share: all five lanes keep the session pipe, the summary, the announcer and the passive artifact wired (195 rows)
FAIL: gh api permission matrix (REAL rules, ORDERED, last-match-wins): 23 assertions folded, all must hold
  - perm-gh: repo actions secrets read denied (want deny, got allow)
```

The parallel-capable sections live in functions, so the sequential and `--parallel` paths share one copy of the code:
the parallel path runs each function in a subshell, the sequential path calls it directly, and neither carries a
duplicated body.

## The doctrine: machine contracts, not prose

Prompt text is fully editable end to end, including rules, severity formats, posting recipes, security wording. CI never pins prompt prose. If a rule gets deleted, that is a diff to review (and the review agent scrutinizes `.github` changes with a taint alarm); it is not a CI failure. What CI enforces is what a *machine* depends on: assembly integrity, placeholder completeness, marker couplings, and manifest membership. The prompt battery is deliberately small: `67` checks, no sentence pins.

## Local runs and speed

```
bash .github/scripts/scrub-fixtures.sh                 # full, sequential (what CI runs)
bash .github/scripts/scrub-fixtures.sh --parallel      # background the parallel-capable sections (~3-5 min local)
bash .github/scripts/scrub-fixtures.sh --quick         # skip the git-fixture scenario chains
bash .github/scripts/scrub-fixtures.sh --only <substr> # sections whose header matches the substring (git-fixture deps auto-join)
bash .github/scripts/scrub-fixtures.sh --list          # section inventory
bash .github/scripts/scrub-fixtures.sh --timing        # per-section wall time
bash .github/scripts/prompt-rule-fixtures.sh           # structural battery (~1 min local)
```

**When to run it.** It is a gate, not a scratchpad. While editing, use `--only <section>` (or `--quick`); run the full battery once per finished batch, before a commit that should ship, and in CI. It builds temporary git repositories and archives, so there is no reason to run it after every one-line edit; the fixture template cache already cuts a warm run's writes by about 90%, and `--only` avoids the git-heavy sections entirely.

`--quick` never runs git-fixture sections without the fixture repo. A section needing it either gets it (auto-joined dependency) or is skipped, so nothing executes against your real checkout.

### The template cache

The fixture repo (~25 git operations) builds once per content key, `sha256` over the concatenated contents of `scrub-workspace.sh` and `scrub-fixtures.sh`, and is snapshotted as a tar into `.fixture-cache/` at the repo root (gitignored, machine-local, newest 3 keys kept). Warm runs extract the snapshot and local-clone (sharing git objects), which skips the rebuild and cuts per-run disk writes by ~90%. A known-answer tripwire (the rollback scenario must read ALARM) re-runs on every warm restore; any disagreement deletes the snapshot and reruns cold, so a stale cache can never test green on a lie. `FIXTURES_REBUILD=1` forces a fresh snapshot; deleting `.fixture-cache/` is always safe. CI runners start cold every time and are unaffected. The prompt battery caches raw assemblies under its own content key in the same directory.

## The rule

Behavior changes carry their check changes in the same commit. A red suite after your edit means the suite disagrees with your change; that is the suite doing its job. Either your change is wrong, or the check needs updating *because you decided the behavior should differ*. Both are fine; silently deleting a check is not. New checks must be machine contracts (structure, behavior, coupling), never prose pins. Prefer a row in an existing family over a new one-assertion check.

## When it goes red

Read the failing family first; a folded family prints every failing row below it, each naming the lane, vector or file. Under `--parallel`, each background section logs to its own file and output is merged in order afterward, so a failure still names its rows exactly as in the sequential run.

## When it tests itself

Its own CI run fires on every push touching `.github/scripts`, `.github/prompts`, `.github/actions`, or `.github/workflows`, including changes to this suite, so a broken checker gets caught by itself.
