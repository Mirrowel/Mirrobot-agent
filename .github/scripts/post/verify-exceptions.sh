#!/usr/bin/env bash
# Verify the provenance of every exception a compliance report ACCEPTS.
#
# An accepted exception must rest on a maintainer's words, not on the
# auditor's or the contributing session's. Each Accepted ruling in the
# report's Exceptions section therefore has to cite a waiver comment:
#
#   **Waiver:** @login <comment-url> "<quote>"
#
# and this script confirms, through the API, that the comment exists, was
# written by that login, the login is on the exact trusted roster (and is not
# the agent itself), the comment belongs to this repository and this PR, and
# the quote is really in the comment. A request dispatched with the summon is
# an argument to rule on; accepting it still needs a cited waiver.
#
# usage: verify-exceptions.sh --report FILE --roster FILE --repo O/R --number N
#   --roster FILE   bare lowercase logins, one per line (fetch-roster.sh --print)
#   BOT_NAMES_JSON must be set (the agent's own identities; a bot is never a
#   waiver). The report must contain exactly one Exceptions heading.
# exit 0 when every Accepted ruling is backed; exit 1 with ::error:: otherwise.

set -euo pipefail

REPORT=""; ROSTER=""; REPO=""; PR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --report) REPORT=${2:?}; shift 2 ;;
    --roster) ROSTER=${2:?}; shift 2 ;;
    --repo) REPO=${2:?}; shift 2 ;;
    --number) PR=${2:?}; shift 2 ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$REPORT" ] && [ -n "$ROSTER" ] && [ -n "$REPO" ] && [ -n "$PR" ] \
  || { echo "--report, --roster, --repo and --number are required" >&2; exit 2; }
[ -f "$REPORT" ] || { echo "report file not found: $REPORT" >&2; exit 2; }
[ -f "$ROSTER" ] || { echo "roster file not found: $ROSTER" >&2; exit 2; }
case "$PR" in *[!0-9]*|'') echo "--number must be numeric: $PR" >&2; exit 2 ;; esac
REPO_LC=$(printf '%s' "$REPO" | tr 'A-Z' 'a-z')

fail() { echo "::error::$*"; exit 1; }
# One line, single spaces: comparisons ignore the source's line breaks.
norm() { tr '\n' ' ' | tr -s '[:space:]' ' ' | sed 's/^ //;s/ $//'; }
# A ruling line starts (after an optional list dash) with the Ruling label,
# with or without bold stars; the colon may sit inside or outside the bold.
is_ruling_line() {
  printf '%s' "$1" | grep -qiE '^[[:space:]]*(-[[:space:]]+)?(\*\*)?ruling(\*\*)?:'
}

# Count every heading level: an H2/H4 decoy above or below the canonical H3
# must not move the ruling out of view. Case-insensitive.
exc_headings=$(grep -ciE '^#{2,6}[[:space:]]+.*exceptions' "$REPORT" || true)
[ "$exc_headings" -eq 1 ] || fail "Compliance report must contain exactly one Exceptions heading at any level (found ${exc_headings:-0})."

