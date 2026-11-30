#!/usr/bin/env bash
# Build the "what changed since your last turn" block for a resumed session.
#
# A resumed lane already holds the thread as it was. Re-sending the whole
# snapshot wastes the turn; this computes the difference against the cursor
# the exporter carried in the previous archive: new, edited and deleted
# comments and reviews, review-comment threads, thread metadata, commits
# (including a rewritten branch), and whitelisted timeline events.
#
# Usage:
#   build-delta.sh --repo OWNER/REPO --type pr|issue --number N --head SHA \
#       --cursor FILE --out FILE --next FILE [--resumed true|false]
#
# Always writes the NEXT cursor (the archive carries it to the next run).
# Writes OUT only when a usable cursor exists and the session was resumed;
# the caller treats an absent/empty OUT as "run the full context".
#
# Exit code 0 on every path: delta is an optimisation, never a gate.
set -uo pipefail

repo=""; kind=""; number=""; head=""; cursor=""; out=""; next=""; resumed="false"
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) repo=$2; shift 2 ;;
    --type) kind=$2; shift 2 ;;
    --number) number=$2; shift 2 ;;
    --head) head=$2; shift 2 ;;
    --cursor) cursor=$2; shift 2 ;;
    --out) out=$2; shift 2 ;;
    --next) next=$2; shift 2 ;;
    --resumed) resumed=$2; shift 2 ;;
    *) echo "delta: unknown argument $1" >&2; shift ;;
  esac
done
[ -n "$repo" ] && [ -n "$kind" ] && [ -n "$number" ] || { echo "delta: repo/type/number required" >&2; exit 0; }
case "$kind" in pr|issue) ;; *) echo "delta: unsupported thread type $kind" >&2; exit 0 ;; esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
hash16() { if command -v sha256sum >/dev/null 2>&1; then sha256sum; else shasum -a 256; fi | cut -c1-16; }

gh api "repos/${repo}/issues/${number}" > "$work/issue.json" 2>/dev/null || { echo "delta: thread fetch failed"; exit 0; }

: > "$work/comments.part"
for p in 1 2 3 4 5 6 7 8 9 10; do
  batch=$(gh api "repos/${repo}/issues/${number}/comments?per_page=100&page=${p}" 2>/dev/null) || break
  printf '%s\n' "$batch" >> "$work/comments.part"
  n=$(printf '%s' "$batch" | jq 'length' 2>/dev/null || echo 0)
  [ "$n" -lt 100 ] && break
done
jq -s 'add // []' "$work/comments.part" > "$work/comments.json" 2>/dev/null || echo '[]' > "$work/comments.json"

echo '[]' > "$work/reviews.json"
echo '[]' > "$work/review_comments.json"
if [ "$kind" = "pr" ]; then
  gh api "repos/${repo}/pulls/${number}/reviews?per_page=100" > "$work/reviews.json" 2>/dev/null || echo '[]' > "$work/reviews.json"
  jq -e 'type == "array"' "$work/reviews.json" >/dev/null 2>&1 || echo '[]' > "$work/reviews.json"
  : > "$work/rc.part"
  for p in 1 2 3; do
    batch=$(gh api "repos/${repo}/pulls/${number}/comments?per_page=100&page=${p}" 2>/dev/null) || break
    printf '%s\n' "$batch" >> "$work/rc.part"
    n=$(printf '%s' "$batch" | jq 'length' 2>/dev/null || echo 0)
    [ "$n" -lt 100 ] && break
  done
  jq -s 'add // []' "$work/rc.part" > "$work/review_comments.json" 2>/dev/null || echo '[]' > "$work/review_comments.json"
fi

: > "$work/timeline.part"
for p in 1 2 3 4 5 6 7 8 9 10; do
  batch=$(gh api "repos/${repo}/issues/${number}/timeline?per_page=100&page=${p}" 2>/dev/null) || break
  printf '%s\n' "$batch" >> "$work/timeline.part"
  n=$(printf '%s' "$batch" | jq 'length' 2>/dev/null || echo 0)
  [ "$n" -lt 100 ] && break
done
jq -s 'add // []' "$work/timeline.part" > "$work/timeline.json" 2>/dev/null || echo '[]' > "$work/timeline.json"

# --- next cursor ------------------------------------------------------------
title=$(jq -r '.title // ""' "$work/issue.json" | cut -c1-200)
body_hash=$(jq -rj '.body // ""' "$work/issue.json" | hash16)
labels=$(jq -c '[.labels[]? | .name] | sort' "$work/issue.json")
state=$(jq -r '.state // "open"' "$work/issue.json")
draft=$(jq -r '.draft // false' "$work/issue.json")
base=$(jq -r '.base.ref // ""' "$work/issue.json")

