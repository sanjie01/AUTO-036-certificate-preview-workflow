"""Human approval CLI.

Usage (from the python/ folder):
    python -m workflow.approve --list
    python -m workflow.approve evt-001 --approve --reviewer "Intern"
    python -m workflow.approve evt-001 --reject --reviewer "Intern" --reason "Name misspelled"
"""
from __future__ import annotations

import argparse
import json
import sys

from workflow.approval import ApprovalError, ApprovalService
from workflow.config import ConfigError, load_env_file
from workflow.infra.state import StateStoreError


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    parser = argparse.ArgumentParser(description="Review certificate previews waiting for approval.")
    parser.add_argument("event_id", nargs="?", help="event to approve or reject")
    parser.add_argument("--list", action="store_true", help="show events waiting for approval")
    decision = parser.add_mutually_exclusive_group()
    decision.add_argument("--approve", action="store_true", help="approve and deliver (mock)")
    decision.add_argument("--reject", action="store_true", help="reject; nothing is delivered")
    parser.add_argument("--reviewer", help="name of the person deciding")
    parser.add_argument("--reason", help="why the preview is rejected (required with --reject)")
    return parser


def print_pending(service: ApprovalService) -> None:
    """Print a short table of pending previews."""
    pending = service.list_pending()
    if not pending:
        print("No previews waiting for approval.")
        return
    print(f"{len(pending)} preview(s) waiting for approval:\n")
    print(f"{'EVENT_ID':<12} {'CERTIFICATE_ID':<16} {'PARTICIPANT':<20} PREVIEW")
    for record in pending:
        fields = record.get("certificate_fields", {})
        print(f"{record['event_id']:<12} {record.get('certificate_id', ''):<16} "
              f"{fields.get('participant_name', ''):<20} {record.get('preview_path', '')}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the chosen action."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.list and not (args.event_id and (args.approve or args.reject)):
        parser.error("use --list, or give an event_id with --approve or --reject")

    load_env_file()
    try:
        service = ApprovalService.from_settings()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    try:
        if args.list:
            print_pending(service)
            return 0
        if args.approve:
            result = service.approve(args.event_id, args.reviewer)
        else:
            result = service.reject(args.event_id, args.reviewer, args.reason)
    except (ApprovalError, StateStoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
