"""Acceptance tests: one test (or group) per acceptance check in the brief.

Every check asserts both the outcome AND the log entry that proves it.
Each test runs in its own temp folder with zero retry delay.

    AC1  Normal event      -> populated certificate preview
    AC2  Invalid event     -> rejected safely (no crash, no certificate)
    AC3  Simulated failure -> logged and retried a bounded number of times
    AC4  No real external action occurs
    AC5  Duplicate events  -> handled as documented (idempotent)
"""
from __future__ import annotations

import hashlib
import json
import re
import socket
from pathlib import Path

import pytest

from mocks.registry import MockParticipantRegistry
from workflow import server
from workflow.approval import ApprovalError, ApprovalService
from workflow.config import BASE_DIR, PREVIEW_WATERMARK, Paths, RetrySettings, Settings
from workflow.infra.logger import Redactor, WorkflowLogger
from workflow.models import Status
from workflow.pipeline import CertificatePipeline

EVENTS = BASE_DIR / "test_events"


# ---- helpers ----------------------------------------------------------------


class Env:
    """One isolated workflow environment (temp folders, quiet logger)."""

    def __init__(self, tmp_path: Path, fail_times: int = 0) -> None:
        self.settings = Settings(retry=RetrySettings(max_attempts=3, base_delay_seconds=0),
                                 paths=Paths(base=tmp_path))
        self.logger = WorkflowLogger(self.settings.paths.log_file, Redactor.from_env(), echo=False)
        self.registry = MockParticipantRegistry(fail_times=fail_times)
        self.pipeline = CertificatePipeline.from_settings(self.settings, registry=self.registry,
                                                          logger=self.logger)
        self.approval = ApprovalService.from_settings(self.settings, logger=self.logger)

    def run(self, event_file: str):
        """Trigger the pipeline with a test event file (the file/manual trigger path)."""
        raw = (EVENTS / event_file).read_text(encoding="utf-8")
        return self.pipeline.process_json(raw, source=f"file {event_file}")

    def log(self) -> list[dict]:
        """All log entries written so far."""
        path = self.settings.paths.log_file
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def log_has(self, event_id: str | None, step: str, status: str) -> list[dict]:
        """Log entries matching event, step and status."""
        eid = event_id or "unknown"
        return [e for e in self.log() if (e["event_id"], e["step"], e["status"]) == (eid, step, status)]

    def files(self, folder: Path) -> list[str]:
        """Names of the files in a runtime folder (empty if it does not exist)."""
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


# ---- AC1: normal event -> populated certificate preview ---------------------


def test_ac1_normal_event_produces_populated_preview(env: Env) -> None:
    result = env.run("valid.json")

    expected_id = "CERT-" + hashlib.sha256(b"evt-001").hexdigest()[:10].upper()
    assert result.status is Status.PENDING_APPROVAL
    assert result.certificate_id == expected_id

    preview = (env.settings.paths.base / result.preview_path).read_text(encoding="utf-8")
    for text in ("Ana Reyes", "Intro to AI Automation", "C-AI-101", "1 December 2026", "86",
                 expected_id, PREVIEW_WATERMARK):
        assert text in preview
    assert "$" not in preview  # every placeholder was filled

    assert env.log_has("evt-001", "ELIGIBILITY", "ELIGIBLE")
    assert env.log_has("evt-001", "TRANSFORM", "PREVIEW_CREATED")
    assert env.log_has("evt-001", "APPROVAL", "PENDING_APPROVAL")


def test_ac1_not_eligible_event_gets_no_preview(env: Env) -> None:
    result = env.run("not_eligible.json")
    assert result.status is Status.NOT_ELIGIBLE
    assert result.details == ["score 55 is below minimum 70"]
    assert env.files(env.settings.paths.previews) == []
    assert env.log_has("evt-003", "ELIGIBILITY", "NOT_ELIGIBLE")


def test_ac1_delivery_happens_only_after_human_approval(env: Env) -> None:
    env.run("valid.json")
    assert env.files(env.settings.paths.outbox) == []  # nothing sent before approval

    result = env.approval.approve("evt-001", reviewer="Intern")

    assert result.status is Status.SENT
    assert env.files(env.settings.paths.outbox) == ["evt-001.html", "evt-001.json"]
    final_html = (env.settings.paths.outbox / "evt-001.html").read_text(encoding="utf-8")
    assert PREVIEW_WATERMARK not in final_html
    assert env.log_has("evt-001", "APPROVAL", "APPROVED")
    assert env.log_has("evt-001", "DELIVER", "SENT")


