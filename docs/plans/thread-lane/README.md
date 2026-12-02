# Thread lane: before and after

This folder is a snapshot of the rendered prompts after the first production
runs and their follow-up fixes (2026-12-01), plus the live evidence from those
runs. It is reference material, not a fixture: the sources under
`.github/prompts/` are the truth.

## What changed

Before: three workflows (`pr-review.yml`, `issue-comment.yml`, `bot-reply.yml`)
ran stateless sessions, each with its own prompt assembled per run. Every review
carried the whole review protocol inline; every issue carried the triage
protocol; every mention carried the conversational prompt. The same PR could be
reviewed, discussed and triaged by three sessions that did not know each other.

After: one workflow (`thread-turn.yml`) runs **one persistent session per
thread** (issue, PR or discussion). The system prompt is one static file of
standing orders. The user message is a generated turn: the thread identity,
every summon since the last turn, what changed since the last turn, and the
keep-folder listing. Job rigor moved to instruction packs (`agentlib-review`,
`agentlib-manage`, `agentlib-investigate`, `agentlib-contribute`,
`agentlib-cross-repo`, `agentlib-merge`) and skills, read on demand.

## Prompt sizes (words)

| Piece | Words | When |
|---|---|---|
| `standing-orders.md` | 6,070 | every turn, identical bytes except the brief's per-run requester/trust context |
| `turn-issue-first.md` | 928 | issue triage, first turn |
| `turn-pr-first.md` | 1,133 | PR review, first turn (full thread) |
| `turn-pr-delta.md` | 108 | a later PR turn (delta only) |
| `turn-discussion-first.md` | 371 | discussion, first turn |
| `review-pack.md` | 2,469 | only when the agent decides the request is a review |
| `review-memory-pr28.md` | 720 | only with the review pack |

For comparison, the old lanes' fully assembled prompts measured: PR review
6,464, bot-reply 5,109, guest 4,423, issue analysis about 4,600 words, with the
review protocol always inline.

The static block is larger than the old bot-reply prompt because it now carries
the generalist mission, the operating model and the full skill catalog. The
turn itself is small, and later turns shrink to the delta: the five-turn PR
above pays the full thread once, then 108 words per turn plus the delta, where
the old lane paid a fresh 6.4k-word review prompt every time. The review pack is
loaded only on review turns, so a conversational turn on the same thread never
pays for it.

## Where the old pieces went

| Old | New |
|---|---|
| `mission-review.md`, `review-verdicts.md`, `review-submission.md`, `scope-of-action.md`, `inline:labels` | `agentlib-review` (single pack) |
| `protocol-first.md` + `protocol-followup.md` | `protocol-review.md` (branches on the kit's `review_type`) |
| `previous-reviews` + `agent-review-history` in the review prompt | `/tmp/instructions/review-memory.md`, written by the kit |
| `thread-identity.md` + `trigger-message.md` + `THREAD_CONTEXT` | Turn message: identity, who is asking, requests, timeline |
| `mission-analyst.md` + `agentlib-manage.md` | `agentlib-manage` pack (triage mission + repository management) |
| Review kit summary variable in the prompt | Kit directory pointer in the standing orders; `meta.txt` authoritative |
| `mission-agent.md` | Rewritten as the generalist mission; task catalog + operating model in the system prompt |
| `bot-reply` skill routing block | Standing orders' task table + opencode's own skill listing |
| Three lanes and three context builders | One `thread-turn.yml` and one `thread_context.py` |
| Separate FIRST/FOLLOW-UP protocols | One protocol that branches on the kit's stated review type |
| Retired `/mirrobot-review` command | Natural language; the request names the job |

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

The full snapshot of the same turn is at `/tmp/mirrobot-context/turn.md`; the
prompt only points at it. Diffs are never inlined: the review kit writes them
under `/tmp/kit/<pr>/` and `meta.txt` states the review type, head and paths.

## State, keep folder, concurrency

- One archive per thread, MRB3 sealed, 30 days, superseded archives pruned
  after a successful upload. The archive carries the session family, the Magic
  Context store, the delta cursor and the keep folder.
- `/tmp/mirrobot-keep/` is the only workspace path that survives a turn; the
  archive carries it (256 KB per file, 1 MB total, over-cap files dropped with
  a warning).
- One concurrency group per thread across every entry path, no cancellation.
  The live run below shows two mentions arriving together: the first turn's
  prompt listed both, the second restored the first turn's archive and keep
  file.

## Live evidence (2026-12-01)

| Scenario | Run | Result |
|---|---|---|
| Issue #27 opened (triage) | 46546901817 | fresh session, full timeline, ack + report, labels, 80 KB archive |
| Issue #27 mention | 46547709223 | restored session `ses_dd0f5263...`, cursor present, delta (4 items), reply, old archive pruned |
| PR #28 opened (review) | 46548084656 | kit FIRST, checkout pinned to the reviewed head, review posted, footer verified at the head |
| PR #28 push (sync) | 46548661736 | restored session, delta, FOLLOW-UP APPROVED, no ack, new SHA marker |
| PR #28 inline mention #1 | 46549011954 | restored, in-thread reply; the review-footer verifier wrongly ran on a non-review turn |
| PR #28 inline mention #2 | 46550506924 | after the verifier fix: green, in-thread reply, same session |
| PR #28 natural-language re-review | 46552212146 | the agent declined a duplicate review (head unchanged, already approved) and named the existing review |
| Discussion #29 created | 46550896075 | fresh discussion session, reply in the discussion |
| Discussion #29 follow-up comment | 46551197739 | restored `disc-29`, delta, nested reply |
| Two issue #27 mentions (concurrency) | 46551538848, 46551546107 | one ran, one was pending; first prompt carried 2 requests; keep file archived (10 B) then restored |
| Keep-folder round trip | 46551538848 -> 46551546107 | `probe.txt` written in turn one, restored and named in turn two |

## Known limits

- Resolved and outdated inline review threads appear as history in the turn
  timeline; the kit's review memory still filters them. Conversation turns see
  them as past discussion, not as current findings.
- Archives written by the retired lanes (`state-bot-reply-*`, `state-review-*`)
  are not read by lane `thread`; every existing thread starts with one
  full-context turn. They expire in 30 days.
- The guest lane (`bot-reply-guest.yml`) is untouched and still stateless.
- Draft PRs are reviewed on creation only with `REVIEW_DRAFT_PRS=true`; pushes
  still need `Agent Monitored`.
- The keep folder is a convenience store, not durable storage: over-cap files
  are dropped with a warning, and credentials are forbidden.
- The trust line names the trigger's author (on an automated trigger, the
  actor who caused it); a queued summon from someone else is listed in the
  requests but does not get its own trust line.
