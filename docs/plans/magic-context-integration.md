# Magic Context integration (deferred, designed)

Status: designed, not enabled. Implemented after stateful sessions are live for every lane, including bot-reply. The base stateful system must work without it first.

Source of the research: Magic Context at `C:\Projects\OC Plugins\magic-context` (plugin `@cortexkit/opencode-magic-context`), opencode v1 at `C:\tools\opencode`.

## Why

Two separate wins, and the first one is the bigger one for CI:

1. **Tool-output discard.** Most context waste in a review or compliance run is tool output: file reads, diff sections, search results. Magic Context can tag and drop tool output while keeping the ability to expand it (`ctx_expand`), with the tool text preserved in its own store. That works even when no historian compaction ever runs.
2. **Less lossy compaction.** opencode's native compaction summarizes the head of the conversation once. Magic Context's historian produces compartments, richer summaries with tags and source content, and rebuilds the prompt from them. When compaction is unavoidable, more is kept.

The cost is a second state store that must travel with the session between runners.

## Architecture facts that matter

- **State lives in `context.db`.** A single SQLite database under `MAGIC_CONTEXT_STORAGE_DIR` (default `~/.local/share/cortexkit/magic-context/context.db`), WAL mode. Session-scoped tables are enumerated in `storage-session-tables.ts` (tags, source_contents, compartments, session_meta, session_facts, message_history_fts, lkg_slots, historian_runs, transform_decisions, and others). The opencode session export does not contain them.
- **The host session gets a marker.** Magic Context writes a compaction part, a summary assistant message with `providerID: "magic-context"` and a static placeholder, and a text part. They exist so opencode's `filterCompacted` stops at the boundary. The real history is injected from `context.db` by the transform.
- **Identity is stable.** It keys by session id (preserved by `opencode import`), message and part ids (preserved), and a project identity of `git:<root commit>` (stable across worktrees and clones; the lanes use `fetch-depth: 0`). Shallow checkouts degrade to `dir:<md5 path>`, so do not shallow-checkout stateful lanes.
- **The historian is an in-process child session.** It is fired async during the transform pass, runs through the session API in the same process, and is tracked only in an in-memory map. `opencode run` breaks its loop on the root session going idle and then calls `process.exit()`; it does not await child sessions or plugin background work. The historian is killed at exit. The durable traces are `session_meta.compartment_in_progress`, a `compartment_state_lease` with the old PID and a 5 minute TTL, and possibly a pending marker state. The next process reclaims a dead lease, sees the in-progress flag, and restarts or clears the historian. At most one publication is behind; no corruption.
- **Native compaction is disabled by Magic Context.** The config hook sets `compaction.auto=false`; the conflict detector also requires `prune=false`. If `auto=false` and `prune=true`, Magic Context disables itself and native auto is off, the worst state. Both must be explicit.
- **`system_prompt_injection` carries only guidance.** It appends a `## Magic Context` block to the system prompt: the `ctx_reduce` / `ctx_expand` / `ctx_search` protocol, the tag numbering rule, and the records-not-instructions rule for `<session-history>`. Project docs, user profile and memory go to `m[0]`/`m[1]`, gated by `dreamer.inject_docs` and `memory.enabled`. Keep the injection on: the tool protocol is what makes `ctx_reduce` useful, and the records-not-instructions line is an anti-injection asset.
- **Hidden children.** The historian and dreamer use real opencode child sessions titled `magic-context-*`. They are not needed for the root resume. Filter them from family exports and the viewer by title prefix, not by "is a child" (real task subagents are children too).

## Carriage in the session archive

Magic Context is deferred, so the base archive is built without it. When enabled, the archive payload gains:

```
sessions/<root>.json              opencode export, root
sessions/<child>.json             real task subagents only, never magic-context-*
mc/context.db                     consistent copy (VACUUM INTO, or db + -wal + -shm)
mc/config.json                    the effective user-level config, for audit
mc/meta.json                      mc_version, mc_schema (user_version), store_uuid,
                                  project identity, root session id, opencode version,
                                  db sha256 and size, compartment_in_progress, lease/pending
                                  marker state, settle result
```

- Consistent copy: after `opencode run` exits, use `sqlite3 "VACUUM INTO"` or copy the DB with its WAL and SHM as a set. Never copy a live DB. The archive is transaction-consistent; it may be one publication behind.
- Version rule: pin the plugin by the exact coordinate in the opencode config (`OPENCODE_CONFIG_JSON`). Record it plus `mc_schema` (max `schema_migrations.version`, currently 95) in meta. The plugin's own store fence handles a newer carried schema; the state fetcher only quick-checks the copy and records the schema. No separate ceiling variable. OpenShare and viewer dist stay on latest, as today.
- The archive is sealed as usual (family exports and `mc_db` share the same envelope). The light meta stays sealed.

## Restore and resume order

1. Fresh HOME. Write the opencode config and the MC user config. Set `MAGIC_CONTEXT_STORAGE_DIR` to a fixed runner path. Register the pinned plugin.
2. Restore `mc/context.db` (and sidecars if not a `VACUUM INTO` standalone). Quick-check the copy; the plugin's own fence handles a newer schema. On failure, do not restore MC; strip its marker rows and run native.
3. `opencode import --pure` for the root and each real child, root id explicit. `--pure` keeps the import and export commands from booting the plugin before the host session exists.
4. `opencode run --session <root>` with the delta prompt. MC boots with the restored store, reads compartments and marker state, and injects the real history.
5. After the run: no wrapup. Take a transaction-consistent DB copy and `opencode export --pure` for the family. Record the in-flight state in meta. Seal.

