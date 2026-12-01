# Agent Router

The single comment-trigger entrypoint. Every `issue_comment[created]` event in the repository hits this workflow and nothing else — and since the discussions extension, every `discussion_comment[created]` and `discussion[created]` (new-discussion body mention) hits its sibling `route_discussion` job in the same file.

**Triggers:** `issue_comment [created]`, `discussion_comment [created]`, `discussion [created]`.
**Executes from:** the default branch, always.
**Permissions:** `contents: read` (one sparse checkout of the shared routing script), `actions: write` (dispatching targets).

## Why it exists

Before the router, every comment event fired *three* agent workflows, of which at most one proceeded, the rest skipped, but each still produced a visible run. One comment = three runs of noise. The router parses once and dispatches exactly one target per match.

## The decision matrix

Parsed by the shared script `.github/scripts/route-comment.sh` (the same script the workflows re-run for validation, so routing semantics cannot drift between copies). The matrix is **derived from trigger stems**: `bot-config.sh` resolves `BOT_TRIGGERS` (variable → identity-derived → the stock mirrobot words) into `BOT_TRIGGER_STEMS`, and every stem matches:

| Comment contains (any stem) | Dispatches |
|---|---|
| `/stem-check` or `/stem_check` (on a PR) | **Compliance Check** |
| `@stem` (loose match, substrings match too, same as the original guards) | **Thread Turn** |
| none of these | nothing |

Stock example: stems `mirrobot, mirrobot-agent` → `/mirrobot-check`, `@mirrobot`, `@mirrobot-agent` all route. A review is a request in natural language ("please review this"); the old `/stem-review` command is retired. A paused part is skipped with a logged notice; compound comments dispatch **all** matches.

Guards: comments authored by any `[bot]` identity never start the job (platform-level `if`); comments authored by the agent's own *resolved identity* (membership check in the routing step, no hardcoded login enumeration, renames need no edit) exit quietly with a notice. The pause switch (`AGENT_PAUSED=true`) gates the whole job; `AGENT_PAUSED_PARTS_JSON` gates individual targets pre-dispatch.

Each dispatch passes **only a comment id**; the target re-fetches the comment, thread, and context from the API itself. Nothing about the event payload is trusted downstream, and the trust lines the target prints ("requested by ...") are derived from that re-fetch.

## When it goes red

Dispatch failures after retries (target workflow renamed/disabled, the matrix above and the workflow filenames must stay in sync), or the script checkout failing. A skipped run = not a routed comment or paused, expected and quiet (the router never runs for non-matching comments; the `if` fails before the job starts).

## Testing it

Comment `@mirrobot hi` and `/mirrobot-check` in one comment on a PR and watch two dispatches fire; comment on an issue and watch only the thread turn fire; check the run-name of each dispatched target, it names the comment that caused it.
