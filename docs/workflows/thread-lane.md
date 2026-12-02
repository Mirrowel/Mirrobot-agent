# Thread Agent (one session per thread)

The thread agent handles every non-compliance request a conversation thread
makes: triage on a new issue, review on a new PR, re-review after a push,
answers, investigations, fixes and maintainer merge orders. It is **one
persistent session per thread**, resumed from an encrypted state archive, not
one workflow per job. The former home PR Review, Bot Reply and Issue Analysis
workflows are retired; their triggers now land in this lane. Only the guest
lane, the compliance auditor and their dispatchers remain separate.

Compliance is deliberately separate: it is an independent auditor with its own
session, its own prompt and its own report. The thread agent may start it
(`/tmp/post/run-compliance.sh`) and wait for the verdict; it never performs the
audit itself.

## Entry paths

| Trigger | Workflow | Inputs |
|---|---|---|
| Issue opened | `thread-turn.yml` (`issues: opened`) | derived from the event |
| PR opened / ready / reopened | `pr-review-trigger.yml` (zero-secret base-branch stub) | `threadType=pr`, `reason=review` |
| Push on an `Agent Monitored` PR | same stub | `threadType=pr`, `reason=sync` |
| Review requested of the bot | same stub | `threadType=pr`, `reason=review_requested` |
| @mention in an issue/PR comment | `agent-router.yml` | `threadType=issue|pr`, `reason=mention`, `commentId` |
| @mention in a discussion (comment or new body) | `agent-router.yml` | `threadType=discussion[-new]`, `reason=mention|discussion_new` |
| @mention in an inline review comment | `review-comment-trigger.yml` (+ `review-comment-bridge.yml` for forks) | `threadType=review-comment`, `reason=review_comment`, `commentId` |
| Manual dispatch (recovery) | `thread-turn.yml` | `threadType`, `threadNumber`, `reason`; `commentId`, `commentNode`, `event` and `actor` as the turn needs |