comments_map=$(jq -c '[ .[] | {(.id|tostring): {u: (.updated_at // .created_at)}} ] | add // {}' "$work/comments.json")

reviews_map='{}'
while IFS=$'\t' read -r rid rstate; do
  [ -n "$rid" ] || continue
  rstate=${rstate%$'\r'}
  rid=${rid%$'\r'}
  rh=$(jq -rj --argjson id "$rid" '.[] | select(.id==$id) | .body // ""' "$work/reviews.json" | hash16)
  reviews_map=$(printf '%s' "$reviews_map" | jq -c --arg id "$rid" --arg h "$rh" --arg s "$rstate" '. + {($id): {h: $h, s: $s}}')
done <<EOF
$(jq -r '.[] | "\(.id)\t\(.state // "")"' "$work/reviews.json")
EOF

rc_map=$(jq -c '[ .[] | {(.id|tostring): {u: (.updated_at // .created_at)}} ] | add // {}' "$work/review_comments.json")

tl_hwm=$(jq -r '[.[].id // 0] | max // 0' "$work/timeline.json")

cursor_obj=$(jq -n -c \
  --arg ts "$now" --arg head "$head" --arg title "$title" --arg body_h "$body_hash" \
  --arg state "$state" --arg base "$base" --argjson draft "$draft" \
  --argjson labels "$labels" --argjson comments "$comments_map" \
  --argjson reviews "$reviews_map" --argjson review_comments "$rc_map" \
  --argjson timeline "$tl_hwm" \
  '{v: 1, ts: $ts, head: $head, title: $title, body_h: $body_h, labels: $labels,
    state: $state, draft: $draft, base: $base,
    comments: $comments, reviews: $reviews, review_comments: $review_comments,
    timeline: $timeline}')
[ -n "$next" ] && printf '%s\n' "$cursor_obj" > "$next"

if [ -z "$cursor" ] || [ ! -s "$cursor" ] || [ "$resumed" != "true" ]; then
  echo "delta: no usable cursor (full turn; cursor recorded)"
  exit 0
fi
if ! jq -e '.v == 1' "$cursor" >/dev/null 2>&1; then
  echo "delta: cursor is not v1 (full turn; cursor recorded)"
  exit 0
fi

# --- delta ------------------------------------------------------------------
cur_json=$(cat "$cursor")
d="$work/delta.md"
: > "$d"
items=0
bump() { items=$((items + 1)); }
cur_head=$(jq -r '.head_ref // .head // ""' "$cursor")
cur_ts=$(jq -r '.ts // ""' "$cursor")

if [ "$kind" = "pr" ]; then
  old=$(jq -r '.head_ref // .head // ""' "$cursor")
  new=$head
  [ -n "$new" ] || new=$(jq -r '.head.sha // ""' "$work/issue.json")
  if [ -n "$old" ] && [ -n "$new" ] && [ "$old" != "$new" ]; then
    cmp=$(gh api "repos/${repo}/compare/${old}...${new}" 2>/dev/null) || cmp=''
    cstatus=$(printf '%s' "$cmp" | jq -r '.status // ""' 2>/dev/null)
    if [ -z "$cmp" ] || [ "$cstatus" = "diverged" ] || [ "$cstatus" = "behind" ]; then
      printf '## Commits\n- the branch was rewritten or force-pushed: `%s` is no longer an ancestor of `%s`. No incremental diff is possible; review the current full diff.\n' \
        "$(printf '%s' "$old" | cut -c1-7)" "$(printf '%s' "$new" | cut -c1-7)" >> "$d"
      bump
    else
      ncommits=$(printf '%s' "$cmp" | jq '.commits | length' 2>/dev/null || echo 0)
      {
        printf '## Commits\n- head moved `%s` -> `%s` (%s new commit(s)):\n' \
          "$(printf '%s' "$old" | cut -c1-7)" "$(printf '%s' "$new" | cut -c1-7)" "$ncommits"
        printf '%s' "$cmp" | jq -r '.commits[]? | "  - `\(.sha[0:7])` \(.commit.message | split("\n")[0])"' | head -30
      } >> "$d"
      bump
    fi
  fi
fi