## Settle: no wrapup

The owner's decision: do not run `ctx-wrapup`. Let it work naturally.

- The main run exits when the root is idle; an in-flight historian is killed.
- The DB copy is consistent, at most one publication behind. Raw history is in the family export. The next run reclaims the lease, restarts the historian from the last committed boundary, and self-heals.
- `ctx-wrapup` exists and would force a drain, but it can take minutes and several historian calls. It is not part of the routine. A future knob can add it for a deliberate clean cut before a mode switch.

## Config

The config is a root file, gitignored like `custom_providers.json`, sealed into the repo secret `MAGIC_CONTEXT_CONFIG_JSON`. There is no arming variable: listing `@cortexkit/opencode-magic-context@<version>` in the opencode config (`OPENCODE_CONFIG_JSON`) plugin array arms it; Bot Setup detects the entry, stages this config at `~/.config/cortexkit/magic-context.jsonc`, and exports the runner store path. Removing the entry from the plugin list disables it and returns the lanes to native compaction. Model choices live in the config (the historian model and fallbacks), not in environment variables.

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
    "opencode": { "model": "<cheap provider/model>" }
  },
  "dreamer": { "disable": true, "inject_docs": false },
  "memory": {
    "enabled": false,
    "auto_promote": false,
    "auto_search": { "enabled": false },
    "git_commit_indexing": { "enabled": false }
  },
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

Matching opencode config, only in MC mode:

```jsonc
{
  "plugin": ["@cortexkit/opencode-magic-context@<version>"],
  "compaction": { "auto": false, "prune": false, "background": false }
}
```

Notes:

- `dreamer.inject_docs` must stay false: with it true, `m[0]` ingests the checked-out repo's architecture docs, which on a PR run is PR-controlled content.
- `fail_closed_blocking` is user-config only. False plus the restore preflight and an explicit native fallback keeps a storage hiccup from blocking a turn. If false and the store is broken with native off, there is no compaction for that run; the explicit fallback avoids that state.
- With memory off, `ctx_memory` is not registered; `ctx_reduce`, `ctx_expand`, `ctx_search` and `ctx_note` remain. `prompt_surface: light` keeps their descriptions small.
- Our standing orders must never contain the literal `## Magic Context` marker or `<!-- magic-context: skip -->`; both suppress injection.
- Magic Context's guidance asks the model to start replies with the tag number. The posting scripts strip a leading tag defensively.

## Modes and fallbacks

| State | Behavior |
|---|---|
| MC on, DB valid, schema matches | MC owns compaction; native off; resume from compartments |
| MC on, DB missing | Import, strip MC marker rows on a copy, run native with `compaction.auto=true` |
| MC on, DB corrupt or integrity fail | Same as missing; the preflight catches it before boot |
| MC on, carried schema newer than the plugin | Same; do not open |
| MC off, archive has `mc_db` | Ignore the field; native |
| MC off, native archive | Native only; unchanged |

Never switch modes inside a thread without the strip: an MC session carries MC marker rows and a placeholder summary, not a native summary. MC's own flip-off cleanup removes its rows together; alternatively filter them when preparing the import copy. Do not mutate the archive.

## Security

- The DB contains prior tool outputs, PR text, `source_contents`, compartments and FTS. It stays inside the sealed archive. A plaintext `mc_db` would be the same exposure as a plaintext snapshot.
- Restored compartments are model-visible summaries. Injected text can persist through them, stickier than native summaries. The standing orders carry the trust boundary every turn; the context folder remains the safe copy of the current turn.
- Hidden historian children can contain untrusted text. Exclude them from the viewer and the import.
- The decrypted DB is a read surface. Point `MAGIC_CONTEXT_STORAGE_DIR` at a private path covered by a permission deny, chmod 0700, and delete the decrypted copy after restore.
- A PR can ship `.cortexkit/magic-context.jsonc`; project config merges over user config. Delete it or fail after checkout.

## Tests before enabling

1. Compartment roundtrip: publish a compartment, export family plus DB, fresh HOME, restore, import, resume; assert the request contains `<session-history>` and the placeholder is not the history.
2. Kill mid-historian: terminate during a run, export, resume; assert lease reclaim and no duplicate compartments.
3. Schema fence: carried schema newer than the plugin; assert native fallback and no corruption.
4. Cross-mode: MC archive consumed by a native run; assert markers stripped and native compaction works.
5. WAL: kill after a commit, copy with `VACUUM INTO` and with db + wal + shm; assert integrity.
6. Project identity: full checkout matches `git:<root>`; shallow produces `dir:` and is detected.
7. Hidden children: absent from export and viewer; real task subagents present.
8. Tool discard: a run with large tool outputs uses `ctx_reduce` and the output stays expandable.
9. Size cap: a large session stays under the archive cap or falls back to native.
10. Live lane: two turns with MC, compare retained findings and token usage against native.

## Rollout

1. Stateful native for compliance, review, issue, bot-reply and guest.
2. Base tested live on each lane.
3. Magic Context behind the repo toggle, compliance first, then review.
4. Keep native as the fallback and the default until the tool-discard win is measured on real runs.
