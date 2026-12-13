"""All tunable settings in one place: eligibility thresholds, retry policy, paths.

Change a threshold here and every part of the workflow picks it up.
Retry timings can be overridden with environment variables so tests run fast.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

# python/ folder: everything (logs, output, data) is created relative to it.
BASE_DIR: Path = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A setting from .env or the environment has an invalid value."""


def env_int(name: str, default: int, minimum: int) -> int:
    """Read a whole-number setting; raise ConfigError with a clear message if it is bad."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = minimum - 1  # forces the error below
    if value < minimum:
        raise ConfigError(f"{name} must be a whole number >= {minimum} (got {raw!r})")
    return value


def env_float(name: str, default: float, minimum: float) -> float:
    """Read a number setting; raise ConfigError with a clear message if it is bad."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < minimum:
        raise ConfigError(f"{name} must be a number >= {minimum:g} (got {raw!r})")
    return value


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

    def __post_init__(self) -> None:
        """Reject values that would make retries unbounded or meaningless."""
        if self.max_attempts < 1:
            raise ConfigError(f"RETRY_MAX_ATTEMPTS must be at least 1 (got {self.max_attempts})")
        if not math.isfinite(self.base_delay_seconds) or self.base_delay_seconds < 0:
            raise ConfigError(f"RETRY_BASE_DELAY must be >= 0 (got {self.base_delay_seconds})")

    @classmethod
    def from_env(cls) -> RetrySettings:
        """Read RETRY_MAX_ATTEMPTS / RETRY_BASE_DELAY from the environment, if set."""
        return cls(
            max_attempts=env_int("RETRY_MAX_ATTEMPTS", cls.max_attempts, minimum=1),
            base_delay_seconds=env_float("RETRY_BASE_DELAY", cls.base_delay_seconds, minimum=0),
        )


@dataclass(frozen=True)
class Paths:
    """Where the workflow reads templates and writes its runtime files.

    Runtime folders hang off `base`, so tests can point `base` at a temp folder.
    """

    base: Path = BASE_DIR
    templates: Path = BASE_DIR / "templates"

    @property
    def template_file(self) -> Path:
        """The HTML certificate template."""
        return self.templates / "certificate_template.html"

    @property
    def log_file(self) -> Path:
        """JSON Lines log file."""
        return self.base / "logs" / "workflow.log"

    @property
    def previews(self) -> Path:
        """Folder for watermarked certificate previews."""
        return self.base / "output" / "previews"

    @property
    def outbox(self) -> Path:
        """Folder the mock delivery connector 'sends' to."""
        return self.base / "output" / "outbox"

    @property
    def state_file(self) -> Path:
        """JSON file that remembers every event_id we have processed."""
        return self.base / "data" / "state.json"

    @property
    def dead_letter(self) -> Path:
        """Folder for events that failed after all retries."""
        return self.base / "data" / "dead_letter"


PREVIEW_WATERMARK = "PREVIEW — NOT VALID UNTIL APPROVED"


def load_env_file(path: Path = BASE_DIR / ".env") -> None:
    """Load KEY=VALUE lines from a .env file into os.environ.

    Values already set in the real environment win, so a PowerShell
    `$env:MOCK_REGISTRY_FAIL_TIMES=2` overrides the file.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass(frozen=True)
class Settings:
    """Top-level settings object passed into the pipeline."""

    eligibility: EligibilityRules = field(default_factory=EligibilityRules)
    retry: RetrySettings = field(default_factory=RetrySettings.from_env)
    paths: Paths = field(default_factory=Paths)
