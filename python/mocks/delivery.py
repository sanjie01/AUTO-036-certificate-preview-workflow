"""Mock delivery connector: stands in for email / LMS publishing.

"Sending" means writing two files to the outbox folder: the certificate HTML
and a JSON message describing what a real email would contain. This module
imports nothing that can open a network connection.
"""
from __future__ import annotations

import json
from pathlib import Path

from workflow.infra.clock import utc_now_iso


class MockDeliveryConnector:
    """Writes the approved certificate to output/outbox/. Call only after approval."""

    def __init__(self, outbox_dir: Path) -> None:
        self._outbox = outbox_dir

    def deliver(self, *, event_id: str, certificate_id: str, recipient_email: str, html: str) -> Path:
        """Write <event_id>.html and <event_id>.json; return the JSON message path."""
        self._outbox.mkdir(parents=True, exist_ok=True)
        html_path = self._outbox / f"{event_id}.html"
        message_path = self._outbox / f"{event_id}.json"
        html_path.write_text(html, encoding="utf-8")
        message = {
            "transport": "mock-outbox (no network)",
            "to": recipient_email,
            "subject": f"Your certificate {certificate_id}",
            "event_id": event_id,
            "certificate_id": certificate_id,
            "attachment": html_path.name,
            "delivered_at": utc_now_iso(),
        }
        message_path.write_text(json.dumps(message, indent=2), encoding="utf-8")
        return message_path