# The canonical section is H3 (or deeper). A separate H2 "Exceptions" is not
# the template section; the heading count already caught duplicates.
section=$(awk '
  tolower($0) ~ /^#{3,6}[[:space:]]+.*exceptions/ {f=1; next}
  f && tolower($0) ~ /^#{3,6}[[:space:]]/ {f=0}
  f' "$REPORT")
[ -n "$section" ] || fail "Compliance report has no H3 Exceptions section (### ⚖️ Exceptions)."

# An unfilled template is not a ruling.
if printf '%s' "$section" | grep -qF '[AI to complete'; then
  fail "The Exceptions section still holds its template placeholder; it was not ruled on."
fi

# Classify each Ruling line by its FIRST verdict word, not by its markup and
# not by a later "Ruling:" inside the reason. Bold, unbolded, upper case and a
# trailing period all count. Anything that is not Accepted/Denied, or an
# Accepted ruling that names no finding id, fails closed.
rulings=0; accepted=0; malformed=""
while IFS= read -r line; do
  [ -n "$line" ] || continue
  is_ruling_line "$line" || continue
  rulings=$((rulings + 1))
  clean=$(printf '%s' "$line" | tr -d '*`')
  rest=${clean#*[Rr][Uu][Ll][Ii][Nn][Gg]:}
  verdict=$(printf '%s' "$rest" | sed -E 's/^[[:space:]]+//; s/[[:space:]].*$//' | tr 'A-Z' 'a-z' | sed 's/\.$//')
  case "$verdict" in
    accepted) accepted=$((accepted + 1)) ;;
    denied) ;;
    *) malformed="${malformed}${line} (verdict: ${verdict:-empty}) " ;;
  esac
  # A Denied ruling whose reason claims a finding "**Accepted**" is not a
  # denied report; fail closed instead of trusting the first word alone.
  if [ "$verdict" != "accepted" ] && printf '%s' "$line" | grep -qiE '\*\*[[:space:]]*accepted[[:space:]]*\.?[[:space:]]*\*\*'; then
    fail "An Accepted claim appears on a ruling that is not Accepted."
  fi
done < <(printf '%s\n' "$section")
[ -z "$malformed" ] || fail "The Exceptions section has a ruling that is neither Accepted nor Denied: ${malformed}"

# An acceptance-looking claim outside a Ruling line is not a ruling and could
# steer a human; fail closed. A quote inside Request/Waiver is included here.
while IFS= read -r line; do
  [ -n "$line" ] || continue
  is_ruling_line "$line" && continue
  if printf '%s' "$line" | grep -qiE '\*\*[[:space:]]*accepted[[:space:]]*\.?[[:space:]]*\*\*'; then
    fail "An Accepted claim appears outside a Ruling line; every acceptance must be a Ruling."
  fi
done < <(printf '%s\n' "$section")

if [ "$rulings" -eq 0 ]; then
  # No ruling line: "None." is fine, but ruling-shaped text is not.
  if printf '%s' "$section" | grep -qiE '\*\*waiver:\*\*|\*\*request:\*\*|\*\*accepted\.?\*\*|ruling[[:space:]]*:'; then
    fail "The Exceptions section cites a waiver or request, or states a ruling, without a Ruling line."
  fi
  exit 0
fi
if [ "$accepted" -gt 0 ] && ! printf '%s' "$section" | grep -qE '\*\*Waiver:\*\*[[:space:]]*@[A-Za-z0-9-]+[[:space:]]+https://github\.com/[^[:space:]#]+(#issuecomment-[0-9]+|/issues/comments/[0-9]+)'; then
  fail "An exception is accepted without a cited waiver comment (**Waiver:** @login <comment-url> \"<quote>\"). Provenance missing."
fi