# Metadata: title, labels (added/removed), state, draft, base
meta=$(jq -rn --argjson cur "$cur_json" --slurpfile issue "$work/issue.json" '
  ($issue[0]) as $i |
  (([$i.labels[]? | .name] | sort)) as $now |
  (($cur.labels // []) | sort) as $was |
  [ (if ($cur.title // "") != ($i.title // "") then "- title changed from \"\(($cur.title // "") | .[0:160])\" to \"\(($i.title // "") | .[0:160])\"" else empty end),
    (if ($now - $was) | length > 0 then "- labels added: " + (($now - $was) | join(", ")) else empty end),
    (if ($was - $now) | length > 0 then "- labels removed: " + (($was - $now) | join(", ")) else empty end),
    (if ($cur.state // "open") != ($i.state // "open")
       then "- state changed from \($cur.state // "open") to \($i.state // "open")" else empty end),
    (if ($i.pull_request != null) and (($cur.draft // false) != ($i.draft // false))
       then "- draft flag changed to \($i.draft // false)" else empty end),
    (if $i.base != null and ($cur.base // "") != "" and $cur.base != $i.base.ref
       then "- base branch changed from \($cur.base) to \($i.base.ref)" else empty end)
  ] | .[]' 2>/dev/null)
if [ -n "$meta" ]; then
  { echo "## Thread metadata"; echo "$meta"; } >> "$d"
  bump
fi

cur_body=$(jq -r '.body_h // ""' "$cursor")
if [ -n "$cur_body" ] && [ "$cur_body" != "$body_hash" ]; then
  { echo "## PR/issue body was edited (current text)"; jq -r '.body // ""' "$work/issue.json" | cut -c1-4000; } >> "$d"
  bump
fi

newc=$(jq -r --argjson cur "$(jq -c '.comments // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | select($cur[$id] == null) |
  "- [id \($id)] @\(.user.login) at \(.created_at):\n" +
  ((.body // "") | .[0:3000] | split("\n") | map("  " + .) | join("\n"))' "$work/comments.json")
if [ -n "$newc" ]; then
  { echo "## New comments"; printf '%s\n' "$newc"; } >> "$d"
  bump
fi

editc=$(jq -r --argjson cur "$(jq -c '.comments // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | $cur[$id] as $was | select($was != null and $was.u != (.updated_at // .created_at)) |
  "- [id \($id)] @\(.user.login) edited at \(.updated_at // .created_at):\n" +
  ((.body // "") | .[0:3000] | split("\n") | map("  " + .) | join("\n"))' "$work/comments.json")
if [ -n "$editc" ]; then
  { echo "## Edited comments (current text)"; printf '%s\n' "$editc"; } >> "$d"
  bump
fi

delc=$(jq -rn --argjson cur "$(jq -c '.comments // {}' "$cursor")" --argjson now "$(jq -c '[.[] | (.id|tostring)]' "$work/comments.json")" '
  ($cur | keys[]) as $id | select(($now | index($id)) == null) |
  "- [id \($id)] removed (text is no longer available)"')
if [ -n "$delc" ]; then
  { echo "## Deleted comments"; printf '%s\n' "$delc"; } >> "$d"
  bump
fi

newr=$(jq -r --argjson cur "$(jq -c '.reviews // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | select($cur[$id] == null) |
  "- [id \($id)] @\(.user.login) \(.state) at \(.submitted_at):\n" +
  ((.body // "") | .[0:2000] | split("\n") | map("  " + .) | join("\n"))' "$work/reviews.json")
if [ -n "$newr" ]; then
  { echo "## New reviews"; printf '%s\n' "$newr"; } >> "$d"
  bump
fi
chgr=$(jq -r --argjson cur "$(jq -c '.reviews // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | $cur[$id] as $was | select($was != null and $was.s != .state) |
  "- [id \($id)] @\(.user.login) state changed \($was.s) -> \(.state)"' "$work/reviews.json")
if [ -n "$chgr" ]; then
  { echo "## Changed reviews"; printf '%s\n' "$chgr"; } >> "$d"
  bump
fi
editr=$(jq -r --argjson cur "$(jq -c '.reviews // {}' "$cursor")" --argjson nowmap "$reviews_map" '
  .[] | (.id|tostring) as $id | $cur[$id] as $was |
  select($was != null and $was.s == .state and $was.h != ($nowmap[$id].h // "")) |
  "- [id \($id)] @\(.user.login) review body edited:\n" +
  ((.body // "") | .[0:2000] | split("\n") | map("  " + .) | join("\n"))' "$work/reviews.json")
if [ -n "$editr" ]; then
  { echo "## Edited reviews (current text)"; printf '%s\n' "$editr"; } >> "$d"
  bump
fi
delr=$(jq -rn --argjson cur "$(jq -c '.reviews // {}' "$cursor")" --argjson now "$(jq -c '[.[] | (.id|tostring)]' "$work/reviews.json")" '
  ($cur | keys[]) as $id | select(($now | index($id)) == null) |
  "- [id \($id)] removed"')
if [ -n "$delr" ]; then
  { echo "## Deleted reviews"; printf '%s\n' "$delr"; } >> "$d"
  bump
fi

newrc=$(jq -r --argjson cur "$(jq -c '.review_comments // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | select($cur[$id] == null) |
  "- [id \($id)] @\(.user.login) on \(.path // "?")\(if .line then ":\(.line)" else "" end) at \(.created_at):\n" +
  ((.body // "") | .[0:2000] | split("\n") | map("  " + .) | join("\n"))' "$work/review_comments.json")
if [ -n "$newrc" ]; then
  { echo "## New inline review comments"; printf '%s\n' "$newrc"; } >> "$d"
  bump
fi
editrc=$(jq -r --argjson cur "$(jq -c '.review_comments // {}' "$cursor")" '
  .[] | (.id|tostring) as $id | $cur[$id] as $was | select($was != null and $was.u != (.updated_at // .created_at)) |
  "- [id \($id)] @\(.user.login) edited on \(.path // "?")\(if .line then ":\(.line)" else "" end):\n" +
  ((.body // "") | .[0:2000] | split("\n") | map("  " + .) | join("\n"))' "$work/review_comments.json")
if [ -n "$editrc" ]; then
  { echo "## Edited inline review comments (current text)"; printf '%s\n' "$editrc"; } >> "$d"
  bump
fi
delrc=$(jq -rn --argjson cur "$(jq -c '.review_comments // {}' "$cursor")" --argjson now "$(jq -c '[.[] | (.id|tostring)]' "$work/review_comments.json")" '
  ($cur | keys[]) as $id | select(($now | index($id)) == null) |
  "- [id \($id)] removed"')
if [ -n "$delrc" ]; then
  { echo "## Deleted inline review comments"; printf '%s\n' "$delrc"; } >> "$d"
  bump
fi

hwm=$(jq -r '.timeline // 0' "$cursor")
events=$(jq -r --argjson hwm "$hwm" '
  .[] | select((.id // 0) > $hwm) |
  select(.event as $e | ["head_ref_force_pushed","closed","reopened",
    "ready_for_review","convert_to_draft","review_requested","review_dismissed","base_ref_changed",
    "merged","assigned","unassigned","locked","unlocked"] | index($e)) |
  (.event) as $e |
  (if $e == "head_ref_force_pushed" then "- @\(.actor.login // "?") force-pushed the head"
   elif $e == "review_requested" then "- @\(.actor.login // "?") requested a review from @\(.requested_reviewer.login // "?")"
   elif $e == "review_dismissed" then "- @\(.actor.login // "?") dismissed a review from @\(.dismissed_review.reviewer.login // "?")"
   elif $e == "base_ref_changed" then "- @\(.actor.login // "?") changed the base branch"
   elif $e == "ready_for_review" then "- @\(.actor.login // "?") marked the PR ready for review"
   elif $e == "convert_to_draft" then "- @\(.actor.login // "?") converted the PR to draft"
   elif $e == "merged" then "- @\(.actor.login // "?") merged the PR"
   elif $e == "assigned" then "- @\(.actor.login // "?") assigned @\(.assignee.login // "?")"
   elif $e == "unassigned" then "- @\(.actor.login // "?") unassigned @\(.assignee.login // "?")"
   elif $e == "locked" then "- @\(.actor.login // "?") locked the conversation"
   elif $e == "unlocked" then "- @\(.actor.login // "?") unlocked the conversation"
   else "- @\(.actor.login // "?") \($e)"
   end)' "$work/timeline.json")
if [ -n "$events" ]; then
  { echo "## Other events"; printf '%s\n' "$events"; } >> "$d"
  bump
fi

if [ "$items" -eq 0 ]; then
  echo "delta: no changes since the last turn"
  exit 0
fi

{
  echo "# Changes since your last turn"
  echo
  printf 'Your last turn was at %s (head `%s`). Unchanged thread history is in your session; this is what moved since. The full current snapshot is in /tmp/mirrobot-context/turn.md if you need to re-read something unchanged.\n' \
    "$cur_ts" "$(printf '%s' "$cur_head" | cut -c1-7)"
  echo
  cat "$d"
} > "$out"
echo "delta: $(basename "$out") written ($(grep -c '^-' "$d" || true) item line(s))"
exit 0
