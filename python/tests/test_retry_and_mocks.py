"""Unit tests for RetryPolicy and the mock connectors."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mocks.delivery import MockDeliveryConnector
from mocks.errors import MockServiceError
from mocks.registry import MockParticipantRegistry
from workflow.config import RetrySettings
from workflow.infra.logger import Redactor, WorkflowLogger
from workflow.services.retry import RetryExhaustedError, RetryPolicy


@pytest.fixture
def logger(tmp_path: Path) -> WorkflowLogger:
    return WorkflowLogger(tmp_path / "workflow.log", Redactor(), echo=False)


def make_policy(logger: WorkflowLogger, sleeps: list[float], attempts: int = 3) -> RetryPolicy:
    return RetryPolicy(RetrySettings(max_attempts=attempts, base_delay_seconds=0.5), logger,
                       retry_on=(MockServiceError,), sleep=sleeps.append)


def log_entries(logger: WorkflowLogger) -> list[dict]:
    return [json.loads(line) for line in logger.log_file.read_text(encoding="utf-8").splitlines()]


def test_recovers_after_transient_failures(logger: WorkflowLogger) -> None:
    registry = MockParticipantRegistry(fail_times=2)
    sleeps: list[float] = []
    record = make_policy(logger, sleeps).call(lambda: registry.lookup("P-1001"),
                                              event_id="evt-1", step="ENRICH")
    assert record.is_active
    assert registry.calls == 3
    assert sleeps == [0.5, 1.0]  # exponential backoff
    assert [e["status"] for e in log_entries(logger)] == ["ATTEMPT_FAILED", "ATTEMPT_FAILED", "ATTEMPT_OK"]


def test_gives_up_after_max_attempts(logger: WorkflowLogger) -> None:
    registry = MockParticipantRegistry(fail_times=10)
    with pytest.raises(RetryExhaustedError) as info:
        make_policy(logger, []).call(lambda: registry.lookup("P-1001"), event_id="evt-1", step="ENRICH")
    assert info.value.attempts == 3
    assert registry.calls == 3  # bounded: never a 4th call
    assert [e["attempt"] for e in log_entries(logger)] == [1, 2, 3]


def test_non_transient_errors_are_not_retried(logger: WorkflowLogger) -> None:
    calls = []

    def broken() -> None:
        calls.append(1)
        raise ValueError("bad data")

    with pytest.raises(ValueError):
        make_policy(logger, []).call(broken, event_id="evt-1", step="ENRICH")
    assert len(calls) == 1


def test_registry_unknown_and_inactive_participants() -> None:
    registry = MockParticipantRegistry(fail_times=0)
    assert registry.lookup("P-9999") is None
    assert not registry.lookup("P-1005").is_active


def test_delivery_writes_only_to_outbox(tmp_path: Path) -> None:
    outbox = tmp_path / "outbox"
    message_path = MockDeliveryConnector(outbox).deliver(
        event_id="evt-1", certificate_id="CERT-1", recipient_email="a@example.com", html="<p>hi</p>")
    assert sorted(p.name for p in outbox.iterdir()) == ["evt-1.html", "evt-1.json"]
    assert json.loads(message_path.read_text())["transport"] == "mock-outbox (no network)"
