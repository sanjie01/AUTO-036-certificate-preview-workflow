"""Eligibility decision: is this validated request allowed a certificate?

The checker is pure: it receives the request and the registry record (fetched
by the pipeline, with retries) and returns a decision. It never does I/O.
"""
from __future__ import annotations

from workflow.config import EligibilityRules
from workflow.models import CertificateRequest, EligibilityResult, RegistryRecord


class EligibilityChecker:
    """Applies the configured EligibilityRules and explains every failure."""

    def __init__(self, rules: EligibilityRules | None = None) -> None:
        """Use the default rules from config.py unless others are given."""
        self._rules = rules or EligibilityRules()

    def check(
        self, request: CertificateRequest, registry_record: RegistryRecord | None
    ) -> EligibilityResult:
        """Return ELIGIBLE, or NOT_ELIGIBLE with the list of reasons.

        `registry_record` is None when the participant is not in the registry.
        """
        rules = self._rules
        reasons: list[str] = []

        if request.score < rules.min_score:
            reasons.append(f"score {request.score:g} is below minimum {rules.min_score:g}")
        if request.attendance_pct < rules.min_attendance_pct:
            reasons.append(
                f"attendance {request.attendance_pct:g}% is below minimum "
                f"{rules.min_attendance_pct:g}%"
            )
        if rules.require_assessments_passed and not request.assessments_passed:
            reasons.append("assessments not passed")
        if rules.require_active_in_registry:
            if registry_record is None:
                reasons.append(f"participant {request.participant.id} not found in registry")
            elif not registry_record.is_active:
                reasons.append(
                    f"participant {request.participant.id} is {registry_record.status}, not active"
                )

        return EligibilityResult(eligible=not reasons, reasons=reasons)
