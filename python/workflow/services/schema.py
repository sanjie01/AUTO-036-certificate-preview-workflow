"""Validation: turn an untrusted raw payload into a typed CertificateRequest.

The validator never raises on bad input. It collects every problem it finds and
returns them in a ValidationResult, so an invalid event is rejected safely and
its log entry lists everything that was wrong at once.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Callable

from workflow.models import CertificateRequest, Course, Participant, ValidationResult

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# event_id becomes part of file names, so only safe characters are allowed.
EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_MISSING = object()


class RequestValidator:
    """Checks a certificate-request payload against the input schema rules."""

    def __init__(self, today: Callable[[], date] = date.today) -> None:
        """`today` is injectable so tests can pin the date."""
        self._today = today

    def validate(self, payload: Any) -> ValidationResult:
        """Validate a payload and return a request (if valid) plus all errors found."""
        if not isinstance(payload, dict):
            return ValidationResult(errors=["payload: must be a JSON object"])

        errors: list[str] = []
        event_id = self._event_id(payload, errors)
        submitted_at = self._datetime(payload, "submitted_at", errors)
        participant = self._participant(payload, errors)
        course = self._course(payload, errors)
        score = self._percentage(payload, "score", errors)
        attendance = self._percentage(payload, "attendance_pct", errors)
        passed = self._boolean(payload, "assessments_passed", errors)

        if errors:
            return ValidationResult(errors=errors)

        request = CertificateRequest(
            event_id=event_id,  # type: ignore[arg-type]  (checked above)
            submitted_at=submitted_at,  # type: ignore[arg-type]
            participant=participant,  # type: ignore[arg-type]
            course=course,  # type: ignore[arg-type]
            score=score,  # type: ignore[arg-type]
            attendance_pct=attendance,  # type: ignore[arg-type]
            assessments_passed=passed,  # type: ignore[arg-type]
        )
        return ValidationResult(request=request)

    # ---- nested sections -------------------------------------------------

    def _event_id(self, payload: dict, errors: list[str]) -> str | None:
        """Require a non-empty event_id made of safe file-name characters."""
        value = self._string(payload, "event_id", errors)
        if value is not None and not EVENT_ID_PATTERN.match(value):
            errors.append("event_id: use only letters, digits, '.', '_' or '-' (max 64 characters)")
            return None
        return value

    def _participant(self, payload: dict, errors: list[str]) -> Participant | None:
        """Validate the `participant` object."""
        section = self._section(payload, "participant", errors)
        if section is None:
            return None
        pid = self._string(section, "id", errors, prefix="participant")
        name = self._string(section, "full_name", errors, prefix="participant")
        email = self._email(section, "email", errors, prefix="participant")
        if pid is None or name is None or email is None:
            return None
        return Participant(id=pid, full_name=name, email=email)

    def _course(self, payload: dict, errors: list[str]) -> Course | None:
        """Validate the `course` object; completion_date must not be in the future."""
        section = self._section(payload, "course", errors)
        if section is None:
            return None
        cid = self._string(section, "id", errors, prefix="course")
        title = self._string(section, "title", errors, prefix="course")
        completed = self._date(section, "completion_date", errors, prefix="course")
        if completed is not None and completed > self._today():
            errors.append("course.completion_date: must not be in the future")
            completed = None
        if cid is None or title is None or completed is None:
            return None
        return Course(id=cid, title=title, completion_date=completed)

    # ---- field checks ----------------------------------------------------

    @staticmethod
    def _path(prefix: str, key: str) -> str:
        """Build a readable field path like `participant.email`."""
        return f"{prefix}.{key}" if prefix else key

    def _get(self, data: dict, key: str, errors: list[str], prefix: str) -> Any:
        """Return the value, or record a 'required' error and return _MISSING."""
        if data.get(key) is None:
            errors.append(f"{self._path(prefix, key)}: is required")
            return _MISSING
        return data[key]

    def _section(self, payload: dict, key: str, errors: list[str]) -> dict | None:
        """Return a nested object, or record an error if it is missing / not an object."""
        value = self._get(payload, key, errors, "")
        if value is _MISSING:
            return None
        if not isinstance(value, dict):
            errors.append(f"{key}: must be an object")
            return None
        return value

    def _string(self, data: dict, key: str, errors: list[str], prefix: str = "") -> str | None:
        """Require a non-empty string (surrounding whitespace is stripped)."""
        value = self._get(data, key, errors, prefix)
        if value is _MISSING:
            return None
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{self._path(prefix, key)}: must be a non-empty string")
            return None
        return value.strip()

    def _email(self, data: dict, key: str, errors: list[str], prefix: str = "") -> str | None:
        """Require a string that looks like an email address."""
        value = self._string(data, key, errors, prefix)
        if value is None:
            return None
        if not EMAIL_PATTERN.match(value):
            errors.append(f"{self._path(prefix, key)}: invalid email format")
            return None
        return value

    def _date(self, data: dict, key: str, errors: list[str], prefix: str = "") -> date | None:
        """Require an ISO date string (YYYY-MM-DD)."""
        value = self._string(data, key, errors, prefix)
        if value is None:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            errors.append(f"{self._path(prefix, key)}: must be an ISO date (YYYY-MM-DD)")
            return None

    def _datetime(self, data: dict, key: str, errors: list[str], prefix: str = "") -> datetime | None:
        """Require an ISO 8601 timestamp, e.g. 2026-12-10T09:00:00Z."""
        value = self._string(data, key, errors, prefix)
        if value is None:
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            errors.append(f"{self._path(prefix, key)}: must be an ISO 8601 timestamp")
            return None

    def _percentage(self, data: dict, key: str, errors: list[str]) -> float | None:
        """Require a number between 0 and 100 (booleans are rejected)."""
        value = self._get(data, key, errors, "")
        if value is _MISSING:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"{key}: must be a number")
            return None
        if not 0 <= value <= 100:
            errors.append(f"{key}: must be between 0 and 100 (got {value})")
            return None
        return float(value)

    def _boolean(self, data: dict, key: str, errors: list[str]) -> bool | None:
        """Require a real JSON boolean (true/false), not "yes" or 1."""
        value = self._get(data, key, errors, "")
        if value is _MISSING:
            return None
        if not isinstance(value, bool):
            errors.append(f"{key}: must be true or false")
            return None
        return value