def test_ac1_rejected_preview_is_never_delivered(env: Env) -> None:
    env.run("valid.json")
    result = env.approval.reject("evt-001", reviewer="Intern", reason="name misspelled")
    assert result.status is Status.REJECTED
    with pytest.raises(ApprovalError):
        env.approval.approve("evt-001", reviewer="Intern")
    assert env.files(env.settings.paths.outbox) == []
    assert env.log_has("evt-001", "APPROVAL", "REJECTED")


# ---- AC2: invalid event -> rejected safely ----------------------------------


def test_ac2_invalid_event_is_rejected_with_all_errors(env: Env) -> None:
    result = env.run("invalid.json")

    assert result.status is Status.INVALID
    assert result.details == [
        "participant.email: invalid email format",
        "course.title: is required",
        "score: must be between 0 and 100 (got 150)",
    ]
    assert result.certificate_id is None
    assert env.files(env.settings.paths.previews) == []
    assert env.files(env.settings.paths.outbox) == []
    assert env.registry.calls == 0  # rejected before any connector is used
    [entry] = env.log_has("evt-002", "VALIDATE", "INVALID")
    assert "3 error(s)" in entry["message"]


@pytest.mark.parametrize("raw", ["{not json", "", "[]", "null", '"text"'])
def test_ac2_malformed_payloads_do_not_crash(env: Env, raw: str) -> None:
    result = env.pipeline.process_json(raw, source="test")
    assert result.status is Status.INVALID
    assert env.log_has(None, "VALIDATE", "INVALID")


def test_ac2_invalid_event_via_webhook_returns_400(env: Env) -> None:
    client = server.create_app(env.pipeline).test_client()
    response = client.post("/webhook/certificate-request",
                           data=(EVENTS / "invalid.json").read_bytes(),
                           content_type="application/json")
    assert response.status_code == 400
    assert response.get_json()["status"] == "INVALID"
    assert env.log_has("evt-002", "VALIDATE", "INVALID")


# ---- AC3: simulated failure -> logged and retried (bounded) -----------------


def test_ac3_failure_is_retried_then_dead_lettered(tmp_path: Path) -> None:
    env = Env(tmp_path, fail_times=3)  # registry fails every allowed attempt

    result = env.run("failure.json")

    assert result.status is Status.FAILED
    assert env.registry.calls == 3  # bounded: exactly max_attempts, never more
    attempts = env.log_has("evt-004", "ENRICH", "ATTEMPT_FAILED")
    assert [e["attempt"] for e in attempts] == [1, 2, 3]
    assert env.log_has("evt-004", "ENRICH", "FAILED")
    assert env.files(env.settings.paths.dead_letter) == ["evt-004.json"]
    dead = json.loads((env.settings.paths.dead_letter / "evt-004.json").read_text(encoding="utf-8"))
    assert dead["payload"]["event_id"] == "evt-004"
    assert env.files(env.settings.paths.previews) == []


def test_ac3_transient_failure_recovers_within_retry_limit(tmp_path: Path) -> None:
    env = Env(tmp_path, fail_times=2)

    result = env.run("failure.json")

    assert result.status is Status.PENDING_APPROVAL
    assert [e["attempt"] for e in env.log_has("evt-004", "ENRICH", "ATTEMPT_FAILED")] == [1, 2]
    [ok] = env.log_has("evt-004", "ENRICH", "ATTEMPT_OK")
    assert ok["attempt"] == 3


def test_ac3_failed_event_can_be_resent_after_outage(tmp_path: Path) -> None:
    Env(tmp_path, fail_times=3).run("failure.json")  # outage: FAILED

    result = Env(tmp_path, fail_times=0).run("failure.json")  # service is back

    assert result.status is Status.PENDING_APPROVAL
    assert result.duplicate is False


