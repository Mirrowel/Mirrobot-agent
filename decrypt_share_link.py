#!/usr/bin/env python3
"""Mirrobot share-link decryptor + session viewer.

Upstream opencode discontinued share links; the platform now produces
encrypted session archives (MRB3) plus, optionally, live share URLs on
our own worker. This tool decrypts both and the legacy MRB1 live link.
An archive carries the raw `opencode export` family; a snapshot artifact
is stored separately only when there is no live share (or when policy
says so) and is fetched on demand. Decrypting offers to save them to a
sessions/ folder beside this script and opens the snapshot straight from
disk (file://); nothing is downloaded or written without consent.
No viewer server, no ports, no dist, no node needed locally.

Wire formats:
  MRB1.<b64>                    legacy: RSA-OAEP(share URL)
  MRB3.<b64>                    current: xz payload, AES-256-CBC + HMAC,
                               content key wrapped for the operator (RSA)
                               and the workflow (SESSION_STATE_KEY).
                               kind=meta points at the archive (and its
                               optional snapshot) Actions artifacts;
                               format=mirrobot-archive carries sessions.

Usage:
  python decrypt_share_link.py                 # interactive TUI (rich if installed)
  python decrypt_share_link.py "<pasted text>" # one-shot decrypt
  python decrypt_share_link.py "<blob>" --open # decrypt, save, open browser
  python decrypt_share_link.py "<blob>" --save # decrypt + save, no browser
  python decrypt_share_link.py --file <enc>    # decrypt an artifact file
  python decrypt_share_link.py run <run-id>    # one run: live link first
  python decrypt_share_link.py setup           # keygen + push repo secret
  python decrypt_share_link.py library         # list cached sessions
  python decrypt_share_link.py config show
  python decrypt_share_link.py config set <key> <value>
  python decrypt_share_link.py --self-test

The run browser lists thread/compliance/guest runs (paginated, grouped by
thread) and reads the live share URL from the job's annotation, so it works
while the run is still going and downloads nothing for the link. Artifacts
(state archive, offline snapshot) are offered afterwards. Public repos need
no token; private repos need one with Checks: read (settings, `--token`, a
gh login, or GITHUB_TOKEN). `rich` is optional: without it the TUI falls
back to plain text.

Config: ~/.config/mirrobot/config.json
  private_key_path   (default ~/.config/mirrobot/share-link.pem, env
                      MIRROBOT_SHARE_KEY overrides)
  persist            (default false - the decryption log stays off;
                      created only on change)
  log_path           (default ~/.config/mirrobot/decryptions.jsonl)
  session_cache_days (default 30; library session directories older than
                      this are evicted on each run. 0 = keep forever)
  library_dir        (default ./sessions beside this script)
  github_token       (optional; private repos + artifact downloads)
  repo               (optional owner/name; default gh repo / git remote)

Requires `openssl` on PATH (Git for Windows, macOS, Linux all ship it);
`gh` is optional (repo/token discovery only).
"""

from __future__ import annotations

import base64
import io
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path

# Locale-proof console output (box-drawing chars die on cp1251 consoles).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import mrb3

try:  # optional TUI layer; the tool stays usable without it
    from rich.console import Console
    from rich.markup import escape as rich_escape
    from rich.panel import Panel
    from rich.prompt import Prompt as RichPrompt
    from rich.table import Table
    HAVE_RICH = True
    CONSOLE = Console(highlight=False)
except Exception:  # noqa: BLE001 - rich is a convenience, not a requirement
    HAVE_RICH = False
    CONSOLE = None

BLOB_RE = re.compile(r"MRB1\.([A-Za-z0-9+/=]+)")
BLOB3_RE = re.compile(r"MRB3\.([A-Za-z0-9+/=]+)")
CTX_RE = re.compile(r"^context:\s*(.+)$", re.MULTILINE)

CONFIG_DIR = Path.home() / ".config" / "mirrobot"
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_KEY = CONFIG_DIR / "share-link.pem"
DEFAULT_LOG = CONFIG_DIR / "decryptions.jsonl"
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_LIBRARY = SCRIPT_DIR / "sessions"
# Pre-2026-11 default; a config still carrying it migrates to the tool-local
# folder so decrypted sessions stop landing in the global cache.
LEGACY_GLOBAL_LIBRARY = Path.home() / ".cache" / "mirrobot" / "sessions"

DEFAULTS = {
    "private_key_path": str(DEFAULT_KEY),
    "persist": False,
    "log_path": str(DEFAULT_LOG),
    "session_cache_days": 30,
    "library_dir": str(DEFAULT_LIBRARY),
    "github_token": "",
    "repo": "",
}


# ----------------------------------------------------------------------------
# config
# ----------------------------------------------------------------------------

def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    if str(cfg.get("library_dir", "")) == str(LEGACY_GLOBAL_LIBRARY):
        cfg["library_dir"] = str(DEFAULT_LIBRARY)
    if os.environ.get("MIRROBOT_SHARE_KEY"):
        cfg["private_key_path"] = os.environ["MIRROBOT_SHARE_KEY"]
    return cfg


def save_config(cfg: dict) -> None:
    clean = {k: cfg[k] for k in DEFAULTS if k in cfg}
    if os.environ.get("MIRROBOT_SHARE_KEY"):
        clean["private_key_path"] = DEFAULTS["private_key_path"]
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(clean, indent=2) + "\n", encoding="utf-8"
    )


# ----------------------------------------------------------------------------
# presentation helpers (rich when available, plain otherwise)
# ----------------------------------------------------------------------------

def ui_rule(title: str = "") -> None:
    if HAVE_RICH:
        CONSOLE.rule(f"[bold cyan]{rich_escape(title)}" if title else "",
                     style="cyan")
    else:
        print()
        if title:
            print(f"── {title} " + "─" * max(0, 52 - len(title)))
        else:
            print("─" * 58)


def ui_panel(body: str, title: str = "") -> None:
    if HAVE_RICH:
        CONSOLE.print(Panel(body, title=title or None,
                            border_style="cyan", expand=False))
    else:
        if title:
            print(f"[{title}]")
        print(body)


