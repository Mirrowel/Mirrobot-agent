#!/usr/bin/env bash
# Print a PR's review threads as TSV: root comment id, resolved, outdated,
# resolver login. Used by the turn context to hide resolved and outdated
# threads from the timeline and to report their transitions compactly.
# Read-only; a failed read prints nothing and exits 1 (callers fail soft).

. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_lib.sh"
[ $# -ge 2 ] || { echo "usage: review-threads.sh <OWNER/REPO> <pr>" >&2; exit 2; }
REPO=$1; PR=$2
owner=${REPO%/*}; name=${REPO#*/}

# A PR can carry more than 100 review threads. Page by cursor so a resolved
# thread past the first page is still hidden, and an outdated one reported.
query_first='query($owner:String!,$repo:String!,$number:Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved isOutdated resolvedBy { login }
          comments(first: 1) { nodes { databaseId } } }
      }
    }
  }
}'
query_next='query($owner:String!,$repo:String!,$number:Int!,$cursor:String!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved isOutdated resolvedBy { login }
          comments(first: 1) { nodes { databaseId } } }
      }
    }
  }
}'

rows=""; cursor=""; page=0
while :; do
  page=$((page + 1))
  [ "$page" -le 20 ] || break
  if [ -z "$cursor" ]; then
    resp=$(gh api graphql -f query="$query_first" -f owner="$owner" -f repo="$name" -F number="$PR" 2>/dev/null) || break
  else
    resp=$(gh api graphql -f query="$query_next" -f owner="$owner" -f repo="$name" -F number="$PR" -f cursor="$cursor" 2>/dev/null) || break
  fi
  batch=$(printf '%s' "$resp" | jq -r '(.data.repository.pullRequest.reviewThreads.nodes // [])[]
    | [ (.comments.nodes[0].databaseId // ""),
        (.isResolved // false), (.isOutdated // false),
        (.resolvedBy.login // "") ] | @tsv' 2>/dev/null) || break
  [ -n "$batch" ] && rows="${rows}${batch}
"
  has=$(printf '%s' "$resp" | jq -r '.data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage // false' 2>/dev/null)
  cursor=$(printf '%s' "$resp" | jq -r '.data.repository.pullRequest.reviewThreads.pageInfo.endCursor // empty' 2>/dev/null)
  [ "$has" = "true" ] && [ -n "$cursor" ] || break
done
printf '%s' "$rows"
exit 0
