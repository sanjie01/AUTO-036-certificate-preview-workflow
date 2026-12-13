"""Shared test helper: one isolated workflow environment per test."""
from __future__ import annotations

import json
from pathlib import Path

from mocks.registry import MockParticipantRegistry
from workflow.approval import ApprovalService
from workflow.config import BASE_DIR, Paths, RetrySettings, Settings
from workflow.infra.logger import Redactor, WorkflowLogger
from workflow.models import WorkflowResult
from workflow.pipeline import CertificatePipeline

EVENTS = BASE_DIR / "test_events"
WEBHOOK_URL = "/webhook/certificate-request"


class Env:
    """Temp folders, zero retry delay and a quiet logger, so tests never touch real runtime files."""

    def __init__(self, tmp_path: Path, fail_times: int = 0) -> None:
        self.settings = Settings(retry=RetrySettings(max_attempts=3, base_delay_seconds=0),
                                 paths=Paths(base=tmp_path))
        self.logger = WorkflowLogger(self.settings.paths.log_file, Redactor.from_env(), echo=False)
        self.registry = MockParticipantRegistry(fail_times=fail_times)
        self.pipeline = CertificatePipeline.from_settings(self.settings, registry=self.registry,
                                                          logger=self.logger)
        self.approval = ApprovalService.from_settings(self.settings, logger=self.logger)

    def run(self, event_file: str) -> WorkflowResult:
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