def ui_table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    if HAVE_RICH:
        table = Table(title=title or None, title_justify="left",
                      header_style="bold cyan", show_lines=False)
        for col in columns:
            table.add_column(col, overflow="fold")
        for row in rows:
            table.add_row(*[str(c) for c in row])
        CONSOLE.print(table)
    else:
        if title:
            print(f"\n{title}")
        for row in rows:
            print("  " + "  ".join(str(c) for c in row))


def ui_confirm(question: str, default: bool = False) -> bool:
    if not sys.stdin.isatty():
        return default
    if HAVE_RICH:
        try:
            answer = RichPrompt.ask(f"[cyan]{rich_escape(question)}[/cyan]",
                                    choices=["y", "n"],
                                    default="y" if default else "n")
            return answer == "y"
        except (EOFError, KeyboardInterrupt):
            return False
    try:
        raw = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except (EOFError, OSError):
        return False
    return raw in ("y", "yes") if raw else default


def ui_ask(question: str, password: bool = False) -> str:
    if HAVE_RICH:
        try:
            return RichPrompt.ask(f"[cyan]{rich_escape(question)}[/cyan]",
                                  password=password, default="")
        except (EOFError, KeyboardInterrupt):
            return ""
    try:
        if password:
            return getpass.getpass(f"{question}: ")
        return input(f"{question}: ")
    except (EOFError, OSError):
        return ""


def ui_menu(title: str, options: list[tuple[str, str]]) -> str:
    """options = [(key, label)]; returns the chosen key ('' on no input)."""
    if HAVE_RICH and sys.stdin.isatty():
        ui_rule(title)
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column(style="bold cyan", justify="right")
        table.add_column()
        for key, label in options:
            table.add_row(key, label)
        CONSOLE.print(table)
    else:
        print(f"\n{title}")
        for key, label in options:
            print(f"  {key}) {label}")
    try:
        return input("> ").strip().lower()
    except (EOFError, OSError):
        return ""


# ----------------------------------------------------------------------------
# crypto (openssl subprocess)
# ----------------------------------------------------------------------------

def find_openssl() -> str:
    exe = shutil.which("openssl")
    if not exe:
        sys.exit("error: openssl not found on PATH")
    return exe


def openssl_decrypt(openssl: str, key: Path, ciphertext: bytes) -> bytes:
    p = subprocess.run(
        [openssl, "pkeyutl", "-decrypt", "-inkey", str(key),
         "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256"],
        input=ciphertext, capture_output=True,
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode(errors="replace").strip()[:200])
    return p.stdout


def decrypt_blob(blob_b64: str, key_path: Path) -> str:
    ct = base64.b64decode(blob_b64 + "=" * (-len(blob_b64) % 4))
    return openssl_decrypt(find_openssl(), key_path, ct).decode("utf-8")


def parse_input(text: str) -> tuple[str | None, str | None]:
    m = BLOB_RE.search(text)
    ctx_m = CTX_RE.search(text)
    return (m.group(1) if m else None,
            ctx_m.group(1) if ctx_m else None)


def append_log(cfg: dict, line: str, ctx: str | None) -> None:
    if not cfg.get("persist"):
        return
    log = Path(cfg["log_path"])
    log.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"),
             "url": line, "context": ctx or ""}
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------------
# gh (run browser + artifact auto-fetch)
# ----------------------------------------------------------------------------

def find_gh() -> str | None:
    return shutil.which("gh")


