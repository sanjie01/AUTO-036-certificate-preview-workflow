"""Typed data objects shared by every layer of the workflow.

Using frozen dataclasses (instead of raw dicts) means a typo in a field name
fails loudly, and no step can accidentally modify data another step relies on.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import Enum


class Status(str, Enum):
    """Every status an event can have in the state store."""

    RECEIVED = "RECEIVED"  # claimed in the state store, still being processed
    INVALID = "INVALID"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    FAILED = "FAILED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SENT = "SENT"


@dataclass(frozen=True)
class Participant:
    """The person requesting a certificate."""

    id: str
    full_name: str
    email: str


@dataclass(frozen=True)
class Course:
    """The course the certificate is for."""

    id: str
    title: str
    completion_date: date


@dataclass(frozen=True)
class CertificateRequest:
    """A validated incoming event. Only the validator creates these."""

    event_id: str
    submitted_at: datetime
    participant: Participant
    course: Course
    score: float
    attendance_pct: float
    assessments_passed: bool


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a raw payload: either a request or a list of errors."""

    request: CertificateRequest | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """True when there are no errors and a request was built."""
        return not self.errors and self.request is not None


@dataclass(frozen=True)
class RegistryRecord:
    """What the participant registry returns for one participant."""

    participant_id: str
    status: str

    @property
    def is_active(self) -> bool:
        """True when the registry marks the participant as active."""
        return self.status.lower() == "active"


@dataclass(frozen=True)
class EligibilityResult:
    """Outcome of the eligibility decision, with every failed rule listed."""

    eligible: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def status(self) -> Status:
        """Status the pipeline should move to next (NOT_ELIGIBLE or PENDING_APPROVAL)."""
        return Status.PENDING_APPROVAL if self.eligible else Status.NOT_ELIGIBLE


@dataclass(frozen=True)
class WorkflowResult:
    """What a trigger or approval action returns to its caller (CLI or webhook)."""

    event_id: str | None
    status: Status
    message: str
    certificate_id: str | None = None
    preview_path: str | None = None
    details: list[str] = field(default_factory=list)
    duplicate: bool = False

    def to_dict(self) -> dict:
        """Plain dict for printing as JSON."""
        data = asdict(self)
        data["status"] = self.status.value
        return data
