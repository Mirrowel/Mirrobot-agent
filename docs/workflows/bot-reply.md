# Bot Reply on Mention

The general agent at HOME: anything that isn't a structured review or compliance run lands here. Conversations, questions, investigations, on-demand work, code contributions. Foreign-repo sessions run their own workflow: [bot-reply-guest.md](bot-reply-guest.md).

**Triggers:** `workflow_dispatch` only (the Agent Router dispatches it, and the mention poller for inline review comments). The `threadType` input selects the thread kind: `issue`/empty (default), `discussion` (mention in a discussion comment — home router or foreign worker relay), `discussion-new` (mention in a new discussion's body), `review-comment` (mention inside an inline review comment on a PR diff). Discussion mode is all-GraphQL: one fetch resolves trigger + budgeted context (the PR-review thread model: `discussion-threads` newest top-level comment-threads, `discussion-replies` newest replies inside each, filter-before-cap on hidden/noise/ignored, `body-chars` clipping with visible markers, and explicit "N not shown" notes when a window drops content so the agent can retrieve the rest), reactions run on GraphQL subject nodes, posting via `addDiscussionComment` with `replyToId` anchoring the answer inside the asking comment's thread (top-level only for new-discussion bodies or deliberate thread-wide answers). In a discussion, the thread the agent was called in is rendered first and in full, marked, with a placeholder left at its place in the history below. Discussion numbers are a separate counter from issues, so the concurrency group carries a `disc-` prefix.

**Inline review comments** have two entries. At home, `review-comment-trigger.yml` (the `pull_request_review_comment` signal, zero secrets, no checkout) passes the comment through cheap gates and dispatches this lane on the default branch; when GitHub gives it a read-only token (fork PRs), it publishes one numeric comment id as a fallback artifact and `review-comment-bridge.yml` does the dispatch from the default branch. GitHub runs the signal's file from the PR's merge commit, which is why it only delegates (the same accepted ceiling as the PR Review Trigger stub), and the bridge re-fetches the comment from the API before acting, so the artifact can only name a genuine review comment. Abroad, the mention poller relays the notification and the guest lane answers. Either way the resolve step re-fetches the comment by id from `/pulls/comments/{id}` and applies the same gates (bot loop, thread consistency, genuine mention); the context builder then renders the summoning review first (its body plus its inline threads, resolved and outdated ones filtered except the thread the agent was called in, which is always shown and marked) and the PR history below with a placeholder where that review sat, then the answer lands in that inline thread (`post-inline-reply.sh`), grown by id with `edit-comment.sh --review-comment`.
**Executes from:** the default branch, always.
**Permissions:** `contents: read` (built-in token; all bot operations use the bot-setup token, whose scopes come from the App installation or account PAT).

**Inputs:** `commentId` (the triggering comment, re-fetched from the API; a review-comment id for `threadType=review-comment`) and `threadType` (`discussion`/`discussion-new` for home discussion threads, `review-comment` for an inline review comment).

## Opinion Mode (quality asks)

When the ask is a quality judgment without the word "review" ("check this PR out", "is this good?"), the run answers with an opinion instead of the review pipeline: one thread comment (the ack edited into the full reply), findings in prose or as standalone inline comments (severity icon, no verdict language), and an honest scope note of what was read, run, and skipped. The full review treatment — kit instruction set, severity-grouped report, verdict, footer markers — fires only on explicit review intent (the word "review", a review command, a review-request event). Rules: the `mirrobot-opinion` skill, loaded on demand.

## Home mode

A mention in an issue or PR thread (`@mirrobot`, `@mirrobot-agent`) → router dispatch → this workflow:

1. Bot-setup (identity, config, masks, plugins, same as every agent).
2. Re-fetch the comment by id; classify the thread (issue vs PR).
3. PR threads get the full review context machinery (three-block discussion fetch (elevated own reviews, filtered own history, correlated thread context) plus diffs via the review kit if the ask is review-shaped).
4. The **security brief + prompt assembly**, then one agent session.
5. The agent may load **instruction sets** (the same playbooks the dedicated modes use: how to review, contribute, manage, work across repos, and the merge endpoint a maintainer's merge order ends through) as instructions for a job, while bot-reply stays its own "person" with its own judgment. Compliance is never bot-reply's job; under a merge order it may start the check (`/tmp/post/run-compliance.sh`, the one dispatch an agent session is allowed) and must read the result.

**Posting and skills.** Deliverables go through `/tmp/post/` (comment, ack edit by id, discussion reply, review), so signatures and markers are never typed. The labels skill is installed but loaded only when the thread settles a grade; the Discussion skill is installed only when the thread is a Discussion, and the load report in the run summary names what was actually loaded.

What it can do in one session: answer, investigate (read-only anywhere), run the review kit on any home PR, contribute code (branch → commits → PR, within scope-of-action rules), post its deliverable as a top-level comment with the standard footer, link issues into a hierarchy (sub-issue, blocked-by; `/tmp/post/link-issue.sh`), and, under a maintainer's explicit merge order, carry a PR through the merge gate and merge it.

It may also update a grade or conclusion label when a conversation settles one (the same shared grade rules as Issue Analysis and PR Review); otherwise it leaves labels alone. Guest sessions never label.

## Guest mode (cross-repo)

When dispatched by the Mention Poller, the same machinery runs pointed at a **foreign repository**:

- The target repo is cloned, its PR/issue context fetched, and the scrub runs in `--foreign` mode (no trusted anchors exist abroad, *all* auto-load content is removed and quarantined).
- (Guest sessions moved to [bot-reply-guest.md](bot-reply-guest.md) with their own natively-guest prompt.)
- Reactions, footers, and the encrypted session artifact (plus live shares, when configured) all work abroad.

Setup and the worker side: [mention-poller.md](mention-poller.md).

**Knobs:** the env block in the workflow (noise filters, context budget, `ELEVATED_REVIEWS_COUNT`); identity resolves at runtime via `bot-config.sh` and `AGENT_MODELS_JSON["bot-reply"]`. Cross-repo variables (`FOREIGN_MENTIONS_ENABLED`, `FOREIGN_MENTIONS_USERS`, `GUEST_REPO_RULES`) belong to the [guest lane](bot-reply-guest.md).

**When it goes red:** real failures are the agent session exiting non-zero, or the comment re-fetch failing (deleted comments, retried, then failed visibly). A gray skipped run means `AGENT_PAUSED=true` or a phantom push event (expected).

**Testing it:** mention the bot in any issue; for guest mode, mention it from a repo it's not installed in (after enabling the poller) and watch the run name: "Automated mention relay from ..." tells you the full chain fired.