# ---- AC4: no real external action -------------------------------------------


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make every outgoing network call fail the test, and record any attempt."""
    attempts: list[str] = []

    def blocked(name: str):
        def _blocked(*args, **kwargs):
            attempts.append(name)
            raise AssertionError(f"network access attempted via {name}")
        return _blocked

    monkeypatch.setattr(socket.socket, "connect", blocked("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", blocked("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", blocked("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", blocked("socket.getaddrinfo"))
    return attempts


def test_ac4_full_flow_makes_no_network_calls(env: Env, no_network: list[str]) -> None:
    env.run("valid.json")
    result = env.approval.approve("evt-001", reviewer="Intern")

    assert result.status is Status.SENT
    assert no_network == []
    message = json.loads((env.settings.paths.outbox / "evt-001.json").read_text(encoding="utf-8"))
    assert message["transport"] == "mock-outbox (no network)"
    [sent] = env.log_has("evt-001", "DELIVER", "SENT")
    assert "no network" in sent["message"]


def test_ac4_webhook_flow_makes_no_network_calls(env: Env, no_network: list[str]) -> None:
    client = server.create_app(env.pipeline).test_client()
    response = client.post("/webhook/certificate-request",
                           data=(EVENTS / "valid.json").read_bytes(),
                           content_type="application/json")
    assert response.status_code == 202
    assert no_network == []
    assert env.log_has("evt-001", "TRIGGER", "RECEIVED")


def test_ac4_source_has_no_network_or_email_clients() -> None:
    forbidden = re.compile(
        r"^\s*(?:import|from)\s+(smtplib|requests|httpx|aiohttp|urllib\.request|http\.client|"
        r"ftplib|socket|boto3|openai|anthropic)\b",
        re.MULTILINE,
    )
    offenders = [
        f"{path.relative_to(BASE_DIR)}: {match.group(1)}"
        for folder in ("workflow", "mocks")
        for path in (BASE_DIR / folder).rglob("*.py")
        for match in forbidden.finditer(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_ac4_webhook_binds_to_localhost_only() -> None:
    assert server.HOST == "127.0.0.1"


# ---- AC5: duplicate events -> idempotent ------------------------------------


def test_ac5_duplicate_event_is_not_reprocessed(env: Env) -> None:
    first = env.run("valid.json")
    second = env.run("valid.json")

    assert second.duplicate is True
    assert second.status is first.status is Status.PENDING_APPROVAL
    assert second.certificate_id == first.certificate_id
    assert len(env.log_has("evt-001", "TRANSFORM", "PREVIEW_CREATED")) == 1  # processed once
    assert env.registry.calls == 1
    [dup] = env.log_has("evt-001", "DEDUPE", "DUPLICATE_IGNORED")
    assert "PENDING_APPROVAL" in dup["message"]


def test_ac5_duplicate_after_delivery_does_not_send_again(env: Env) -> None:
    env.run("valid.json")
    env.approval.approve("evt-001", reviewer="Intern")
    first_message = (env.settings.paths.outbox / "evt-001.json").read_text(encoding="utf-8")

    again = env.approval.approve("evt-001", reviewer="Intern")
    resent = env.run("valid.json")

    assert again.status is Status.SENT and again.duplicate is True
    assert resent.status is Status.SENT and resent.duplicate is True
    assert (env.settings.paths.outbox / "evt-001.json").read_text(encoding="utf-8") == first_message
    assert len(env.log_has("evt-001", "DELIVER", "SENT")) == 1
    assert env.log_has("evt-001", "APPROVAL", "DUPLICATE_IGNORED")


def test_ac5_duplicate_via_webhook(env: Env) -> None:
    client = server.create_app(env.pipeline).test_client()
    body = (EVENTS / "valid.json").read_bytes()
    first = client.post("/webhook/certificate-request", data=body, content_type="application/json")
    second = client.post("/webhook/certificate-request", data=body, content_type="application/json")
    assert (first.status_code, first.get_json()["duplicate"]) == (202, False)
    assert (second.status_code, second.get_json()["duplicate"]) == (200, True)
    assert env.log_has("evt-001", "DEDUPE", "DUPLICATE_IGNORED")


# ---- logging safety: no personal data or secrets in the log -----------------


def test_log_contains_no_emails_or_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOCK_API_KEY", "fake-key-1234567890")
    env = Env(tmp_path, fail_times=1)
    for name in ("valid.json", "invalid.json", "not_eligible.json", "failure.json", "valid.json"):
        env.run(name)
    env.approval.approve("evt-001", reviewer="Intern")
    env.logger.log("evt-001", "TEST", "INFO", "debug dump api_key=fake-key-1234567890")

    raw = env.settings.paths.log_file.read_text(encoding="utf-8")
    assert "fake-key-1234567890" not in raw
    assert not re.search(r"[A-Za-z0-9._%+-]{2,}@example\.com", raw)  # only a***@ forms allowed
    for entry in env.log():
        assert set(entry) == {"timestamp", "event_id", "step", "status", "message", "attempt"}
