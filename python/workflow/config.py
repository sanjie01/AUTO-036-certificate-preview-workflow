"""All tunable settings in one place: eligibility thresholds, retry policy, paths.

Change a threshold here and every part of the workflow picks it up.
Retry timings can be overridden with environment variables so tests run fast.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# python/ folder: everything (logs, output, data) is created relative to it.
BASE_DIR: Path = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class EligibilityRules:
    """Thresholds a participant must meet to get a certificate."""

    min_score: float = 70
    min_attendance_pct: float = 80
    require_assessments_passed: bool = True
    require_active_in_registry: bool = True


@dataclass(frozen=True)
class RetrySettings:
    """Bounded retry policy: delays are base_delay * 2**(attempt-1) -> 0.5s, 1s, 2s."""

    max_attempts: int = 3
    base_delay_seconds: float = 0.5

    @classmethod
    def from_env(cls) -> RetrySettings:
        """Read RETRY_MAX_ATTEMPTS / RETRY_BASE_DELAY from the environment, if set."""
        return cls(
            max_attempts=int(os.getenv("RETRY_MAX_ATTEMPTS", cls.max_attempts)),
            base_delay_seconds=float(os.getenv("RETRY_BASE_DELAY", cls.base_delay_seconds)),
        )


@dataclass(frozen=True)
class Paths:
    """Where the workflow reads templates and writes its runtime files."""

    base: Path = BASE_DIR
    templates: Path = field(default=BASE_DIR / "templates")
    logs: Path = field(default=BASE_DIR / "logs")
    previews: Path = field(default=BASE_DIR / "output" / "previews")
    outbox: Path = field(default=BASE_DIR / "output" / "outbox")
    data: Path = field(default=BASE_DIR / "data")
    dead_letter: Path = field(default=BASE_DIR / "data" / "dead_letter")

    @property
    def state_file(self) -> Path:
        """JSON file that remembers every event_id we have processed."""
        return self.data / "state.json"

    @property
    def log_file(self) -> Path:
        """JSON Lines log file."""
        return self.logs / "workflow.log"


@dataclass(frozen=True)
class Settings:
    """Top-level settings object passed into the pipeline."""

    eligibility: EligibilityRules = field(default_factory=EligibilityRules)
    retry: RetrySettings = field(default_factory=RetrySettings.from_env)
    paths: Paths = field(default_factory=Paths)
