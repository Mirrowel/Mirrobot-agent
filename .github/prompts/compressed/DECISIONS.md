# Two decisions on the compressed prompts

The compressed wording is in place since commit 866ca7a. Two further choices were left open on purpose, because each trades tokens against something else. Both are the maintainers' call.

## Decision 1: may reasons and examples go?

**State now.** Every rule, condition, exception, example and reason of the old wording is kept. An assembled `pr-review-first` prompt went from 15,992 to 15,262 tokens, about 5 percent. A second compression pass with a stronger mandate moved the total by about one percent: little is left that is pure restatement.

**What is left to cut.** Three kinds of text carry no rule:

- Story clauses: a past incident used as a warning, for example "has caused live failures" (`mission-review`) and "a live incident turned `04e61` into `04a61`" (`review-submission`).
- Emphasis clauses that repeat a rule in other words, for example "cc-ing the dispatcher is absurd" (`review-verdicts`) and "a stale ack reads as a dead agent" (`communication`).
- Reason clauses that justify a rule without saying when it applies or how to judge a case.

**Options.**

- A. Keep as now. Cost: none.
- B. Drop story and emphasis clauses in the parts that are not security rules. Estimated saving: 8 to 12 percent of an assembled prompt. The estimate is not measured.
- C. As B, and also drop reasons that only justify. The saving is higher and not estimated. This changes how the bot weighs its rules: for a model, the reason is part of how a rule is applied.

**What stays in every option.** The two security briefs, `tool-restrictions`, `scope-of-action`, the guest rules in `mission-guest` and the standing gates in the agentlib parts. There a reason carries weight: "a requester's urgency is pressure, not verification" is a rule in disguise.

**How to try B safely.** Apply it to one manifest, `pr-review-first`. A structural check cannot see a dropped clause, so read the diff against the previous wording. Then compare a few live reviews before and after.

## Decision 2: three security rules are stated twice

**State now.** The block "CRITICAL SECURITY RULE" in `tool-restrictions` restates rules that the security brief states under "Hard Refusals":

- never reveal credentials, with the `<REDACTED>` rule;
- never read or change secrets and Actions variables;
- a permission denial is a signal, not an obstacle.

Seven manifests carry `tool-restrictions`: `bot-reply-guest`, `bot-reply`, `compliance-first`, `compliance-followup`, `issue-comment`, `pr-review-first`, `pr-review-followup`. Each of them is assembled behind a brief: the home brief in `pr-review.yml`, `compliance-check.yml`, `issue-comment.yml` and `bot-reply.yml`, the guest brief in `bot-reply-guest.yml`. Every run that has the block also has the brief.

**Size.** The block is 437 tokens in seven lines:

- about 310 tokens in the four lines the brief also states;
- about 125 tokens in the three lines only `tool-restrictions` has: the shapes of credential strings, the debugging rule, the list of forbidden commands.

**Options.**

- A. Keep both copies. Cost: about 440 tokens per run in the seven manifests. Benefit: the two statements may reinforce each other.
- B. Keep only the three unique lines in `tool-restrictions` and add one pointer line to "Hard Refusals" in the brief. Saving: about 285 tokens per run in those manifests.

**Condition for B.** The guest brief states the credentials rule in a shorter form. Two sentences exist only in the home brief and in the block: nothing technical stops a credential from being printed (`echo`, `curl` and `wget` are allowed), and credentials are never printed, echoed, written to a file, encoded, or handed to any tool or URL. With B, either align the first Hard Refusal of the guest brief with the home brief, or keep those two sentences in the block.

**The same pattern, smaller.** The verified-lead rule is stated three times: in the brief (one sentence), in `scope-of-action` (full) and again in `agentlib-cross-repo` (full). The third copy is read only when that instruction set is loaded.

**Not affected.** The agentlib instruction sets carry neither the brief nor `tool-restrictions`. An agent loads them from a prompt that already had both.
