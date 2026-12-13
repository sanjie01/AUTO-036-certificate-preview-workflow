"""Structured JSON Lines logging with redaction of emails and secrets.

Every entry has the same fields: timestamp, event_id, step, status, message,
attempt. Text is redacted *before* it is written, so personal data or keys
never reach the log file even if a caller passes them in by mistake.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from enum import Enum
from pathlib import Path
from typing import Iterable

from workflow.infra.clock import utc_now_iso

MASK = "***REDACTED***"
SECRET_ENV_VARS = ("MOCK_API_KEY",)


class Redactor:
    """Masks emails and anything that looks like a key or token."""

    EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
    # key=value / key: value / "key": "value" where the key name sounds secret.
    KEY_VALUE = re.compile(
        r"(?i)\b([\w-]*(?:api[_-]?key|token|secret|password|passwd)[\w-]*)"
        r"(\s*[\"']?\s*[:=]\s*[\"']?)([^\s\"',;}]+)"
    )
    BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+")
    # Common key formats: sk-..., pk_..., ghp_..., xoxb-...
    TOKEN_PREFIX = re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{8,}\b")

    def __init__(self, secret_values: Iterable[str] = ()) -> None:
        """`secret_values` are exact strings (e.g. the real API key) to always mask."""
        self._secrets = sorted({s for s in secret_values if s and len(s) >= 4}, key=len, reverse=True)

    @classmethod
    def from_env(cls, names: Iterable[str] = SECRET_ENV_VARS) -> Redactor:
        """Build a redactor that also masks the values of secret environment variables."""
        return cls(os.getenv(name, "") for name in names)

    def redact(self, text: str) -> str:
        """Return `text` with secrets replaced by MASK and emails shortened to a***@domain."""
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        text = self.KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
        text = self.BEARER.sub(lambda m: f"{m.group(1)} {MASK}", text)
        text = self.TOKEN_PREFIX.sub(MASK, text)
        return self.EMAIL.sub(r"\1***@\2", text)


class WorkflowLogger:
    """Appends redacted JSON Lines entries to the log file and echoes them to stderr."""

    def __init__(self, log_file: Path, redactor: Redactor | None = None, echo: bool = True) -> None:
        """`echo=False` keeps test output quiet."""
        self._file = log_file
        self._redactor = redactor or Redactor.from_env()
        self._echo = echo
        self._lock = threading.Lock()  # the webhook server can log from several threads

    @property
    def log_file(self) -> Path:
        """Path of the JSON Lines file."""
        return self._file

    def log(
        self,
        event_id: str | None,
        step: str,
        status: str | Enum,
        message: str,
        attempt: int | None = None,
    ) -> dict:
        """Write one entry and return it (handy in tests)."""
        entry = {
            "timestamp": utc_now_iso(),
            "event_id": self._redactor.redact(event_id or "unknown"),
            "step": step,
            "status": status.value if isinstance(status, Enum) else status,
            "message": self._redactor.redact(message),
            "attempt": attempt,
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            with self._file.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        if self._echo:
            tries = f" (attempt {attempt})" if attempt else ""
            print(f"[{entry['event_id']}] {step} -> {entry['status']}{tries}: {entry['message']}",
                  file=sys.stderr)
        return entry
