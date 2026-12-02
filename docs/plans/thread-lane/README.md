# Thread lane: before and after

This folder is a historical snapshot of the rendered prompts after the first
production runs and their follow-up fixes (2026-12-01), plus the live evidence
from those runs. It is reference material, not a fixture: the sources under
`.github/prompts/`, `.github/scripts/thread_context.py` and
`.github/workflows/thread-turn.yml` are the truth. Current behavior below was
checked against those files on 2026-12-02.

The `turn-*.md` files are captures generated from those live runs, not fixtures.
They were not regenerated after the later context changes; see the stale-artifact
note at the end.

## What changed

Before (retired): three workflows (`pr-review.yml`, `issue-comment.yml`,
`bot-reply.yml`) ran stateless sessions, each with its own prompt assembled per
run. Every review carried the whole review protocol inline; every issue carried
the triage protocol; every mention carried the conversational prompt. The same
PR could be reviewed, discussed and triaged by three sessions that did not know
each other.

After: one executor workflow (`thread-turn.yml`) runs **one persistent session
per home thread** (issue, PR or discussion). Thin trigger workflows decide
whether to dispatch it: `agent-router.yml` for comments and discussions,
`pr-review-trigger.yml` for PR lifecycle and push events,
`review-comment-trigger.yml` for inline review comments, and
`review-comment-bridge.yml` as the fork fallback. The system prompt is one
rendered file of standing orders. The user message is a generated turn: the
thread identity, every summon since the last turn, what changed since the last
turn, and the keep-folder listing. Job rigor moved to instruction packs
(`agentlib-review`, `agentlib-manage`, `agentlib-investigate`,
`agentlib-contribute`, `agentlib-cross-repo`, `agentlib-merge`) and skills,
read on demand. The guest lane (`bot-reply-guest.yml`) stays separate and
stateless.

## Prompt sizes (words)

Word counts measure the captured prompt text, not the snapshot notes added to
the files. All captures date from 2026-12-01 and are historical; see the
stale-artifact note at the end.

| Piece | Words | When |
|---|---|---|
| `standing-orders.md` | 6,083 | every turn; mostly identical, with the requester/trust/roster lines, label palette and identity substitutions filled per run |
| `turn-issue-first.md` | 928 | issue triage, first turn |
| `turn-pr-first.md` | 1,122 | PR review, first turn (full thread) |
| `turn-pr-delta.md` | 109 | a later PR turn (delta only) |
| `turn-discussion-first.md` | 373 | discussion, first turn |
| `review-pack.md` | 2,472 | assembled for PR turns; read when the agent takes on a review |
| `review-memory-pr28.md` | 728 | assembled with the review pack; read when past feedback matters |

Counts are the captured files' word counts with the snapshot notes excluded.
The live review pack and review memory are generated on every PR turn; a
conversational turn reads them only when past feedback matters.

For comparison, the old lanes' fully assembled prompts measured: PR review
6,464, bot-reply 5,109, guest 4,423, issue analysis about 4,600 words, with the
review protocol always inline.

The static block is larger than the old bot-reply prompt because it now carries
the generalist mission, the operating model and the installed skill catalog
(descriptions; skill bodies load on demand). The
turn itself is small, and later turns shrink to the delta: the five-turn PR
above pays the full thread once, then 109 words per turn plus the delta, where
the old lane paid a fresh 6.4k-word review prompt every time. The review pack is
loaded only on review turns, so a conversational turn on the same thread never
pays for it.

## Where the old pieces went

| Old | New |
|---|---|
| `mission-review.md`, `review-verdicts.md`, `review-submission.md`, `scope-of-action.md`, `inline:labels` | one `agentlib-review` manifest (the same parts, assembled together) |
| `protocol-first.md` + `protocol-followup.md` | `protocol-review.md` (branches on the kit's `review_type`) |
| `previous-reviews` + `agent-review-history` in the review prompt | `/tmp/instructions/review-memory.md`, written by the kit |
| `thread-identity.md` + `trigger-message.md` + `THREAD_CONTEXT` | Generated turn message; `thread-identity.md` remains its template, while `trigger-message.md` and `THREAD_CONTEXT` now serve the guest lane |
| `mission-analyst.md` + `agentlib-manage.md` | `agentlib-manage` pack (triage mission + repository management) |
| Review kit summary variable in the prompt | Kit directory pointer in the standing orders; `meta.txt` authoritative |
| `mission-agent.md` | Rewritten as the generalist mission; task catalog + operating model in the system prompt |
| `bot-reply` skill routing block | Standing orders' task table + opencode's own skill listing |
| Three home lanes and three context builders | One `thread-turn.yml` executor, thin trigger workflows, and one `thread_context.py`; the guest lane keeps its own workflow |
| Separate FIRST/FOLLOW-UP protocols | One protocol that branches on the kit's stated review type |
| Retired `/mirrobot-review` command | Natural language; the request names the job. `/mirrobot-check` still dispatches the separate compliance lane |

## The turn message

```
# [THIS THREAD]
You are the agent in this thread; you speak here as the bot.
PR #28 "..." by @Mirrowel in Mirrowel/Mirrobot-agent

# [WHO IS ASKING]
Requester: @Mirrowel. GitHub author association: OWNER (verified by GitHub). Trusted requester.

# REQUESTS THAT TRIGGERED THIS TURN
- New commits were pushed to PR #28 (head ef11c2a), ... automatic re-review.
- [id 7297336452] @Mirrowel mentioned you at ...: "@mirrobot-agent please re-review this PR ..."

# WHAT HAPPENED SINCE YOUR LAST TURN
Your last turn: ... Full snapshot: /tmp/mirrobot-context/turn.md
## Commits
- head moved `4105848` -> `ef11c2a` (1 new commit)
## New comments
- [id 7297336452] @Mirrowel at ...: (the request above)
```

The prompt carries the requests block and the timeline block shown above. The
full snapshot of the same turn, including the whole thread on a first turn, is
at `/tmp/mirrobot-context/turn.md`. Current comment and discussion request
lines carry the author's GitHub association in parentheses; the excerpt above
is the 2026-12-01 capture. Diffs are never inlined: the review kit writes them
under `/tmp/kit/<pr>/` and `meta.txt` states the review type, head and paths.

## State, keep folder, concurrency

- One archive per thread, MRB3 sealed, 30 days. A successful upload that
  continues the same session prunes the thread's superseded archives (unless
  `SESSION_STATE_KEEP_HISTORY=true`); a failed upload or a fresh fallback
  prunes nothing. The archive carries the session family, the Magic Context
  store when the plugin is loaded, the delta cursor and the keep folder.
