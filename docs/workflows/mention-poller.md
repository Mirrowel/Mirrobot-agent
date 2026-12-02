# Mention Poller (cross-repo guest mode)

The platform's ears outside its home. Lets the agent answer genuine @mentions of its **user account** in public repositories it is *not* installed in.

**Triggers:** `repository_dispatch [foreign-mention]` (from the Cloudflare worker, the normal path) and manual `workflow_dispatch` (with optional relay payload, for testing).
**Executes from:** the default branch, always.
**Permissions:** `contents: read` (shared scripts), `actions: write` (dispatching bot-reply-guest).

## Requirements (all four for automatic operation)

1. **Account mode identity** (`ACCOUNT_GH_TOKEN` secret), guest mode runs as the user account; App-only installations can't do cross-repo.
2. The account PAT carries the `notifications` scope (plus `public_repo`) for polling and subject reads; the dispatch uses the workflow's ephemeral token with `actions: write`.
3. Variables: `FOREIGN_MENTIONS_ENABLED=true` (the master switch, absent/false = off), `FOREIGN_MENTIONS_USERS` (comma logins allowed to summon; unioned with home collaborators, owner included), and optionally `GUEST_REPO_RULES` (ordered `glob:deny|allow` rules, last match wins, default allow, deciding which repos guest mode may operate in; see [configuration](../configuration.md#guest_repo_rules)). The platform repo is always local-only; denied repos are acked (and unsubscribed too on the worker path), so locally-handled threads stop generating poller runs entirely.
4. **A delivery path**: deploy the mention worker (see [tools/mention-worker/README.md](../../tools/mention-worker/README.md)), or add an in-repo `schedule` trigger back. Worker-first is the default: a self-scheduling Durable Object polls the account's notifications on a 30-60s adaptive cadence (conditional requests; 304 responses repoll after 30s, a 200 uses the server's interval) and relays qualifying mentions as `repository_dispatch`. The schedule is deliberately absent; adding it back runs the poller entirely on Actions at about 288 idle runs a day.

## The gauntlet (why random strangers can't summon your agent)

A mention notification reaching the workflow is only the *start* of the vetting; `handle-mentions.sh` re-verifies everything, because the worker is untrusted relay logic:

1. Reason filter, only `mention`, `review_requested`, `subscribed`, `comment` reasons survive; everything else is noise.
2. Repo rules: the platform repo itself is always denied (its local instance owns it, inline review comments included: home routes those through its own event signal), and `GUEST_REPO_RULES` can deny more, including any other repo where a second instance is installed. Every other repo, the account owner's or a stranger's, is handled as a guest session under guest rules. Inline review comments abroad arrive as ordinary mention notifications (`/pulls/comments/{id}` subjects), are fetched by id, and get the same gates; the guest lane replies inside the thread. Foreign Discussions take the GraphQL branch: their notification subject has no REST endpoint, so the gauntlet re-fetches the discussion and its recent comments through GraphQL, runs the same checks over the body and recent comments, and dispatches the guest lane with `threadType=discussion` and no comment id.
3. Summoner allowlist, collaborators ∪ `FOREIGN_MENTIONS_USERS`, re-fetched live; the worker's say-so alone is worth nothing.
4. Genuine-mention token check for mention-type notifications: the content actually contains a real `@account` mention. A review request instead trusts the timeline actor who clicked the button, and that actor must pass the allowlist.
5. Only then: dispatch `bot-reply-guest.yml` in guest mode.

Declines are acknowledged (mark-read) and never wake Actions. Handled threads are **unsubscribed-on-engage**: the worker mutes the notification thread so plain follow-up chatter in a thread it already answered delivers nothing further; real mentions always break through.

## When it goes red

The job goes red when the guard step finds `FOREIGN_MENTIONS_ENABLED` on but `ACCOUNT_GH_TOKEN` absent, or when an infrastructure/setup step fails. The gauntlet itself declines quietly and exits 0: API read failures decline and ack, an unreadable roster fails closed (no cross-repo summons that run), and a failed `gh workflow run` is logged without failing the job. If nothing fires at all: check the worker first (`__tick` and status in its control surface), then the variables, then whether the summoner is on the allowlist.

## Testing it

From a repo the bot is *not* installed in, mention the account (as an allowlisted user). The run name tells the story: "Automated mention relay from <owner>/<repo> (mention)". End-to-end latency is dominated by the worker's 30-60s adaptive poll cadence; the guest session runs on top of that.

## Cost note

Guest sessions are full agent sessions against your provider. The allowlist is the first throttle; keep `FOREIGN_MENTIONS_USERS` tight. Each poller run also dispatches at most three guest sessions (`MAX_DISPATCH`).

Guest runs produce the same encrypted session artifact (and optional live share) as home runs. See [overview.md](overview.md) and [security.md](../security.md#encrypted-session-sharing).
