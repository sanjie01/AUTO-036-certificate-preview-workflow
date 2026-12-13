"""Orchestrator: runs one event through every step and records each outcome.

TRIGGER -> VALIDATE -> DEDUPE -> ENRICH (retries) -> ELIGIBILITY
        -> TRANSFORM (preview) -> PENDING_APPROVAL

The pipeline never sends anything. Delivery happens only in approval.py,
after a human approves.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mocks.errors import MockServiceError
from mocks.registry import MockParticipantRegistry
from workflow.config import PREVIEW_WATERMARK, Settings
from workflow.infra.clock import utc_now_iso
from workflow.infra.logger import WorkflowLogger
from workflow.infra.state import StateStore, StateStoreError
from workflow.models import CertificateRequest, Status, WorkflowResult
from workflow.services.eligibility import EligibilityChecker
from workflow.services.retry import RetryExhaustedError, RetryPolicy
from workflow.services.schema import RequestValidator
from workflow.services.template_engine import CertificateRenderer


class CertificatePipeline:
    """Processes certificate-request events up to PENDING_APPROVAL."""

    def __init__(
        self,
        *,
        settings: Settings,
        validator: RequestValidator,
        checker: EligibilityChecker,
        registry: MockParticipantRegistry,
        renderer: CertificateRenderer,
        state: StateStore,
        logger: WorkflowLogger,
        retry: RetryPolicy,
    ) -> None:
        self._settings = settings
        self._validator = validator
        self._checker = checker
        self._registry = registry
        self._renderer = renderer
        self._state = state
        self._logger = logger
        self._retry = retry

    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        registry: MockParticipantRegistry | None = None,
        logger: WorkflowLogger | None = None,
    ) -> CertificatePipeline:
        """Wire up the default components. Tests can swap the registry or logger."""
        settings = settings or Settings()
        logger = logger or WorkflowLogger(settings.paths.log_file)
        return cls(
            settings=settings,
            validator=RequestValidator(),
            checker=EligibilityChecker(settings.eligibility),
            registry=registry or MockParticipantRegistry(),
            renderer=CertificateRenderer(settings.paths.template_file),
            state=StateStore(settings.paths.state_file),
            logger=logger,
            retry=RetryPolicy(settings.retry, logger, retry_on=(MockServiceError,)),
        )

    @property
    def logger(self) -> WorkflowLogger:
        """The workflow logger (the webhook uses it to log HTTP-level rejections)."""
        return self._logger

    # ---- entry points ------------------------------------------------------

    def process_json(self, raw: str, source: str) -> WorkflowResult:
        """Decode raw JSON text, then process it. Bad JSON is rejected, not raised.

        A leading UTF-8 byte order mark (added by some Windows tools) is removed first.
        """
        raw = raw.removeprefix("﻿")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._logger.log(None, "TRIGGER", "RECEIVED", f"event received via {source}")
            error = f"payload: not valid JSON ({exc.msg} at line {exc.lineno})"
            self._logger.log(None, "VALIDATE", Status.INVALID, error)
            return WorkflowResult(None, Status.INVALID, "event rejected: invalid JSON", details=[error])
        return self.process(payload, source)

    def process(self, payload: Any, source: str = "manual") -> WorkflowResult:
        """Run one decoded event through the pipeline and return the outcome."""
        event_id = self._peek_event_id(payload)
        self._logger.log(event_id, "TRIGGER", "RECEIVED", f"event received via {source}")

        validation = self._validator.validate(payload)
        if not validation.is_valid:
            message = f"{len(validation.errors)} error(s): " + "; ".join(validation.errors)
            self._logger.log(event_id, "VALIDATE", Status.INVALID, message)
            return WorkflowResult(event_id, Status.INVALID, "event rejected: validation failed",
                                  details=validation.errors)
        request = validation.request
        assert request is not None
        self._logger.log(request.event_id, "VALIDATE", "VALID", "all fields passed validation")

        try:
            claimed, record = self._state.claim(request.event_id)
        except StateStoreError as exc:
            return self._fail(request, payload, "DEDUPE", str(exc))
        if not claimed:
            self._logger.log(request.event_id, "DEDUPE", "DUPLICATE_IGNORED",
                             f"event_id already seen; current status {record['status']}; not reprocessed")
            return self._result_from_record(record, "duplicate event ignored")
        self._logger.log(request.event_id, "DEDUPE", "NEW", "first time this event_id is processed")

        try:
            return self._process_new(request, payload)
        except Exception as exc:  # an unexpected bug must not crash the trigger
            return self._fail(request, payload, "PIPELINE", f"unexpected error: {type(exc).__name__}: {exc}")

    # ---- steps -------------------------------------------------------------

    def _process_new(self, request: CertificateRequest, payload: Any) -> WorkflowResult:
        """ENRICH -> ELIGIBILITY -> TRANSFORM -> PENDING_APPROVAL for a new event."""
        eid = request.event_id
        try:
            registry_record = self._retry.call(lambda: self._registry.lookup(request.participant.id),
                                               event_id=eid, step="ENRICH")
        except RetryExhaustedError as exc:
            return self._fail(request, payload, "ENRICH", str(exc))

        decision = self._checker.check(request, registry_record)
        if not decision.eligible:
            self._state.update(eid, Status.NOT_ELIGIBLE, reasons=decision.reasons)
            self._logger.log(eid, "ELIGIBILITY", Status.NOT_ELIGIBLE, "; ".join(decision.reasons))
            return WorkflowResult(eid, Status.NOT_ELIGIBLE, "participant is not eligible",
                                  details=decision.reasons)
        self._logger.log(eid, "ELIGIBILITY", "ELIGIBLE", "all eligibility rules passed")

        certificate_id = self._renderer.certificate_id(eid)
        fields = self._renderer.build_fields(request, certificate_id)
        preview_path = self._write(self._settings.paths.previews / f"{eid}.html",
                                   self._renderer.render(fields, PREVIEW_WATERMARK))
        self._logger.log(eid, "TRANSFORM", "PREVIEW_CREATED",
                         f"certificate {certificate_id} preview saved to {preview_path}")

        self._state.update(eid, Status.PENDING_APPROVAL, certificate_id=certificate_id,
                           preview_path=preview_path, certificate_fields=fields,
                           recipient_email=request.participant.email)
        self._logger.log(eid, "APPROVAL", Status.PENDING_APPROVAL, "waiting for human review")
        return WorkflowResult(eid, Status.PENDING_APPROVAL, "preview created; waiting for approval",
                              certificate_id=certificate_id, preview_path=preview_path)

    def _fail(self, request: CertificateRequest, payload: Any, step: str, error: str) -> WorkflowResult:
        """Mark the event FAILED and save it to the dead-letter folder."""
        eid = request.event_id
        dead_letter = self._write(
            self._settings.paths.dead_letter / f"{eid}.json",
            json.dumps({"event_id": eid, "failed_at": utc_now_iso(), "step": step,
                        "error": error, "payload": payload}, indent=2, default=str),
        )
        try:
            self._state.update(eid, Status.FAILED, error=error, dead_letter_path=dead_letter)
        except (StateStoreError, KeyError):
            pass  # state unreadable or event never claimed: the dead-letter file still keeps it
        self._logger.log(eid, step, Status.FAILED, f"{error}; saved to {dead_letter}")
        return WorkflowResult(eid, Status.FAILED, "processing failed; event saved to dead-letter",
                              details=[error])

    # ---- helpers -----------------------------------------------------------

    def _write(self, path: Path, text: str) -> str:
        """Write a text file and return its path relative to the base folder (for logs/state)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path.relative_to(self._settings.paths.base).as_posix()

    @staticmethod
    def _peek_event_id(payload: Any) -> str | None:
        """Best-effort event_id for log lines before validation has run."""
        if isinstance(payload, dict) and isinstance(payload.get("event_id"), str):
            return payload["event_id"][:64] or None
        return None

    @staticmethod
    def _result_from_record(record: dict, message: str) -> WorkflowResult:
        """Build a duplicate result from the stored record."""
        return WorkflowResult(
            record["event_id"], Status(record["status"]), message,
            certificate_id=record.get("certificate_id"), preview_path=record.get("preview_path"),
            details=record.get("reasons", []), duplicate=True,
        )