# Roster: comma/space/semicolon/CRLF separated, any case. A single-character
# paste delimiter is required; a two-character one cycles and fuses logins.
roster_logins=$(tr -s '[:space:],;' '\n' < "$ROSTER" | tr -d '\r' | tr 'A-Z' 'a-z' | awk 'NF' | sort -u)
[ -n "$roster_logins" ] || fail "The trusted roster is empty."
roster=",$(printf '%s' "$roster_logins" | paste -sd, -),"
on_roster() { case "$roster" in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

# The agent is a collaborator, so it is on the roster. It is never a waiver
# source. The identity set is required: a missing set cannot be treated as
# "no bots" because that would silently re-enable self-waivers.
[ -n "${BOT_NAMES_JSON:-}" ] || fail "BOT_NAMES_JSON is required so the agent identity can be excluded from waivers."
bots_raw=$(printf '%s' "$BOT_NAMES_JSON" | jq -r '.[]?' 2>/dev/null | tr -d '\r' | tr 'A-Z' 'a-z' | awk 'NF')
[ -n "$bots_raw" ] || fail "The agent identity set (BOT_NAMES_JSON) is empty or unreadable."
bots=",$(printf '%s' "$bots_raw" | paste -sd, -),"
is_bot() { case "$bots" in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

verified=0
while IFS= read -r line; do
  [ -n "$line" ] || continue
  login=$(printf '%s' "$line" | sed -nE 's/.*\*\*Waiver:\*\*[[:space:]]*@([A-Za-z0-9-]+).*/\1/p' | tr 'A-Z' 'a-z')
  # GitHub prints a PR comment as .../pull/N#issuecomment-ID and an issue
  # comment as .../issues/comments/ID; both name a comment id.
  if url=$(printf '%s' "$line" | grep -oE 'https://github\.com/[^[:space:]#]+/issues/comments/[0-9]+' | head -1) && [ -n "$url" ]; then
    cid=${url##*/}
    owner_repo=${url#https://github.com/}; owner_repo=${owner_repo%/issues/comments/*}
  elif anchor=$(printf '%s' "$line" | grep -oE 'https://github\.com/[^[:space:]#]+#issuecomment-[0-9]+' | head -1) && [ -n "$anchor" ]; then
    url=$anchor
    cid=${anchor##*#issuecomment-}
    owner_repo=${anchor#https://github.com/}; owner_repo=${owner_repo%%/*}
    owner_repo="${owner_repo}/$(printf '%s' "${anchor#https://github.com/}" | cut -d/ -f2)"
  else
    url=""
  fi
  rest=$(printf '%s' "$line" | sed -E 's@^.*https://github\.com/[^[:space:]#]+(#issuecomment-[0-9]+|/issues/comments/[0-9]+)@@')
  quote=$(printf '%s' "$rest" | sed -nE 's@^[^"]*"([^"]*)".*@\1@p' | tr -s '[:space:]' ' ' | sed 's/^ //;s/ $//')
  [ -n "$login" ] || fail "A waiver line names no login."
  [ -n "$url" ] || fail "The waiver from @$login names no comment URL."
  [ -n "$quote" ] || fail "The waiver from @$login carries no quoted text."
  printf '%s' "$line" | grep -qE 'C-[0-9]+' || fail "The waiver from @$login names no finding id (C-n)."
  case "$cid" in ''|*[!0-9]*) fail "The waiver from @$login names a malformed comment URL." ;; esac
  is_bot "$login" && fail "The waiver author @$login is the agent's own identity; the agent cannot waive a finding."
  on_roster "$login" || fail "The waiver author @$login is not on the trusted roster."
  if [ "$(printf '%s' "$owner_repo" | tr 'A-Z' 'a-z')" != "$REPO_LC" ]; then
    fail "The waiver is from $owner_repo, not from $REPO."
  fi
  # One JSON response for both fields: a body with tabs or line breaks must
  # survive intact.
  if ! fetched=$(gh api "repos/${owner_repo}/issues/comments/${cid}" --jq '{a: (.user.login // "" | ascii_downcase), b: (.body // ""), i: (.issue_url // ""), p: (.pull_request_url // "")}' 2>/dev/null); then
    fail "The waiver comment from @$login could not be read ($url)."
  fi
  author=$(printf '%s' "$fetched" | jq -r '.a')
  [ "$author" = "$login" ] || fail "The cited waiver comment was written by @${author:-unknown}, not by @$login."
  issue_url=$(printf '%s' "$fetched" | jq -r '.i')
  pr_url=$(printf '%s' "$fetched" | jq -r '.p')
  case "$issue_url" in
    *"/issues/${PR}"|*"/issues/${PR}/") ;;
    *)
      case "$pr_url" in
        *"/pulls/${PR}"|*"/pulls/${PR}/") ;;
        *) fail "The waiver from @$login is not on PR #$PR in $REPO." ;;
      esac ;;
  esac
  if ! printf '%s' "$fetched" | jq -r '.b' | norm | grep -qF -- "$quote"; then
    fail "The quoted waiver text is not in @$login's comment $url."
  fi
  verified=$((verified + 1))
done < <(printf '%s\n' "$section" | grep -E '\*\*Waiver:\*\*' || true)

if [ "$accepted" -gt "$verified" ]; then
  fail "Only $verified waiver comment(s) verified for $accepted accepted ruling(s)."
fi
echo "Exception provenance: $accepted accepted ruling(s), $verified waiver comment(s) verified against the API."
exit 0
