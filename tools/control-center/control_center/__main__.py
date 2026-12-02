"""Command-line entry point for the control center."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from . import __version__
from .apply import plan_all, summarize
from .config import CONFIG_NAME, ConfigError, ensure_config, find_repo_root, load_config
from .diff import colored
from .doctor import run_doctor
from .gh import Gh


def _print_report(report) -> None:
    for check in report.ordered():
        print(f"[{check.status:4}] {check.name}: {check.detail}")
        if check.status != "ok" and check.fix:
            print(f"       fix: {check.fix}")
    print(f"\n{report.ok} ok, {report.warn} warn, {report.fail} fail")


def _print_plan(plan, gh: Gh) -> None:
    console = Console()
    mode = "DRY RUN, nothing will be written" if gh.dry_run else "APPLY"
    console.print(f"[bold]{plan.title}[/]  ({mode})")
    for line in colored(plan.lines()):
        console.print(line, markup=False, highlight=False)


def _confirm(question: str) -> bool:
    try:
        answer = input(f"{question} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mirrobot-control-center",
        description="Review and apply the Mirrobot repository setup.",
    )
    parser.add_argument("--repo", help="owner/name; another repository needs a matching [profiles.\"...\"] table")
    parser.add_argument("--config", type=Path, help=f"path to {CONFIG_NAME}")
    parser.add_argument("--apply", action="store_true", help="turn dry-run off")
    parser.add_argument("--reset-secrets", action="store_true", help="also re-set secrets that already exist")
    parser.add_argument("--yes", action="store_true", help="apply without the confirmation prompt")
    parser.add_argument("--doctor", action="store_true", help="run the read-only doctor and exit")
    parser.add_argument(
        "--apply-all",
        action="store_true",
        help="show the full plan as a diff and exit; add --apply to write it",
    )
    parser.add_argument("--init-config", action="store_true", help="create control-center.toml")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    try:
        root = find_repo_root()
        if args.init_config:
            print(ensure_config(root))
            return 0
        config = load_config(root, args.config, repo=args.repo)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.apply:
        config.dry_run = False
    if args.reset_secrets:
        config.reset_secrets = True
    gh = Gh(repo=config.repo, dry_run=config.dry_run)

    if args.doctor:
        report = run_doctor(config, gh)
        _print_report(report)
        return 1 if report.fail else 0

    if args.apply_all:
        plan = plan_all(config, gh, reset_secrets=config.reset_secrets)
        _print_plan(plan, gh)
        verb = "would" if gh.dry_run else "will"
        print(
            f"{verb} apply {len(plan.changes)} change(s); "
            f"{len(plan.skipped)} unchanged; {len(plan.errors)} error(s)"
        )
        if plan.errors:
            for error in plan.errors:
                print(f"error    {error}", file=sys.stderr)
            return 1
        if gh.dry_run:
            return 0
        if not args.yes and not _confirm(f"Apply {len(plan.changes)} change(s) to {config.repo}?"):
            print("aborted; nothing was written")
            return 1
        result = plan.execute()
        for error in result.errors:
            print(f"error    {error}", file=sys.stderr)
        print(summarize(result, gh.dry_run))
        return 1 if result.errors else 0

    from .app import run_tui

    run_tui(config, gh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
