"""Unit tests for RequestValidator."""
from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from workflow.services.schema import RequestValidator

EVENTS = Path(__file__).resolve().parent.parent / "test_events"
FIXED_TODAY = date(2026, 12, 13)


def load(name: str) -> dict:
    """Load a test event file by name."""
    return json.loads((EVENTS / name).read_text(encoding="utf-8"))


@pytest.fixture
def validator() -> RequestValidator:
    return RequestValidator(today=lambda: FIXED_TODAY)


def test_valid_event_builds_request(validator: RequestValidator) -> None:
    result = validator.validate(load("valid.json"))
    assert result.is_valid
    assert result.request.event_id == "evt-001"
    assert result.request.participant.email == "ana.reyes@example.com"
    assert result.request.course.completion_date == date(2026, 12, 1)


def test_invalid_event_reports_every_error(validator: RequestValidator) -> None:
    result = validator.validate(load("invalid.json"))
    assert not result.is_valid
    assert result.request is None
    assert "participant.email: invalid email format" in result.errors
    assert "course.title: is required" in result.errors
    assert any(e.startswith("score: must be between 0 and 100") for e in result.errors)
    assert len(result.errors) == 3


def test_future_completion_date_rejected(validator: RequestValidator) -> None:
    payload = load("valid.json")
    payload["course"]["completion_date"] = "2027-01-01"
    result = validator.validate(payload)
    assert result.errors == ["course.completion_date: must not be in the future"]


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda p: p.update(event_id="  "), "event_id: must be a non-empty string"),
        (lambda p: p.update(event_id="../../evil"),
         "event_id: use only letters, digits, '.', '_' or '-' (max 64 characters)"),
        (lambda p: p.pop("submitted_at"), "submitted_at: is required"),
        (lambda p: p.update(submitted_at="yesterday"), "submitted_at: must be an ISO 8601 timestamp"),
        (lambda p: p.update(attendance_pct=-1), "attendance_pct: must be between 0 and 100 (got -1)"),
        (lambda p: p.update(score="86"), "score: must be a number"),
        (lambda p: p.update(score=True), "score: must be a number"),
        (lambda p: p.update(assessments_passed="yes"), "assessments_passed: must be true or false"),
        (lambda p: p.update(participant="P-1001"), "participant: must be an object"),
        (lambda p: p["course"].update(completion_date="01/12/2026"),
         "course.completion_date: must be an ISO date (YYYY-MM-DD)"),
    ],
)
def test_single_field_errors(validator: RequestValidator, mutate, expected: str) -> None:
    payload = copy.deepcopy(load("valid.json"))
    mutate(payload)
    assert validator.validate(payload).errors == [expected]


@pytest.mark.parametrize("payload", [None, [], "text", 42])
def test_non_object_payload_rejected_without_crash(validator: RequestValidator, payload) -> None:
    assert validator.validate(payload).errors == ["payload: must be a JSON object"]