A manual dispatch is the recovery path when a signal cannot fire (a conflicted
PR's inline mention, for example); runtime validation rejects a reason/type
mismatch.

Draft PRs are reviewed only when the `REVIEW_DRAFT_PRS` repository variable is
`true`; the default is non-draft only. Pushes are re-reviewed only on PRs
carrying the `Agent Monitored` label. A review request naming any other
reviewer is a no-op; the stub acts only when the requested login is one of
the agent's identities. The stub holds no bot token, so that check reads
`BOT_IDENTITIES` only; Bootstrap seeds the account login there.

The PR lifecycle stub and the compliance gate ride `pull_request_target`, so
they execute from the PR's base branch. That trigger is reserved for
zero-secret, no-checkout dispatchers, which is why fork PRs are not parked
behind maintainer approval. The inline review-comment signal cannot use it:
`pull_request_review_comment` runs the signal's file from the PR's merge
commit. A PR with merge conflicts has no merge commit, so an inline mention
there does not fire the signal until the branch is mergeable again; it is
handled once the conflict is resolved (or by a manual thread-turn dispatch).
The fork path is the `workflow_run` bridge on the default branch.

The stub also owns the pending `compliance-check` status: it posts one on every
non-draft PR event, and on a push its description says the new commits reset
the previous audit. A declined review leaves that marker in place, so the
required check never silently disappears.

## What the agent receives

**Standing orders** (system prompt, the same rules for every home turn; the
guest lane has its own file): identity, security brief, voice, tool
restrictions, posting, communication, error handling, working style, the
on-topic guardrail, scope of action, severity, the generalist mission, the
operating model (statefulness, workspace reset, keep folder, channel rule,
tool/task catalog) and the installed skills. Only the brief's per-run
requester/trust context differs between turns; the rules arrive on every
request and survive compaction.

**The turn message** (user prompt, generated per turn):

1. the thread identity and **who is asking**: the requester's GitHub
   association and trust line. It rides the turn because the system prompt is
   not visible to a person reading a shared session; the same fact also rides
   the security brief;
2. **requests**: every summon found since the last turn, with its comment id,
   its author's repository association and its text (capped), plus the
   dispatched trigger with its reason (`review`, `sync`, `review_requested`,
   `mention`, `review_comment`, `discussion_new`, `triage`). Queued summons
   that arrived while the previous turn ran are listed too. The archive
   records which request ids a turn actually showed, so a summon that was
   capped or filtered out is not mistaken for a handled one;
3. **what changed since your last turn** (or the thread from the beginning on
   the session's first turn): commits, comments, edits, deletions, reviews,
   inline threads, metadata, labels and events. The triggering comment is
   marked in place ("the request above") instead of repeated; the agent's own
   posts are omitted from the delta (compliance reports are kept); AI reviewer
   summaries are collapsed; long threads are read from their newest pages (the
   resource's comment count locates the last page) with a note on what was
   left out, and deletions outside the fetched window are not claimed; every
   body is capped and every list is bounded;
4. the keep-folder listing, when it has files.

The full snapshot of the thread is written to
`/tmp/mirrobot-context/turn.md` every turn. Diff files are never inlined: for
PR threads the review kit lives at `/tmp/kit/<number>/` (`meta.txt` states the
review type, the head, last reviewed SHA, and the diff paths).

## On-demand files and verification

Task instructions do not ride the turn prompt. Trusted instruction packs
(investigate, contribute, manage, cross-repo, merge) are staged under
`/tmp/instructions/`, the posting toolkit under `/tmp/post/`, and the review
kit under `/tmp/kit/<number>/`; the standing orders' task catalog says which
one a job loads. They are trusted tooling from the repository; the thread's
content is data.

PR turns also carry their own checks:

- Every PR turn first deletes the agent's own stale PENDING reviews; a
  crashed run's leftover otherwise makes every later submission fail with a
  422.
- After a review turn, the posted review is checked for the identity tag, the
  AI signature and the `last_reviewed_sha` marker. A missing or impossible
  marker is repaired; a marker naming a different real commit is preserved.
- A follow-up review diffs from the newest reviewed marker that is an
  ancestor of the head. When a force-push strands every marker, the kit keeps
  FOLLOW-UP awareness, supplies the full diff and adds a rebase note instead
  of calling it a first review.

## State and the keep folder

One archive per thread: `state-thread-<pr-N|issue-N|disc-N>-<runid>-<attempt>.enc`, MRB3
sealed for the operator (and for the workflow when `SESSION_STATE_KEY` is
set), kept 30 days. Without `SESSION_STATE_KEY` the archive has no workflow
envelope, so every turn starts fresh. An upload that
continues the same session prunes the thread's superseded archives
(`SESSION_STATE_KEEP_HISTORY=true` opts out); a failed upload or a fresh
fallback prunes nothing. The archive carries the family session export, the
Magic Context store when the plugin is loaded, the delta cursor, and
`/tmp/mirrobot-keep/` (regular files only, 256 KB per file and 1 MB total, no
credentials) for small working artifacts such as a repro script or notes. The
Magic Context store is archived as a consistent SQLite copy
and skipped above 50 MB, with the reason recorded. The next turn tries the
newest unexpired archives for this lane
and thread (up to three), opens the first usable workflow envelope, imports
the root session and its subagents, and restores the rest; a missing,
expired, corrupt or mismatched archive runs a full-context turn, and when
state existed but could not be used, the summary says why. The
run list shows which turn it was (`Thread turn · pr #32 · mention`), and the
run summary is one digest: thread, trigger, session state, token/cost totals
(session so far and this turn), live-share state, archive and snapshot names,
with the sealed meta collapsed.

The workspace, `/tmp` and every checkout are rebuilt each turn. Only the keep
folder survives, and the standing orders say so.

## What a resumed turn shows

The first turn on a thread, and any turn without a usable cursor, renders it
whole. A turn with a cursor renders only what moved since the previous turn,
as one-line bullets:

- Comments, reviews and inline comments: new ones in full (capped), edited
  ones with their current text, deleted ones by id. Resolved review threads
  are hidden and never announced; an outdated thread is hidden and its
  transition is one line. The thread a summon was called in is always shown.
- Commits between the old and new head, or a rewritten-branch notice. The
  agent's own commits, labels, merges, closes and other actions are left out:
  the session already has them.
- Thread state: title, body, labels (as actor events), milestone, state,
  draft, base branch (a retarget, manual or automatic), merge state
  (`CLEAN`, `BEHIND`, `BLOCKED`, `DIRTY`, ...), and pinning (a timeline
  event). Classic project moves arrive as timeline events. Projects v2
  membership and Status are snapshotted only when the agent token carries
  `read:project` (the workflow's own token cannot); otherwise nothing is
  claimed.
- Issue hierarchy: the full block on the first turn, added or removed
  relations after.
- Discussions: category, the accepted answer, new/edited/deleted comments.

The newest window of each collection is read (the last 100 comments and
reviews, the newest 200 inline comments and 300 timeline events, and the last
100 discussion threads with their 100 newest replies each); when a thread is
longer than that the turn says so, and never claims a deletion it could not
see. A failed turn archives no cursor, so its window replays.

## Concurrency

Every entry path lands in one group per thread (`thread-pr-25`,
`thread-issue-8`, `thread-disc-14`) with `cancel-in-progress: false`. Triggers
queue and run one after another. The next turn's timeline covers everything
that happened, and the requests section lists the summons that queued behind
it (up to the `requests` cap in
[`CONTEXT_LIMITS_JSON`](../configuration.md#context_limits_json)), with each
comment id and text. A summon that a
completed turn already listed is a no-op when its own dispatch arrives later
(an edited summon is not a duplicate); the run ends with a notice instead of a
second answer. Compliance keeps its own group and session.

## Commands

`/mirrobot-check` remains: on a PR it dispatches the separate compliance lane.
The review slash command (stock `/mirrobot-review`) is retired; "please review
this" in natural language is the same request and the agent decides the
artifact from the request. Logins still work as mentions
(`@mirrobot-agent ...`), as before.

## Pauses

`AGENT_PAUSED=true` stops all agent work. `AGENT_PAUSED_PARTS_JSON` keys keep
their meaning: `pr-review` covers PR review/sync/review-requested turns,
`issue-analysis` covers issue triage, `bot-reply` covers mentions and inline
summons, `bot-reply-guest` covers the foreign-repo guest lane, and
`compliance-check` covers the auditor.

## Related

- [overview.md](overview.md) for the execution map.
- [../../ARCHITECTURE.md](../../ARCHITECTURE.md) for the prompts, posting
  toolkit and artifact contracts.
- [compliance-check.md](compliance-check.md) for the separate auditor.
