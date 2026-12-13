"""Unit tests for the logger (redaction) and the state store (idempotency)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from workflow.infra.logger import MASK, Redactor, WorkflowLogger
from workflow.infra.state import StateStore
from workflow.models import Status

# ---- redaction --------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("sent to ana.reyes@example.com", "sent to a***@example.com"),
        ("api_key=abc123xyz", f"api_key={MASK}"),
        ('{"MOCK_API_KEY": "abc123xyz"}', f'{{"MOCK_API_KEY": "{MASK}"}}'),
        ("Authorization: Bearer eyJhbGciOi.payload.sig", f"Authorization: Bearer {MASK}"),
        ("key sk-live-1234567890abcdef leaked", f"key {MASK} leaked"),
        ("score 86 is fine", "score 86 is fine"),
    ],
)
def test_redactor_patterns(text: str, expected: str) -> None:
    assert Redactor().redact(text) == expected


def test_redactor_masks_known_secret_values() -> None:
    redactor = Redactor(secret_values=["s3cr3t-value"])
    assert redactor.redact("value was s3cr3t-value") == f"value was {MASK}"


def test_log_file_never_contains_raw_email_or_secret(tmp_path: Path) -> None:
    logger = WorkflowLogger(tmp_path / "workflow.log", Redactor(["s3cr3t-value"]), echo=False)
    logger.log("evt-1", "TEST", "OK", "mail ana.reyes@example.com with token=s3cr3t-value", attempt=1)
    raw = (tmp_path / "workflow.log").read_text(encoding="utf-8")
    entry = json.loads(raw)
    assert "ana.reyes@example.com" not in raw and "s3cr3t-value" not in raw
    assert set(entry) == {"timestamp", "event_id", "step", "status", "message", "attempt"}
    assert entry["attempt"] == 1


# ---- state store ------------------------------------------------------------


def test_claim_is_idempotent(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")
    first, _ = store.claim("evt-1")
    second, existing = store.claim("evt-1")
    assert first is True
    assert second is False
    assert existing["status"] == Status.RECEIVED.value


def test_failed_event_can_be_claimed_again(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")
    store.claim("evt-1")
    store.update("evt-1", Status.FAILED, error="registry down")
    claimed, record = store.claim("evt-1")
    assert claimed is True
    assert [h["status"] for h in record["history"]] == ["RECEIVED", "FAILED", "RECEIVED"]


def test_update_persists_to_disk(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.claim("evt-1")
    store.update("evt-1", Status.PENDING_APPROVAL, certificate_id="CERT-ABC")
    reloaded = StateStore(path).get("evt-1")
    assert reloaded["status"] == "PENDING_APPROVAL"
    assert reloaded["certificate_id"] == "CERT-ABC"


def test_update_unknown_event_raises(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        StateStore(tmp_path / "state.json").update("nope", Status.SENT)
