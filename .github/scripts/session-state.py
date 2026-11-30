#!/usr/bin/env python3
"""Fetch, decrypt and import the newest session archive for a lane/thread.

Used before a stateful run: the previous run's family archive is downloaded
from the repository's Actions artifacts, opened with SESSION_STATE_KEY,
imported into the fresh opencode database, and the root session id is
written to --out. Any failure is a non-event: the caller starts a fresh
session, exactly as a stateless run would.

The archive is the same object the operator decrypts with the RSA key; this
tool opens the workflow envelope, never the operator one.

Usage:
  session-state.py fetch --repo OWNER/REPO --lane compliance --thread pr-12 \
      --out /tmp/state-root.txt
  session-state.py fetch --from-file state-....enc --out /tmp/state-root.txt

Env: SESSION_STATE_KEY (repo secret), GITHUB_TOKEN or GH_TOKEN (artifact API).
`--from-file` skips the API (tests, local reruns).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import mrb3  # noqa: E402

API = "https://api.github.com"
UA = "mirrobot-session-state/1.0"


def _slug(value: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip()).strip("-._")
    return s[:64]


class _NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    """Drop Authorization when a redirect leaves the API host (blob storage)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old_host = urllib.parse.urlparse(req.full_url).hostname
            new_host = urllib.parse.urlparse(newurl).hostname
            if new_host != old_host:
                new.remove_header("Authorization")
        return new


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoAuthRedirect)


def _api_get(url: str, token: str, accept: str = "application/vnd.github+json") -> bytes:
    headers = {"User-Agent": UA, "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with _opener().open(req, timeout=90) as resp:
        return resp.read()


def _artifacts(repo: str, prefix: str, token: str) -> list[dict]:
    """Recent, unexpired artifacts whose name starts with the state prefix."""
    out: list[dict] = []
    for page in range(1, 11):
        url = f"{API}/repos/{repo}/actions/artifacts?per_page=100&page={page}"
        data = json.loads(_api_get(url, token))
        batch = data.get("artifacts") or []
        for art in batch:
            name = str(art.get("name") or "")
            if name.startswith(prefix) and not art.get("expired"):
                out.append(art)
        if len(batch) < 100:
            break
    out.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    return out


def _download(repo: str, artifact: dict, token: str) -> bytes:
    url = f"{API}/repos/{repo}/actions/artifacts/{artifact['id']}/zip"
    raw = _api_get(url, token, accept="application/vnd.github+json")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            if name.endswith(".enc"):
                return zf.read(name)
    raise RuntimeError("archive zip holds no .enc file")


def _root_session(archive: dict) -> str:
    """The explicit root id, or the only parentless non-hidden session."""
    meta = archive.get("meta") or {}
    sessions = archive.get("sessions") or {}
    sid = str(meta.get("session_id") or "")
    if sid in sessions:
        return sid
    for key, export in sessions.items():
        info = (export or {}).get("info") or {}
        title = str(info.get("title") or "")
        if not info.get("parentID") and not title.startswith("magic-context-"):
            return key
    raise RuntimeError("archive has no root session")


def _import(archive: dict, opencode: str, workdir: Path) -> str:
    """Import every session in the archive; return the verified root id."""
    sessions = archive.get("sessions") or {}
    if not sessions:
        raise RuntimeError("archive holds no sessions")
    root = _root_session(archive)
    # Root first, then the rest; import has no parent foreign key.
    order = [root] + [sid for sid in sessions if sid != root]
    for sid in order:
        path = workdir / f"{sid}.json"
        path.write_text(json.dumps(sessions[sid], ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(
            [opencode, "import", "--pure", str(path)],
            capture_output=True, text=True, timeout=300,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise RuntimeError(f"opencode import failed for {sid}: "
                               f"{err[-1][:200] if err else proc.returncode}")
    # Verify the root landed with its messages (a cheap export, no model call).
    proc = subprocess.run(
        [opencode, "export", "--pure", root],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError("imported session did not export back")
    try:
        check = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"exported session unreadable: {exc}") from exc
    if not (check.get("messages") or []):
        raise RuntimeError("imported session has no messages")
    return root


def cmd_fetch(args: argparse.Namespace) -> int:
    state_key = (args.state_key or os.environ.get("SESSION_STATE_KEY", "")).strip()
    out = Path(args.out) if args.out else None
    if not state_key:
        print("state: none (SESSION_STATE_KEY not set)")
        return 0
    token = (args.token or os.environ.get("GITHUB_TOKEN")
             or os.environ.get("GH_TOKEN") or "").strip()
    opencode = args.opencode or shutil.which("opencode") or ""
    if not opencode:
        print("state: none (opencode not found)")
        return 0

    candidates: list[tuple[str, bytes]] = []
    if args.from_file:
        candidates.append((Path(args.from_file).name, Path(args.from_file).read_bytes()))
    else:
        if not token:
            print("state: none (no artifact token)")
            return 0
        prefix = f"state-{_slug(args.lane)}-{_slug(args.thread)}-"
        try:
            arts = _artifacts(args.repo, prefix, token)
        except Exception as exc:  # noqa: BLE001 - never fail the run
            print(f"state: none (artifact list failed: {exc})")
            return 0
        for art in arts[:3]:
            try:
                candidates.append((str(art.get("name")), _download(args.repo, art, token)))
            except Exception as exc:  # noqa: BLE001
                print(f"state: skip {art.get('name')} (download failed: {exc})")

    workdir = Path(tempfile.mkdtemp(prefix="mirrobot-state-"))
    try:
        os.chmod(workdir, 0o700)
        for name, blob in candidates:
            try:
                archive = json.loads(mrb3.open_state(blob, state_key).decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                print(f"state: skip {name} (decrypt failed: {exc})")
                continue
            if archive.get("format") != "mirrobot-archive":
                print(f"state: skip {name} (not a session archive)")
                continue
            meta = archive.get("meta") or {}
            if meta.get("lane") and _slug(str(meta.get("lane"))) != _slug(args.lane):
                print(f"state: skip {name} (lane mismatch)")
                continue
            if meta.get("thread") and _slug(str(meta.get("thread"))) != _slug(args.thread):
                print(f"state: skip {name} (thread mismatch)")
                continue
            try:
                root = _import(archive, opencode, workdir)
            except Exception as exc:  # noqa: BLE001
                print(f"state: skip {name} ({exc})")
                continue
            if out:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(root + "\n", encoding="utf-8")
            print(f"state: restored {root} from {name}")
            return 0
        print("state: none (no usable archive)")
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    fetch = sub.add_parser("fetch", help="download, decrypt and import the newest archive")
    fetch.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    fetch.add_argument("--lane", default="")
    fetch.add_argument("--thread", default="")
    fetch.add_argument("--out", default="")
    fetch.add_argument("--opencode", default="")
    fetch.add_argument("--state-key", default="")
    fetch.add_argument("--token", default="")
    fetch.add_argument("--from-file", default="", help="local archive instead of the API (tests)")
    args = ap.parse_args(argv[1:])
    if args.cmd == "fetch":
        if not args.from_file and (not args.repo or not args.lane or not args.thread):
            print("state: none (repo/lane/thread required without --from-file)")
            return 0
        return cmd_fetch(args)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
