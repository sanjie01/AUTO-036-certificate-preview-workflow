"""Human approval: the only path to the (mock) external delivery.

PENDING_APPROVAL --approve--> APPROVED --deliver--> SENT
PENDING_APPROVAL --reject---> REJECTED

Approving an event that is already SENT is logged and ignored, so a
certificate is never delivered twice.
"""
from __future__ import annotations

from typing import Any

from mocks.delivery import MockDeliveryConnector
from mocks.errors import MockServiceError
from workflow.config import Settings
from workflow.infra.clock import utc_now_iso
from workflow.infra.logger import WorkflowLogger
from workflow.infra.state import StateStore
from workflow.models import Status, WorkflowResult
from workflow.services.retry import RetryExhaustedError, RetryPolicy
from workflow.services.template_engine import CertificateRenderer


class ApprovalError(Exception):
    """The requested approval action is not allowed (unknown event, wrong status, ...)."""


class ApprovalService:
    """Lists, approves and rejects events waiting for human review."""

    def __init__(
        self,
        *,
        state: StateStore,
        renderer: CertificateRenderer,
        delivery: MockDeliveryConnector,
        logger: WorkflowLogger,
        retry: RetryPolicy,
    ) -> None:
        self._state = state
        self._renderer = renderer
        self._delivery = delivery
        self._logger = logger
        self._retry = retry

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, logger: WorkflowLogger | None = None
    ) -> ApprovalService:
        """Wire up the default components."""
        settings = settings or Settings()
        logger = logger or WorkflowLogger(settings.paths.log_file)
        return cls(
            state=StateStore(settings.paths.state_file),
            renderer=CertificateRenderer(settings.paths.template_file),
            delivery=MockDeliveryConnector(settings.paths.outbox),
            logger=logger,
            retry=RetryPolicy(settings.retry, logger, retry_on=(MockServiceError,)),
        )

    def list_pending(self) -> list[dict[str, Any]]:
        """Every record that is waiting for a human decision."""
        return [r for r in self._state.all().values() if r["status"] == Status.PENDING_APPROVAL.value]

    def approve(self, event_id: str, reviewer: str) -> WorkflowResult:
        """Approve a pending preview, then deliver it through the mock connector."""
        reviewer = self._require(reviewer, "reviewer")
        record = self._load(event_id, "approve")
        status = record["status"]

        if status == Status.SENT.value:
            self._logger.log(event_id, "APPROVAL", "DUPLICATE_IGNORED",
                             f"already sent; approval by {reviewer} ignored; no second delivery")
            return self._result(record, "already sent; not delivered again", duplicate=True)
        if status == Status.PENDING_APPROVAL.value:
            record = self._state.update(event_id, Status.APPROVED, reviewer=reviewer,
                                        approved_at=utc_now_iso())
            self._logger.log(event_id, "APPROVAL", Status.APPROVED, f"approved by {reviewer}")
        elif status == Status.APPROVED.value:
            self._logger.log(event_id, "APPROVAL", Status.APPROVED,
                             "already approved; retrying the earlier failed delivery")
        else:
            return self._refuse(event_id, "approve", status)
        return self._deliver(record)

    def reject(self, event_id: str, reviewer: str, reason: str) -> WorkflowResult:
        """Reject a pending preview. Nothing is delivered."""
        reviewer = self._require(reviewer, "reviewer")
        reason = self._require(reason, "reason")
        record = self._load(event_id, "reject")
        status = record["status"]

        if status == Status.REJECTED.value:
            self._logger.log(event_id, "APPROVAL", "DUPLICATE_IGNORED", "already rejected")
            return self._result(record, "already rejected", duplicate=True)
        if status != Status.PENDING_APPROVAL.value:
            return self._refuse(event_id, "reject", status)
        record = self._state.update(event_id, Status.REJECTED, reviewer=reviewer,
                                    rejection_reason=reason, rejected_at=utc_now_iso())
        self._logger.log(event_id, "APPROVAL", Status.REJECTED, f"rejected by {reviewer}: {reason}")
        return self._result(record, "rejected; nothing delivered")

    # ---- helpers -----------------------------------------------------------

    def _deliver(self, record: dict[str, Any]) -> WorkflowResult:
        """Render the final certificate (no watermark) and hand it to the mock connector."""
        event_id = record["event_id"]
        final_html = self._renderer.render(record["certificate_fields"], watermark="")
        try:
            message_path = self._retry.call(
                lambda: self._delivery.deliver(
                    event_id=event_id, certificate_id=record["certificate_id"],
                    recipient_email=record["recipient_email"], html=final_html),
                event_id=event_id, step="DELIVER")
        except RetryExhaustedError as exc:
            self._logger.log(event_id, "DELIVER", Status.FAILED,
                             f"{exc}; status stays APPROVED; approve again to retry delivery")
            return self._result(record, "approved, but delivery failed; approve again to retry")
        record = self._state.update(event_id, Status.SENT, sent_at=utc_now_iso(),
                                    outbox_message=message_path.name)
        self._logger.log(event_id, "DELIVER", Status.SENT,
                         f"certificate {record['certificate_id']} written to mock outbox (no network)")
        return self._result(record, "approved and delivered to mock outbox")

    def _load(self, event_id: str, action: str) -> dict[str, Any]:
        """Fetch a record or raise ApprovalError if the event is unknown."""
        record = self._state.get(event_id)
        if record is None:
            self._logger.log(event_id, "APPROVAL", "REFUSED", f"cannot {action}: unknown event_id")
            raise ApprovalError(f"unknown event_id: {event_id}")
        return record

    def _refuse(self, event_id: str, action: str, status: str) -> WorkflowResult:
        """Log and raise for an action that is not allowed in the current status."""
        self._logger.log(event_id, "APPROVAL", "REFUSED", f"cannot {action}: status is {status}")
        raise ApprovalError(f"cannot {action} {event_id}: status is {status}, not PENDING_APPROVAL")

    @staticmethod
    def _require(value: str | None, name: str) -> str:
        """Require a non-empty argument."""
        if not value or not value.strip():
            raise ApprovalError(f"{name} is required")
        return value.strip()

    @staticmethod
    def _result(record: dict[str, Any], message: str, duplicate: bool = False) -> WorkflowResult:
        """Build a result from a state record."""
        return WorkflowResult(record["event_id"], Status(record["status"]), message,
                              certificate_id=record.get("certificate_id"),
                              preview_path=record.get("preview_path"), duplicate=duplicate)
