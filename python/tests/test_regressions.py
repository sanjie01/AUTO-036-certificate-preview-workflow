"""Regression tests for bugs found by exploratory (manual) testing.

Each test reproduces one bug. It failed before the fix and passes after it,
so the bug cannot come back unnoticed.

    B1  Corrupt data/state.json crashed with a traceback
    B2  Bad RETRY_MAX_ATTEMPTS / RETRY_BASE_DELAY crashed with a traceback
    B3  Bad MOCK_REGISTRY_FAIL_TIMES crashed with a traceback
    B4  A JSON file starting with a UTF-8 BOM was rejected as invalid
    B5  Webhook HTTP errors (404/405/413) returned HTML, and 413 was not logged
"""
from __future__ import annotations

from pathlib import Path

import pytest

from helpers import EVENTS, WEBHOOK_URL, Env
from mocks.registry import MockParticipantRegistry
from workflow import approve, run, server
from workflow.config import ConfigError, Settings
from workflow.models import Status


def corrupt_state_file(env: Env) -> Path:
    """Write a broken state.json, as if someone edited it by hand and made a typo."""
    path = env.settings.paths.state_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")
    return path


# ---- B1: corrupt state file -------------------------------------------------


def test_b1_corrupt_state_file_fails_safely(env: Env) -> None:
    path = corrupt_state_file(env)

    result = env.run("valid.json")

    assert result.status is Status.FAILED
    assert "state.json" in result.details[0]
    assert path.read_text(encoding="utf-8") == "{broken"  # never reset: duplicate protection kept
    assert env.files(env.settings.paths.dead_letter) == ["evt-001.json"]  # event not lost
    assert env.files(env.settings.paths.previews) == []
    assert env.log_has("evt-001", "DEDUPE", "FAILED")


def test_b1_corrupt_state_file_via_webhook_returns_503_json(env: Env) -> None:
    corrupt_state_file(env)
    client = server.create_app(env.pipeline).test_client()
    response = client.post(WEBHOOK_URL, data=(EVENTS / "valid.json").read_bytes(),
                           content_type="application/json")
    assert response.status_code == 503
    assert response.get_json()["status"] == "FAILED"


def test_b1_approval_cli_reports_corrupt_state_without_traceback(
    env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    corrupt_state_file(env)
    monkeypatch.setattr(approve.ApprovalService, "from_settings",
                        classmethod(lambda cls, *args, **kwargs: env.approval))

    assert approve.main(["--list"]) == 1
    assert approve.main(["evt-001", "--approve", "--reviewer", "Tester"]) == 1
    err = capsys.readouterr().err
    assert "state.json" in err and "Traceback" not in err


# ---- B2: bad retry settings -------------------------------------------------


@pytest.mark.parametrize(
    "name, value",
    [("RETRY_MAX_ATTEMPTS", "0"), ("RETRY_MAX_ATTEMPTS", "abc"), ("RETRY_MAX_ATTEMPTS", "2.5"),
     ("RETRY_BASE_DELAY", "-1"), ("RETRY_BASE_DELAY", "fast"), ("RETRY_BASE_DELAY", "nan")],
)
def test_b2_bad_retry_setting_raises_clear_config_error(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=name):
        Settings()


@pytest.mark.parametrize("cli", ["run", "approve"])
def test_b2_cli_prints_config_error_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cli: str
) -> None:
    monkeypatch.setenv("RETRY_MAX_ATTEMPTS", "abc")
    if cli == "run":
        code = run.main([str(EVENTS / "valid.json")])
    else:
        code = approve.main(["--list"])
    assert code == 2
    err = capsys.readouterr().err
    assert "RETRY_MAX_ATTEMPTS" in err and "Traceback" not in err


# ---- B3: bad simulated-failure setting --------------------------------------


@pytest.mark.parametrize("value", ["abc", "-1", "1.5"])
def test_b3_bad_registry_fail_times_raises_clear_config_error(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("MOCK_REGISTRY_FAIL_TIMES", value)
    with pytest.raises(ConfigError, match="MOCK_REGISTRY_FAIL_TIMES"):
        MockParticipantRegistry()


def test_b3_run_cli_prints_config_error_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_REGISTRY_FAIL_TIMES", "abc")
    assert run.main([str(EVENTS / "valid.json")]) == 2
    err = capsys.readouterr().err
    assert "MOCK_REGISTRY_FAIL_TIMES" in err and "Traceback" not in err


# ---- B4: UTF-8 byte order mark ----------------------------------------------


def test_b4_event_text_with_bom_is_accepted(env: Env) -> None:
    raw = "﻿" + (EVENTS / "valid.json").read_text(encoding="utf-8")
    assert env.pipeline.process_json(raw, source="test").status is Status.PENDING_APPROVAL


def test_b4_webhook_body_with_bom_is_accepted(env: Env) -> None:
    client = server.create_app(env.pipeline).test_client()
    body = b"\xef\xbb\xbf" + (EVENTS / "valid.json").read_bytes()
    response = client.post(WEBHOOK_URL, data=body, content_type="application/json")
    assert response.status_code == 202


# ---- B5: webhook HTTP errors ------------------------------------------------


def test_b5_oversized_body_returns_json_413_and_is_logged(env: Env) -> None:
    client = server.create_app(env.pipeline).test_client()
    response = client.post(WEBHOOK_URL, data='{"pad": "' + "a" * 70_000 + '"}',
                           content_type="application/json")
    assert response.status_code == 413
    assert response.is_json
    assert response.get_json()["http_status"] == 413
    assert env.log_has(None, "TRIGGER", "REJECTED")


@pytest.mark.parametrize("method, path, code", [("GET", WEBHOOK_URL, 405), ("POST", "/webhook/nope", 404)])
def test_b5_http_errors_return_json_and_are_logged(env: Env, method: str, path: str, code: int) -> None:
    client = server.create_app(env.pipeline).test_client()
    response = client.open(path, method=method)
    assert response.status_code == code
    assert response.is_json
    assert env.log_has(None, "TRIGGER", "REJECTED")
