# Thread lane: prompts and comparison

Rendered from the current sources. These are review artifacts, not committed docs.

| File | What it is | Words |
|---|---|---|
| `standing-orders.md` | The system prompt every home turn receives (security brief + `thread-system`) | 6,029 |
| `turn-pr-first.md` | PR #25's first turn (no session yet): identity, request, full thread | 2,090 |
| `turn-issue-first.md` | Issue #23's first turn: identity, triage request, full thread | 691 |
| `turn-discussion-first.md` | Discussion #5's first turn | 1,229 |
| `turn-delta-example.md` | A resumed PR turn (synthetic, clearly marked content): two queued summons, an edit, a commit, the keep listing | 162 |
| `review-pack.md` | `agentlib-review`, read only when the agent decides to review | 2,447 |

## Before and after

| Before (pre-merge, measured in the trim round) | After |
|---|---|
| Three lanes: `pr-review.yml`, `issue-comment.yml`, `bot-reply.yml`, separate sessions, separate context builders | One `thread-turn.yml`, one session per thread, one context builder (`thread_context.py`) |
| Stateless: every turn rebuilt the thread from scratch | Stateful: the archive carries the session, the Magic Context store, the delta cursor and the keep folder |
| PR review prompt ~6,464 words (with brief, instructions and context), rebuilt every run | Standing orders 6,029 + turn 2,090 first / ~162 delta; the review pack 2,447 is read on demand, not assembled into every prompt |
| Bot reply ~5,109; issue analysis ~4,400 (approx.) | Same standing orders + a 691-word issue turn |
| Review packs 2,390 (first) / 2,301 (follow-up), two files, both assembled by the kit every review | One 2,447-word pack for both types; the type is a field in `meta.txt`; review memory moved to `/tmp/instructions/review-memory.md` |
| Thread context + instructions + diffs inline in the prompt | Timeline in the turn; instruction packs and kit files under `/tmp`; diffs never inlined |
| Separate FIRST/FOLLOW-UP protocols | One protocol that branches on the kit's stated review type |
| `/mirrobot-review` command | Natural language; the request names the job |
| Per-lane concurrency groups (a review and a mention could race) | One group per thread across every entry path, `cancel-in-progress: false` |

The system prompt is larger on purpose: it now carries the whole task catalog
and the operating model and is byte-identical every request, which is the shape
provider prompt caching wants. The review and task packs are read on demand,
so a conversation turn never pays for them.

## Where the old pieces went

| Old | New |
|---|---|
| `mission-review.md`, `review-verdicts.md`, `review-submission.md`, `scope-of-action.md`, `inline:labels` | `agentlib-review` (single pack) |
| `protocol-first.md` + `protocol-followup.md` | `protocol-review.md` (branches on the kit's `review_type`) |
| `previous-reviews` + `agent-review-history` in the review prompt | `/tmp/instructions/review-memory.md`, written by the kit |
| `thread-identity.md` + `trigger-message.md` + `THREAD_CONTEXT` | Turn message: identity, requests, timeline |
| `mission-analyst.md` + `agentlib-manage.md` | `agentlib-manage` pack (triage method + repository management) |
| Review kit summary variable in the prompt | Kit directory pointer in the standing orders; `meta.txt` authoritative |
| `mission-agent.md` | Rewritten as the generalist mission; task catalog + operating model in the system prompt |
| `bot-reply` skill routing block | Standing orders' task table + opencode's own skill listing |

## What the turn looks like

First turn (no cursor):

```
# [THIS THREAD]
PR #25 "…" by @Mirrowel in Mirrowel/Mirrobot-agent
# REQUESTS THAT TRIGGERED THIS TURN
- PR #25 opened by @Mirrowel as a non-draft PR. Review it.
# THREAD FROM THE BEGINNING: PR #25 …
…body, comments, reviews, inline threads, events…
```

Resumed turn:

```
# [THIS THREAD]
…
# REQUESTS THAT TRIGGERED THIS TURN
- @Mirrowel mentioned you at …: "@mirrobot second summon while the run was queued"
- @Mirrowel mentioned you at …: "Edited: …" (edited)
# WHAT HAPPENED SINCE YOUR LAST TURN
…commits, new/edited/deleted comments, reviews, metadata…
# KEEP FOLDER (survives between turns)
- notes/repro.py (312 bytes)
```

Own posts never appear in the delta (compliance reports do). The full snapshot
of the thread is at `/tmp/mirrobot-context/turn.md` every turn, and the
standing orders say so; the prompt itself carries no backup or kit pointers.
