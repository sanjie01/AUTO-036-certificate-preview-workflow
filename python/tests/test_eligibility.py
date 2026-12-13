"""Unit tests for EligibilityChecker."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from workflow.config import EligibilityRules
from workflow.models import CertificateRequest, RegistryRecord, Status
from workflow.services.eligibility import EligibilityChecker
from workflow.services.schema import RequestValidator

EVENTS = Path(__file__).resolve().parent.parent / "test_events"
ACTIVE = RegistryRecord(participant_id="P-1001", status="active")


def request_from(name: str) -> CertificateRequest:
    """Validate a test event file and return its CertificateRequest."""
    payload = json.loads((EVENTS / name).read_text(encoding="utf-8"))
    result = RequestValidator(today=lambda: date(2026, 12, 13)).validate(payload)
    assert result.is_valid, result.errors
    return result.request


@pytest.fixture
def checker() -> EligibilityChecker:
    return EligibilityChecker()


def test_valid_event_is_eligible(checker: EligibilityChecker) -> None:
    result = checker.check(request_from("valid.json"), ACTIVE)
    assert result.eligible
    assert result.reasons == []
    assert result.status is Status.PENDING_APPROVAL


def test_low_score_is_not_eligible(checker: EligibilityChecker) -> None:
    result = checker.check(request_from("not_eligible.json"), ACTIVE)
    assert not result.eligible
    assert result.reasons == ["score 55 is below minimum 70"]
    assert result.status is Status.NOT_ELIGIBLE


def test_every_failed_rule_is_listed(checker: EligibilityChecker) -> None:
    request = replace(
        request_from("valid.json"), score=40, attendance_pct=50, assessments_passed=False
    )
    inactive = RegistryRecord(participant_id="P-1001", status="suspended")
    result = checker.check(request, inactive)
    assert result.reasons == [
        "score 40 is below minimum 70",
        "attendance 50% is below minimum 80%",
        "assessments not passed",
        "participant P-1001 is suspended, not active",
    ]


def test_missing_from_registry_is_not_eligible(checker: EligibilityChecker) -> None:
    result = checker.check(request_from("valid.json"), None)
    assert result.reasons == ["participant P-1001 not found in registry"]


def test_thresholds_are_inclusive(checker: EligibilityChecker) -> None:
    request = replace(request_from("valid.json"), score=70, attendance_pct=80)
    assert checker.check(request, ACTIVE).eligible


def test_rules_come_from_config() -> None:
    strict = EligibilityChecker(EligibilityRules(min_score=90))
    result = strict.check(request_from("valid.json"), ACTIVE)
    assert result.reasons == ["score 86 is below minimum 90"]
