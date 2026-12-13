"""File/manual trigger: run one event file through the pipeline.

Usage (from the python/ folder):
    python -m workflow.run test_events/valid.json

The step-by-step log is printed to stderr; the final result is printed to
stdout as JSON. Exit code: 0 = handled, 1 = INVALID or FAILED,
2 = could not start (file not readable or invalid configuration).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from workflow.config import ConfigError, load_env_file
from workflow.models import Status
from workflow.pipeline import CertificatePipeline


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run the event, print the result."""
    parser = argparse.ArgumentParser(description="Run one certificate-request event file.")
    parser.add_argument("event_file", type=Path, help="path to a JSON event file")
    args = parser.parse_args(argv)

    load_env_file()
    try:
        raw = args.event_file.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {args.event_file}: {exc.strerror}", file=sys.stderr)
        return 2

    try:
        pipeline = CertificatePipeline.from_settings()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    result = pipeline.process_json(raw, source=f"file {args.event_file.name}")
    print(json.dumps(result.to_dict(), indent=2))
    return 1 if result.status in (Status.INVALID, Status.FAILED) else 0


if __name__ == "__main__":
    sys.exit(main())