- `/tmp/mirrobot-keep/` is the only workspace path that survives a turn; the
  archive carries it (256 KB per file, 1 MB total, over-cap files dropped with
  a warning).
- One concurrency group per thread across every entry path, no cancellation.
  The live run below shows two mentions arriving together: the first turn's
  prompt listed both, the second restored the first turn's archive and keep
  file.

## Live evidence (2026-12-01)

These run ids and results are the 2026-12-01 record; later runs are not
reflected.

| Scenario | Run | Result |
|---|---|---|
| Issue #27 opened (triage) | 46546901817 | fresh session, full timeline, ack + report, labels, 80 KB archive |
| Issue #27 mention | 46547709223 | restored session `ses_dd0f5263...`, cursor present, delta (4 items), reply, old archive pruned |
| PR #28 opened (review) | 46548084656 | kit FIRST, checkout pinned to the reviewed head, review posted, footer verified at the head |
| PR #28 push (sync) | 46548661736 | restored session, delta, FOLLOW-UP APPROVED, no ack, new SHA marker |
| PR #28 inline mention #1 | 46549011954 | restored, in-thread reply; run failed when the review-footer verifier wrongly ran on a non-review turn |
| PR #28 inline mention #2 | 46550506924 | after the verifier fix: green, in-thread reply, same session |
| PR #28 natural-language re-review | 46552212146 | the agent declined a duplicate review (head unchanged, already approved) and named the existing review |
| Discussion #29 created | 46550896075 | fresh discussion session, reply in the discussion |
| Discussion #29 follow-up comment | 46551197739 | restored `disc-29`, delta, nested reply |
| Two issue #27 mentions (concurrency) | 46551538848, 46551546107 | one ran, one was pending; first prompt carried 2 requests; keep file archived (10 B) then restored |
| Keep-folder round trip | 46551538848 -> 46551546107 | `probe.txt` written in turn one, restored and named in turn two |

## Known limits

- Resolved and outdated inline review threads are hidden from the turn timeline
  and reported only as a count. The thread a summon arrived in is always shown.
  Review memory keeps resolved, outdated and hidden comments marked as such and
  filters the older-review block.
- Archives written by the retired home lanes (`state-review-*`, `state-reply-*`,
  `state-issue-*`) are not read by lane `thread`; every existing thread starts
  with one full-context turn. They expire in 30 days.
- The guest lane (`bot-reply-guest.yml`) is separate and still stateless. It
  exports passive artifacts for the operator but does not restore a session; it
  now also handles foreign discussions.
- Draft PRs are reviewed on opened, ready-for-review, reopened and
  review-requested events only with `REVIEW_DRAFT_PRS=true`; pushes still need
  `Agent Monitored`.
- The keep folder is a convenience store, not durable storage: over-cap files
  are dropped with a warning, and credentials are forbidden.
- The trust line names the trigger's author (on an automated trigger, the
  actor who caused it); a queued summon from someone else is listed in the
  requests with its association but does not get its own trust line.

## Stale generated artifacts

`turn-issue-first.md`, `turn-pr-first.md`, `turn-pr-delta.md` and
`turn-discussion-first.md` were captured from live turns on 2026-12-01. They
are the user prompt (`/tmp/mirrobot-context/prompt.md`), not fixtures.

The generator is the prompt assembly in `.github/workflows/thread-turn.yml`:
`thread_context.py` writes the requests and timeline blocks,
`assemble-prompt.sh --user thread-turn` renders the `thread-identity` template,
and the workflow writes the trigger line for the turn, then concatenates the
parts and the keep-folder listing. A current sample needs a live turn; the
assembly cannot be reproduced offline.

The captures are stale. Later commits on 2026-12-01 and 2026-12-02 changed the
renderer without regenerating them, so their wording is historical. Two
examples:
`turn-pr-delta.md` says `the Agent Monitored label applies` where the current
workflow says `'Agent Monitored' is applied`, and its commit bullet says
`new commit(s)` where the current `thread_context.py` says `new commit(s) by
others`. The `standing-orders.md`, `review-pack.md`, `review-memory-pr28.md`
and `review-kit-meta.txt` snapshots in this folder are from the same runs and
carry the same caveat. Do not hand-edit the `turn-*.md` captures; capture the
prompt from a live turn when a current sample is needed.
