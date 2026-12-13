"""Idempotency store: remembers every event_id and its current status.

Stored as one JSON file (data/state.json). Writes go to a temp file first and
are then swapped in, so a crash mid-write never leaves a half-written file.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

from workflow.infra.clock import utc_now_iso
from workflow.models import Status

# Statuses that may be processed again if the same event_id arrives.
REPROCESSABLE = {Status.FAILED.value}


class StateStoreError(Exception):
    """The state file cannot be read. Processing stops so duplicate protection is not lost."""


class StateStore:
    """JSON-file store keyed by event_id."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def get(self, event_id: str) -> dict[str, Any] | None:
        """Return a copy of the record for `event_id`, or None."""
        with self._lock:
            record = self._read().get(event_id)
        return copy.deepcopy(record)

    def all(self) -> dict[str, dict[str, Any]]:
        """Return a copy of every record."""
        with self._lock:
            return copy.deepcopy(self._read())

    def claim(self, event_id: str) -> tuple[bool, dict[str, Any]]:
        """Register a new event in one locked step.

        Returns (True, new_record) for a new event, or (False, existing_record)
        for a duplicate. A FAILED event can be claimed again (a resend after an
        outage is the way to recover it).
        """
        with self._lock:
            data = self._read()
            existing = data.get(event_id)
            if existing and existing["status"] not in REPROCESSABLE:
                return False, copy.deepcopy(existing)
            now = utc_now_iso()
            record = {
                "event_id": event_id,
                "status": Status.RECEIVED.value,
                "created_at": existing["created_at"] if existing else now,
                "updated_at": now,
                "history": (existing or {}).get("history", []) + [
                    {"status": Status.RECEIVED.value, "at": now}
                ],
            }
            data[event_id] = record
            self._write(data)
            return True, copy.deepcopy(record)

    def update(self, event_id: str, status: Status, **fields: Any) -> dict[str, Any]:
        """Set a new status (plus any extra fields) and append it to the history."""
        with self._lock:
            data = self._read()
            if event_id not in data:
                raise KeyError(f"unknown event_id: {event_id}")
            now = utc_now_iso()
            record = data[event_id]
            record.update(fields)
            record["status"] = status.value
            record["updated_at"] = now
            record.setdefault("history", []).append({"status": status.value, "at": now})
            self._write(data)
            return copy.deepcopy(record)

    # ---- file access (call only while holding the lock) -------------------

    def _read(self) -> dict[str, dict[str, Any]]:
        """Load the file. A broken file raises StateStoreError and is never reset automatically:
        an empty store would forget sent events and could deliver a certificate twice."""
        if not self._path.exists():
            return {}
        name = f"{self._path.parent.name}/{self._path.name}"
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise StateStoreError(
                f"{name} is corrupt ({exc}); fix or restore it. It is not reset automatically, "
                "because that would remove duplicate protection"
            ) from exc
        if not isinstance(data, dict):
            raise StateStoreError(f"{name} must contain a JSON object; fix or restore it")
        return data

    def _write(self, data: dict[str, dict[str, Any]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path)