def gh_repo(gh: str) -> str | None:
    p = subprocess.run([gh, "repo", "view", "--json", "nameWithOwner",
                        "-q", ".nameWithOwner"], capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return p.stdout.strip()


def gh_token(gh: str) -> str | None:
    p = subprocess.run([gh, "auth", "token"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


TOKEN_OVERRIDE = ""  # --token on the command line
REPO_OVERRIDE = ""   # --repo on the command line


def resolve_token(cfg: dict) -> tuple[str, str]:
    """(token, source) - CLI flag, config, gh CLI login, env, anonymous.

    Public repositories answer runs/jobs/annotations without any token; the
    token only unlocks private repos and artifact downloads.
    """
    if TOKEN_OVERRIDE:
        return TOKEN_OVERRIDE, "--token"
    token = str(cfg.get("github_token") or "").strip()
    if token:
        return token, "config"
    gh = find_gh()
    if gh:
        token = gh_token(gh)
        if token:
            return token, "gh CLI"
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip(), name
    return "", "anonymous (public repos)"


def repo_from_git() -> str | None:
    try:
        p = subprocess.run(["git", "remote", "get-url", "origin"],
                           capture_output=True, text=True)
    except OSError:
        return None
    if p.returncode != 0:
        return None
    m = re.search(r"github\.com[:/]+([^/]+/[^/\s]+?)(?:\.git)?$",
                  p.stdout.strip())
    return m.group(1) if m else None


def resolve_repo(cfg: dict) -> str:
    if REPO_OVERRIDE:
        return REPO_OVERRIDE
    repo = str(cfg.get("repo") or "").strip()
    if repo:
        return repo
    gh = find_gh()
    if gh:
        repo = gh_repo(gh)
        if repo:
            return repo
    return repo_from_git() or ""


def _ssl_context_with_fallback_cas() -> "ssl.SSLContext | None":
    """Windows python often ships without usable CA roots; fall back to
    well-known CA bundles on disk (Git for Windows, curl) when present."""
    import ssl
    candidates = [
        Path(r"C:\Program Files\Git\mingw64\etc\ssl\certs\ca-bundle.crt"),
        Path(r"C:\Program Files\Git\usr\ssl\certs\ca-bundle.crt"),
        Path("/etc/ssl/certs/ca-certificates.crt"),
        Path("/etc/pki/tls/certs/ca-bundle.crt"),
    ]
    for c in candidates:
        if c.exists():
            try:
                return ssl.create_default_context(cafile=str(c))
            except Exception:
                continue
    return None


def _http_get(url: str, headers: dict, timeout: int = 120) -> bytes:
    """GET with CA fallback; Authorization is NEVER forwarded across a
    redirect (the artifact storage host rejects foreign bearer tokens -
    live-caught 401)."""
    import urllib.error
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_NoAuthRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.URLError as exc:
        if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
            raise
        ctx = _ssl_context_with_fallback_cas()
        if not ctx:
            raise
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.read()


class _NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        clean = {k: v for k, v in req.headers.items()
                 if k.lower() not in ("authorization", "user-agent")}
        clean["user-agent"] = "mirrobot-decrypt/1.0"
        new = urllib.request.Request(newurl, headers=clean, method="GET")
        return new


def api_get(url: str, token: str | None) -> bytes:
    headers = {"user-agent": "mirrobot-decrypt/1.0"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    return _http_get(url, headers)


def fetch_artifact_enc(repo: str, run_id: str, name: str, token: str | None) -> bytes:
    """Download an Actions artifact (zip) and return the .enc payload bytes.
    An explicit name matches exactly; without one, the first .enc is used
    (legacy artifacts)."""
    runs = json.loads(api_get(
        f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/artifacts",
        token))
    candidates = runs.get("artifacts", [])
    art = next((a for a in candidates if a.get("name") == name), None) if name else None
    if not art and not name:
        for a in candidates:
            if a.get("name", "").endswith(".enc"):
                art = a
                break
    if not art:
        raise RuntimeError(f"artifact not found in run {run_id}: {name or '(any .enc)'}")
    raw = api_get(art["archive_download_url"], token)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for n in zf.namelist():
            if n.endswith(".enc"):
                return zf.read(n)
    raise RuntimeError("no .enc file inside the artifact zip")


# Archive-producing workflows only; the run browser never lists fixture or
# CI runs.
RUN_PATHS = {
    ".github/workflows/thread-turn.yml": "Thread turn",
    ".github/workflows/compliance-check.yml": "Compliance check",
    ".github/workflows/bot-reply-guest.yml": "Guest reply",
}


def _api_json(url: str, token: str | None):
    """GET + parse; turn auth failures into an actionable message."""
    try:
        return json.loads(api_get(url, token))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise RuntimeError(
                "GitHub answered {0} - private repository? Add a token in "
                "settings (6 -> token, needs Checks: read) or log in with "
                "`gh auth login`.".format(exc.code)) from exc
        raise


def list_runs_page(repo: str, token: str | None, page: int) -> tuple[list[dict], bool]:
    """One API page of archive-producing runs, newest first."""
    data = _api_json(
        f"https://api.github.com/repos/{repo}/actions/runs"
        f"?per_page=100&page={page}", token)
    all_runs = data.get("workflow_runs") or []
    runs = [r for r in all_runs if r.get("path") in RUN_PATHS]
    return runs, len(all_runs) == 100


def run_thread_label(run: dict) -> str:
    """Human thread label from the run name ('Thread turn · pr #32 · mention')."""
    title = str(run.get("name") or "")
    m = re.search(r"·\s*([^·]+?)(?:\s*·|$)", title)
    label = m.group(1).strip() if m else RUN_PATHS.get(
        str(run.get("path") or ""), "run")
    label = re.sub(r"^(pr)\b", "PR", label, flags=re.IGNORECASE)
    label = re.sub(r"^(disc)\b", "Discussion", label, flags=re.IGNORECASE)
    label = re.sub(r"^(issue)\b", "Issue", label, flags=re.IGNORECASE)
    return label or "run"


def run_lane(run: dict) -> str:
    return RUN_PATHS.get(str(run.get("path") or ""), "run")


def live_share_link(repo: str, run: dict, token: str | None, cfg: dict) -> str | None:
    """The live share URL from the run's job annotations (no artifact needed).

    The mid-run announcer posts `::notice title=Live share::MRB1.<...>`;
    annotations are public on public repos and exist while the run is still
    going, so the link is available before any archive is uploaded.
    """
    jobs = _api_json(
        f"https://api.github.com/repos/{repo}/actions/runs/{run['id']}/jobs",
        token).get("jobs") or []
    key = Path(cfg["private_key_path"])
    for job in jobs:
        check_url = job.get("check_run_url")
        if not check_url:
            continue
        try:
            annotations = _api_json(check_url + "/annotations", token)
        except RuntimeError:
            raise
        except urllib.error.HTTPError:
            continue
        for note in annotations if isinstance(annotations, list) else []:
            text = f"{note.get('title') or ''}\n{note.get('message') or ''}"
            m = BLOB_RE.search(text)
            if not m:
                continue
            if not key.exists():
                raise RuntimeError(f"private key not found: {key}")
            return decrypt_blob(m.group(1), key)
    return None


def run_artifacts(repo: str, run: dict, token: str | None) -> list[dict]:
    data = _api_json(
        f"https://api.github.com/repos/{repo}/actions/runs/{run['id']}/artifacts"
        f"?per_page=100", token)
    return [a for a in (data.get("artifacts") or []) if not a.get("expired")]


def fetch_artifact_blob(download_url: str, token: str | None) -> bytes:
    raw = api_get(download_url, token)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            if name.endswith((".enc", ".html")):
                return zf.read(name)
    raise RuntimeError("artifact zip has no payload file")


# ----------------------------------------------------------------------------
# session library (plain files; snapshots open via file://)
# ----------------------------------------------------------------------------

def library_write(cfg: dict, payload: dict,
                  snapshot_html: str | None = None) -> tuple[Path, Path | None]:
    """Write one library entry: <lib>/<runid>-<sid>/ with meta.json,
    exports/<session>.json and snapshot.html when one is supplied or the
    legacy payload embeds it. Returns (entry_dir, snapshot_path_or_None)."""
    lib = Path(cfg["library_dir"])
    lib.mkdir(parents=True, exist_ok=True)
    fmt = payload.get("format")
    inner = payload.get("meta") or {}
    sid = str(inner.get("session_id") or payload.get("session_id") or "session")
    run = str(inner.get("run_id") or payload.get("run_id") or "local")
    # Archive-controlled strings become path parts: keep them to a safe shape.
    safe = lambda v: re.sub(r"[^A-Za-z0-9_.-]", "_", v)[:80] or "x"
    entry = lib / f"{safe(run)}-{safe(sid)}"
    if entry.exists():
        shutil.rmtree(entry, ignore_errors=True)
    entry.mkdir(parents=True)

    if fmt == "mirrobot-archive":
        meta = {k: (inner.get(k) if inner.get(k) is not None else payload.get(k))
                for k in ("repo", "run_id", "lane", "thread", "head", "ts",
                          "session_id", "opencode_version", "live", "snapshot",
                          "snapshot_artifact", "snapshot_note")
                if (inner.get(k) is not None or payload.get(k) is not None)}
        meta["session_id"] = sid
        meta["run_id"] = run
    else:
        meta = {k: payload.get(k) for k in
                ("repo", "run_id", "session_id", "ts", "live", "snapshot", "snapshot_note")
                if payload.get(k) is not None}
    (entry / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    snapshot: Path | None = None
    if fmt in ("mirrobot-archive", "osh-passive"):
        exports = payload.get("sessions") if fmt == "mirrobot-archive" else payload.get("exports")
        edir = entry / "exports"
        edir.mkdir()
        for esid, export in (exports or {}).items():
            (edir / f"{safe(str(esid))}.json").write_text(
                json.dumps(export, ensure_ascii=False), encoding="utf-8")
        html = snapshot_html if fmt == "mirrobot-archive" else payload.get("snapshot_html")
        if html:
            snapshot = entry / "snapshot.html"
            snapshot.write_text(html, encoding="utf-8")
    else:
        # legacy pre-snapshot payloads: raw items, no embedded page
        (entry / "items.json").write_text(
            json.dumps(payload.get("data") or [], ensure_ascii=False),
            encoding="utf-8")

    # Evict expired entries (0 = keep forever).
    days = int(cfg.get("session_cache_days") or 0)
    if days > 0:
        cutoff = time.time() - days * 86400
        for d in lib.iterdir():
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
    return entry, snapshot


def page_url(path: Path) -> str:
    return path.resolve().as_uri()


# ----------------------------------------------------------------------------
# presentation
# ----------------------------------------------------------------------------

def show_result(url: str, ctx: str | None, opened: bool = False) -> None:
    print()
    print("\N{BOX DRAWINGS LIGHT HORIZONTAL}" * 52)
    print("  decrypted:")
    print()
    print(url)  # bare URL on its own line - clickable in most terminals
    print()
    if ctx:
        for part in ctx.split("|"):
            print(f"    {part.strip()}")
        print()
    if opened:
        print("  (opened in browser)")
    print("\N{BOX DRAWINGS LIGHT HORIZONTAL}" * 52)


# ----------------------------------------------------------------------------
# decrypt flows
# ----------------------------------------------------------------------------

def ask(question: str) -> bool:
    """Yes/no on a terminal; piped or redirected input answers no."""
    try:
        if not sys.stdin.isatty():
            return False
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, OSError):
        return False


def _decrypt_mrb3_bytes(blob: bytes, cfg: dict) -> dict:
    """Operator-decrypt an MRB3 blob; returns the JSON payload."""
    key = Path(cfg["private_key_path"])
    if not key.exists():
        raise RuntimeError(f"private key not found: {key}")
    return json.loads(mrb3.open_operator(blob, key, find_openssl()).decode("utf-8"))


def _fetch_snapshot_html(meta: dict, cfg: dict, token: str | None) -> str | None:
    """Download and decrypt the stored snapshot artifact named in meta."""
    name = meta.get("snapshot_artifact")
    repo = str(meta.get("repo") or "")
    run = str(meta.get("run_id") or "")
    if not (name and repo and run and token):
        return None
    try:
        blob = fetch_artifact_enc(repo, run, name, token)
        key = Path(cfg["private_key_path"])
        return mrb3.open_operator(blob, key, find_openssl()).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - degrade to exports/live
        print(f"snapshot artifact unavailable: {exc}")
        return None


def _present_archive(cfg: dict, archive: dict, snapshot_html: str | None,
                     open_browser: bool, assume_yes: bool = False) -> bool:
    """Offer to save one decrypted family archive and show its best view."""
    meta = archive.get("meta") or {}
    live = meta.get("live") or {}
    sid = str(meta.get("session_id") or archive.get("session_id") or "?")
    run = str(meta.get("run_id") or archive.get("run_id") or "?")
    bits: list[str] = []
    if meta.get("lane"):
        bits.append(f"{meta['lane']}/{meta.get('thread') or '?'}")
    bits += [f"session {sid}", str(meta.get("repo") or archive.get("repo") or "?"), f"run {run}"]
    if live.get("url"):
        bits.append(f"live share {live.get('status') or '?'}"
                    f" (gated {'yes' if live.get('gated') else 'no'})")
    bits.append(f"snapshot {'stored' if snapshot_html else (meta.get('snapshot') or 'none')}")
    ctx = " | ".join(bits)
    lib = Path(cfg["library_dir"])
    what = "offline snapshot + exports" if snapshot_html else "session exports"
    if not (assume_yes or ask(f"Save the {what} to {lib}?")):
        print()
        print("  decrypted: " + ctx)
        print("  not saved. Re-run with --save to write it, or --open to write and view.")
        return True
    entry, snap = library_write(cfg, archive, snapshot_html)
    if snap:
        url = page_url(snap)
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        show_result(url, ctx, open_browser)
    elif live.get("url"):
        # No stored page (auto + live): the live share is the viewer.
        url = live["url"]
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        show_result(url, ctx + " | live page", open_browser)
    else:
        note = meta.get("snapshot_note") or "no stored snapshot; session exports only"
        show_result(page_url(entry), ctx + " | " + note, False)
    append_log(cfg, page_url(entry), ctx)
    return True


def handle_mrb3_meta(payload: dict, cfg: dict, open_browser: bool,
                     assume_yes: bool = False) -> bool:
    """Handle the sealed meta blob from a run summary: live link + archive."""
    repo = str(payload.get("repo") or "")
    run = str(payload.get("run_id") or "")
    live = payload.get("live") or {}
    if not live and payload.get("url"):
        live = {"url": payload.get("url"), "status": payload.get("share_status"),
                "gated": payload.get("share_gated")}
    artifact = payload.get("artifact")
    bits: list[str] = []
    if payload.get("lane"):
        bits.append(f"{payload['lane']}/{payload.get('thread') or '?'}")
    bits += [f"session {payload.get('session_id', '?')}", repo or "?", f"run {run or '?'}"]
    if live.get("url"):
        bits.append(f"live share {live.get('status') or '?'}"
                    f" (gated {'yes' if live.get('gated') else 'no'})")
    ctx = " | ".join(bits)
    if live.get("url") and not artifact:
        if open_browser:
            try:
                webbrowser.open(live["url"])
            except Exception:
                pass
        show_result(live["url"], ctx, open_browser)
        if cfg.get("persist"):
            append_log(cfg, live["url"], ctx)
        return True
    if not artifact:
        print("meta blob carries no session artifact")
        return False
    token, source = resolve_token(cfg)
    if not token:
        print("no GitHub token found; downloads on a private repo need one "
              "(settings -> GitHub token). The live link above works without it.")
        return bool(live.get("url"))
    if not (assume_yes or ask(
            f"Download and decrypt the session archive {artifact} from {repo} run {run}?")):
        print("archive not downloaded. Re-run with --save to fetch and write it, "
              "--open to fetch and view it, or download it manually.")
        return bool(live.get("url"))
    print(f"fetching archive {artifact} from {repo} run {run} ...")
    try:
        enc = fetch_artifact_enc(repo, run, artifact, token)
        archive = _decrypt_mrb3_bytes(enc, cfg)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"archive fetch/decrypt failed: {exc}")
        return bool(live.get("url"))
    meta = archive.get("meta") or {}
    snapshot_html = _fetch_snapshot_html(
        {**payload, **{k: v for k, v in meta.items() if v is not None}}, cfg, token)
    return _present_archive(cfg, archive, snapshot_html, open_browser, assume_yes=True)


def handle_mrb3_archive(blob: bytes, cfg: dict, open_browser: bool,
                        assume_yes: bool = False) -> bool:
    """Handle a downloaded MRB3 archive file (magic bytes, not base64)."""
    try:
        archive = _decrypt_mrb3_bytes(blob, cfg)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}")
        return False
    meta = archive.get("meta") or {}
    token, _ = resolve_token(cfg)
    snapshot_html = _fetch_snapshot_html(meta, cfg, token)
    return _present_archive(cfg, archive, snapshot_html, open_browser, assume_yes)


def decrypt_flow(text: str, cfg: dict, open_browser: bool,
                 assume_yes: bool = False) -> bool:
    m3 = BLOB3_RE.search(text)
    if m3:
        try:
            raw = base64.b64decode(m3.group(1) + "=" * (-len(m3.group(1)) % 4))
            payload = _decrypt_mrb3_bytes(raw, cfg)
        except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"error: {exc}")
            return False
        if payload.get("kind") == "meta":
            return handle_mrb3_meta(payload, cfg, open_browser, assume_yes)
        if payload.get("format") == "mirrobot-archive":
            return _present_archive(cfg, payload, None, open_browser, assume_yes)
        print(f"unknown MRB3 payload kind: {payload.get('kind') or payload.get('format')}")
        return False
    blob, ctx = parse_input(text)
    if blob:
        key = Path(cfg["private_key_path"])
        if not key.exists():
            print(f"private key not found: {key}")
            print("set private_key_path in config or $MIRROBOT_SHARE_KEY")
            return False
        try:
            url = decrypt_blob(blob, key)
        except RuntimeError as exc:
            print(f"error: {exc}")
            return False
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        show_result(url, ctx, open_browser)
        if cfg.get("persist"):
            append_log(cfg, url, ctx)
        return True
    print("no MRB1/MRB3 encrypted block found in the input")
    return False


# ----------------------------------------------------------------------------
# setup
# ----------------------------------------------------------------------------

SETUP_STEPS = """
Manual steps (gh CLI not available or not in a repo):
  1. Generate the keypair (once, keep the private key private):
       openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \\
         -out ~/.config/mirrobot/share-link.pem
  2. Export the public key:
       openssl pkey -in ~/.config/mirrobot/share-link.pem -pubout
  3. Add it as the repo secret SESSION_ARTIFACT_PUBKEY:
       Settings -> Secrets and variables -> Actions -> New repository secret
       (or:  gh secret set SESSION_ARTIFACT_PUBKEY --repo OWNER/REPO < pub.pem )
"""


def cmd_setup() -> int:
    cfg = load_config()
    openssl = find_openssl()
    key = Path(cfg["private_key_path"])
    if key.exists():
        print(f"private key already present: {key}")
    else:
        key.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [openssl, "genpkey", "-algorithm", "RSA",
             "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)],
            check=True)
        print(f"generated private key: {key}")
    pub = subprocess.run(
        [openssl, "pkey", "-in", str(key), "-pubout"],
        capture_output=True, check=True).stdout.decode()
    print("\npublic key (for the SESSION_ARTIFACT_PUBKEY repo secret):\n")
    print(pub)
    gh = find_gh()
    if gh:
        repo = gh_repo(gh)
        if repo:
            push = input(f"push as secret SESSION_ARTIFACT_PUBKEY to {repo}? [y/N] ")
            if push.strip().lower() == "y":
                p = subprocess.run(
                    [gh, "secret", "set", "SESSION_ARTIFACT_PUBKEY", "--repo", repo],
                    input=pub.encode())
                print("secret set" if p.returncode == 0 else "secret set failed")
                return 0 if p.returncode == 0 else 1
    print(SETUP_STEPS)
    return 0


# ----------------------------------------------------------------------------
# run browser (annotations carry the live link; artifacts are optional)
# ----------------------------------------------------------------------------

PAGE_SIZE = 30


def _when(run: dict) -> str:
    created = str(run.get("created_at") or "")
    return created[5:16].replace("T", " ")


def _result(run: dict) -> str:
    if run.get("status") != "completed":
        return str(run.get("status") or "?")
    return str(run.get("conclusion") or "?")


def _open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - best effort
        pass


def show_run(cfg: dict, repo: str, run: dict, token: str,
             open_browser: bool, assume_yes: bool = False) -> None:
    """Live link first (annotations), then the downloadable artifacts."""
    ui_rule(f"{run_thread_label(run)} · run #{run.get('run_number')} · {_result(run)}")
    live_failed = False
    try:
        url = live_share_link(repo, run, token, cfg)
    except Exception as exc:  # noqa: BLE001 - the archive path still works
        print(f"live link unavailable: {exc}")
        url = None
        live_failed = True
    if url:
        print("\nLive share (from the run's annotation):")
        print(url)
        print()
        if open_browser or ui_confirm("Open the live share?", default=False):
            _open_url(url)
    elif not live_failed:
        print("no live share annotation (passive-only run, or the share "
              "was not created)")
    try:
        artifacts = run_artifacts(repo, run, token)
    except Exception as exc:  # noqa: BLE001
        print(f"artifacts unavailable: {exc}")
        return
    if not artifacts:
        print("no downloadable artifacts (state expired or the export failed)")
        return
    ui_table("Artifacts", ["name", "size"],
             [[a.get("name"), f"{int(a.get('size_in_bytes') or 0) / 1024:.0f} KB"]
              for a in artifacts])
    state = next((a for a in artifacts
                  if str(a.get("name", "")).startswith("state-")), None)
    snap = next((a for a in artifacts
                 if str(a.get("name", "")).startswith("snapshot-")), None)
    if state:
        if assume_yes or ui_confirm(f"Download and decrypt {state['name']}?", default=False):
            print(f"fetching {state['name']} ...")
            try:
                blob = fetch_artifact_blob(state["archive_download_url"], token)
            except Exception as exc:  # noqa: BLE001
                print(f"download failed: {exc}")
                return
            if blob[:4] == b"MRB3":
                handle_mrb3_archive(blob, cfg, open_browser, True)
            else:
                decrypt_flow(blob.decode("utf-8", errors="replace"),
                             cfg, open_browser, True)
    elif snap:
        if assume_yes or ui_confirm("Download and open the offline snapshot?", default=False):
            try:
                html = fetch_artifact_blob(snap["archive_download_url"], token)
            except Exception as exc:  # noqa: BLE001
                print(f"download failed: {exc}")
                return
            out = Path(cfg["library_dir"]) / "snapshots"
            out.mkdir(parents=True, exist_ok=True)
            target = out / (re.sub(r"[^A-Za-z0-9_.-]", "_", snap["name"]) + ".html")
            target.write_bytes(html)
            _open_url(page_url(target))
            show_result(page_url(target), f"{repo} run #{run.get('run_number')} snapshot")


def tui_browse(cfg: dict) -> None:
    repo = resolve_repo(cfg)
    if not repo:
        print("cannot resolve the repository: run inside a checkout, set "
              "`repo` in config, or pass --repo owner/name")
        return
    token, source = resolve_token(cfg)
    ui_panel(f"{repo}\ntoken: {source}", "Run browser")
    runs: list[dict] = []
    api_page = 1
    more_api = True
    screen = 0
    while True:
        needed = (screen + 1) * PAGE_SIZE
        if len(runs) < needed and more_api:
            try:
                page_runs, more_api = list_runs_page(repo, token, api_page)
            except Exception as exc:  # noqa: BLE001
                print(f"could not list runs: {exc}")
                return
            runs.extend(page_runs)
            api_page += 1
        chunk = runs[screen * PAGE_SIZE:(screen + 1) * PAGE_SIZE]
        if not chunk:
            print("no more runs")
            return
        rows = []
        last_thread = None
        for offset, run in enumerate(chunk):
            number = screen * PAGE_SIZE + offset + 1
            thread = run_thread_label(run)
            rows.append([str(number),
                         thread if thread != last_thread else "",
                         run_lane(run), _when(run), _result(run),
                         f"#{run.get('run_number')}"])
            last_thread = thread
        ui_table(f"Runs in {repo}", ["#", "thread", "lane", "when", "result", "run"], rows)
        choice = ui_menu("select", [
            ("<number>", "inspect a run (live link first)"),
            ("m", "more"),
            ("q", "back"),
        ])
        if choice in ("q", ""):
            return
        if choice == "m":
            if len(runs) <= (screen + 1) * PAGE_SIZE and not more_api:
                print("no more runs")
            else:
                screen += 1
            continue
        if not choice.isdigit():
            continue
        index = int(choice)
        if not (1 <= index <= len(chunk)):
            print(f"pick 1-{len(chunk)}")
            continue
        show_run(cfg, repo, chunk[index - 1], token, open_browser=False)


def cmd_run(cfg: dict, run_id: str, open_browser: bool,
            assume_yes: bool = False) -> int:
    repo = resolve_repo(cfg)
    if not repo:
        print("cannot resolve the repository: run inside a checkout, set "
              "`repo` in config, or pass --repo owner/name")
        return 1
    token, source = resolve_token(cfg)
    print(f"{repo} (token: {source})")
    try:
        run = _api_json(
            f"https://api.github.com/repos/{repo}/actions/runs/{run_id}", token)
    except Exception as exc:  # noqa: BLE001
        print(f"could not read run {run_id}: {exc}")
        return 1
    if run.get("path") not in RUN_PATHS:
        print(f"run {run_id} is {run.get('path') or 'not an archive lane'}; "
              "only thread/compliance/guest runs carry sessions")
    show_run(cfg, repo, run, token, open_browser, assume_yes=assume_yes)
    return 0


def cmd_library(cfg: dict) -> None:
    lib = Path(cfg["library_dir"])
    if not lib.exists():
        print("no session library yet (nothing decrypted)")
        return
    for d in sorted(lib.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir():
            continue
        snap = d / "snapshot.html"
        target = page_url(snap if snap.exists() else d)
        mark = "snapshot" if snap.exists() else "raw"
        print(f"  {datetime.fromtimestamp(d.stat().st_mtime).strftime('%Y-%m-%d %H:%M')}  "
              f"{d.name:46} [{mark}]  {target}")


# ----------------------------------------------------------------------------
# TUI
# ----------------------------------------------------------------------------

def read_paste() -> str:
    print("paste the encrypted block (Enter decrypts as soon as it is complete):")
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        lines.append(line)
        text = "\n".join(lines)
        if BLOB3_RE.search(text) or BLOB_RE.search(text):
            break
        if not line.strip() and lines:
            break
    return "\n".join(lines)


def tui_decrypt(cfg: dict) -> None:
    text = read_paste()
    decrypt_flow(text, cfg, open_browser=True)


def tui_log(cfg: dict) -> None:
    log = Path(cfg["log_path"])
    if not log.exists():
        print("no decryption log yet"
              + ("" if cfg.get("persist") else " (persistence is off)"))
        return
    for raw in log.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(raw)
            print(f"  {e.get('ts','?')}  {e.get('url','?')}")
            if e.get("context"):
                print(f"      {e['context']}")
        except json.JSONDecodeError:
            print(f"  {raw}")


def tui_settings(cfg: dict) -> dict:
    while True:
        print()
        print(f"  private key        : {cfg['private_key_path']}")
        print(f"  persist            : {'on' if cfg.get('persist') else 'off'}")
        print(f"  log file           : {cfg['log_path']}")
        print(f"  session cache days : {cfg.get('session_cache_days', 30)} (0 = keep forever)")
        print(f"  library dir        : {cfg['library_dir']}")
        print(f"  github token       : {'set' if cfg.get('github_token') else 'not set'}")
        print(f"  repo               : {cfg.get('repo') or '(auto: gh / git remote)'}")
        print(f"  config file        : {CONFIG_PATH}"
              + ("" if CONFIG_PATH.exists() else "  (not created yet)"))
        print()
        print("  1) toggle persist      2) set private key path")
        print("  3) set log path        4) set session cache days")
        print("  5) set library dir     6) set GitHub token")
        print("  7) set repo            b) back")
        c = input("> ").strip().lower()
        if c == "1":
            cfg["persist"] = not cfg.get("persist", False)
            save_config(cfg)
            print(f"  persist is now {'on' if cfg['persist'] else 'off'}"
                  " - config file written")
        elif c == "2":
            v = input("  private key path: ").strip()
            if v:
                cfg["private_key_path"] = v
                save_config(cfg)
                print("  saved")
        elif c == "3":
            v = input("  log path: ").strip()
            if v:
                cfg["log_path"] = v
                save_config(cfg)
                print("  saved")
        elif c == "4":
            v = input("  days (0 = keep forever): ").strip()
            if v.isdigit():
                cfg["session_cache_days"] = int(v)
                save_config(cfg)
                print("  saved")
        elif c == "5":
            v = input("  library dir: ").strip()
            if v:
                cfg["library_dir"] = v
                save_config(cfg)
                print("  saved")
        elif c == "6":
            v = ui_ask("GitHub token (input hidden; empty clears)", password=True).strip()
            cfg["github_token"] = v
            save_config(cfg)
            print("  saved" if v else "  cleared")
        elif c == "7":
            v = input("  repo owner/name (empty = auto): ").strip()
            cfg["repo"] = v
            save_config(cfg)
            print("  saved" if v else "  cleared")
        elif c in ("b", "q", ""):
            return cfg


def tui() -> None:
    cfg = load_config()
    while True:
        c = ui_menu("Mirrobot session decryptor", [
            ("1", "decrypt a pasted blob (single Enter)"),
            ("2", "view the decryption log"),
            ("3", "settings (key, token, repo, library)"),
            ("4", "browse runs (live link first)"),
            ("5", "session library"),
            ("6", "setup / keygen"),
            ("q", "quit"),
        ])
        if c == "1":
            tui_decrypt(cfg)
        elif c == "2":
            tui_log(cfg)
        elif c == "3":
            cfg = tui_settings(cfg)
        elif c == "4":
            tui_browse(cfg)
        elif c == "5":
            cmd_library(cfg)
        elif c == "6":
            cmd_setup()
        elif c in ("q", ""):
            return


# ----------------------------------------------------------------------------
# self-test
# ----------------------------------------------------------------------------

def self_test() -> bool:
    openssl = find_openssl()
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        priv, pub = tdir / "k.pem", tdir / "k.pub.pem"
        subprocess.run([openssl, "genpkey", "-algorithm", "RSA",
                        "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(priv)],
                       capture_output=True, check=True)
        subprocess.run([openssl, "pkey", "-in", str(priv), "-pubout",
                        "-out", str(pub)], capture_output=True, check=True)
        pub_pem = pub.read_text()

        # --- MRB1 legacy round-trip
        url = "https://worker.example/s/selftest01"
        ct = subprocess.run(
            [openssl, "pkeyutl", "-encrypt", "-pubin", "-inkey", str(pub),
             "-pkeyopt", "rsa_padding_mode:oaep",
             "-pkeyopt", "rsa_oaep_md:sha256"],
            input=url.encode(), capture_output=True, check=True).stdout
        blob = base64.b64encode(ct).decode()
        got = openssl_decrypt(openssl, priv, ct)
        assert got.decode() == url, "MRB1 round-trip mismatch"
        pasted = f"~ [share link encrypted] MRB1.{blob}\ncontext: test/repo | PR #1"
        b, ctx = parse_input(pasted)
        assert b == blob and ctx == "test/repo | PR #1", "parse mismatch"

        # --- library write smoke (sandboxed cfg, payload shape only)
        cfg = dict(DEFAULTS)
        cfg["library_dir"] = str(tdir / "lib")
        payload = {"format": "osh-passive", "v": 2, "repo": "t/r", "run_id": "42",
                   "session_id": "ses_TEST", "ts": "2026-11-01T00:00:00Z",
                   "live": {"id": "ab", "url": "https://w/s/ab", "status": "completed",
                            "gated": True},
                   "snapshot": "offline",
                   "exports": {"ses_TEST": {"info": {"id": "ses_TEST"},
                                            "messages": [{"info": {"id": "m1"}}]},
                               "ses_CHILD": {"info": {"id": "ses_CHILD",
                                                      "parentID": "ses_TEST"}}},
                   "snapshot_html": "<!doctype html><title>snap</title>"}
        entry, snap = library_write(cfg, payload)
        assert snap and snap.exists(), "snapshot not written"
        assert (entry / "meta.json").exists()
        assert (entry / "exports" / "ses_TEST.json").exists()
        assert (entry / "exports" / "ses_CHILD.json").exists()
        assert "snap" in snap.read_text(encoding="utf-8")

        # --- MRB3 archive + meta round-trip (current format)
        state_key = subprocess.run([openssl, "rand", "-hex", "64"], check=True,
                                   capture_output=True, text=True).stdout.strip()
        archive = {"format": "mirrobot-archive", "v": 3,
                   "meta": {"repo": "t/r", "run_id": "43", "lane": "review",
                            "thread": "pr-9", "session_id": "ses_M3",
                            "opencode_version": "1.19.4", "snapshot": "offline",
                            "snapshot_artifact": "snapshot-review-pr-9-43-1.enc",
                            "live": None},
                   "sessions": {"ses_M3": {"info": {"id": "ses_M3"}, "messages": []}}}
        blob3 = mrb3.seal(json.dumps(archive).encode(), pub_pem, state_key)
        assert blob3[:4] == b"MRB3"
        assert mrb3.open_state(blob3, state_key) == json.dumps(archive).encode()
        wire4 = "MRB3." + base64.b64encode(blob3).decode()
        cfg3 = dict(DEFAULTS)
        cfg3["library_dir"] = str(tdir / "lib3")
        out4 = _decrypt_mrb3_bytes(blob3, {"private_key_path": str(priv)})
        assert out4["format"] == "mirrobot-archive" and out4["meta"]["lane"] == "review"
        entry3, snap3 = library_write(cfg3, out4, "<!doctype html><title>s3</title>")
        assert snap3 and (entry3 / "exports" / "ses_M3.json").exists(), "MRB3 library write"
        wire5 = "MRB3." + base64.b64encode(
            mrb3.seal(json.dumps({"v": 3, "kind": "meta", "run_id": "43"}).encode(),
                      pub_pem)).decode()
        assert BLOB3_RE.search(wire5), "MRB3 wire regex mismatch"

        # --- run-name grouping (the decryptor relies on it for threads)
        assert run_thread_label({"name": "Thread turn · pr #32 · mention"}) == "PR #32"
        assert run_thread_label({"name": "Compliance check · PR #32"}) == "PR #32"
        assert run_thread_label({"name": "Guest reply · owner/repo #5"}) == "owner/repo #5"

        print("self-test: OK (MRB1, MRB3 archive + meta, library write, "
              "run-name grouping)")
        return True


# ----------------------------------------------------------------------------
# entry
# ----------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    global TOKEN_OVERRIDE, REPO_OVERRIDE
    args = argv[1:]
    rest: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--token", "--repo"):
            value = args[index + 1] if index + 1 < len(args) else ""
            if arg == "--token":
                TOKEN_OVERRIDE = value
            else:
                REPO_OVERRIDE = value
            index += 2
            continue
        rest.append(arg)
        index += 1
    if "--self-test" in rest:
        return 0 if self_test() else 1
    # --file <path>: read input (e.g. a downloaded session-*.enc artifact)
    # from a file instead of argv (large artifacts exceed arg limits).
    if rest[:1] == ["--file"] and len(rest) >= 2:
        path = Path(rest[1])
        if not path.exists():
            print(f"file not found: {path}")
            return 1
        want_open = "--open" in rest
        raw = path.read_bytes()
        if raw[:4] == b"MRB3":
            ok = handle_mrb3_archive(raw, load_config(), want_open, True)
        else:
            ok = decrypt_flow(raw.decode("utf-8", errors="replace"),
                              load_config(), want_open,
                              want_open or "--save" in rest)
        return 0 if ok else 1
    want_open = "--open" in rest
    want_save = "--save" in rest
    args = [a for a in rest if a not in ("--open", "--save")]
    if args and args[0] == "setup":
        return cmd_setup()
    if args and args[0] == "run" and len(args) >= 2:
        return cmd_run(load_config(), args[1], want_open,
                       assume_yes=want_open or want_save)
    if args and args[0] == "library":
        cmd_library(load_config())
        return 0
    if args and args[0] == "config":
        cfg = load_config()
        if len(args) >= 2 and args[1] == "set" and len(args) == 4:
            key, value = args[2], args[3]
            if key not in DEFAULTS:
                print(f"unknown key: {key} (valid: {', '.join(DEFAULTS)})")
                return 1
            if key == "persist":
                value = value.lower() in ("1", "true", "on", "yes")
            elif key == "session_cache_days":
                value = int(value)
            cfg[key] = value
            save_config(cfg)
            if key == "github_token":
                print(f"saved github_token (value hidden) -> {CONFIG_PATH}")
            else:
                print(f"saved {key} = {value} -> {CONFIG_PATH}")
            return 0
        shown = dict(cfg)
        if shown.get("github_token"):
            shown["github_token"] = "***"
        print(json.dumps(shown, indent=2))
        return 0
    if args:
        ok = decrypt_flow(" ".join(args), load_config(), want_open,
                          want_open or want_save)
        return 0 if ok else 1
    tui()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
