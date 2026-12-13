"""Transformation: fill the HTML certificate template.

Values are HTML-escaped before they go into the template, so input like
"<script>" is shown as text and never runs in a browser.
"""
from __future__ import annotations

import hashlib
import html
from pathlib import Path
from string import Template
from typing import Mapping

from workflow.models import CertificateRequest


class CertificateRenderer:
    """Builds certificate IDs and renders the template with string.Template."""

    def __init__(self, template_path: Path) -> None:
        self._template = Template(template_path.read_text(encoding="utf-8"))

    @staticmethod
    def certificate_id(event_id: str) -> str:
        """Deterministic ID: same event_id always gives the same certificate_id."""
        digest = hashlib.sha256(event_id.encode("utf-8")).hexdigest()
        return f"CERT-{digest[:10].upper()}"

    @staticmethod
    def build_fields(request: CertificateRequest, certificate_id: str) -> dict[str, str]:
        """The values shown on the certificate (plain strings, saved in the state store)."""
        completed = request.course.completion_date
        return {
            "certificate_id": certificate_id,
            "participant_name": request.participant.full_name,
            "course_title": request.course.title,
            "course_id": request.course.id,
            "completion_date": f"{completed.day} {completed:%B %Y}",
            "score": f"{request.score:g}",
        }

    def render(self, fields: Mapping[str, str], watermark: str) -> str:
        """Return the filled HTML. An empty watermark hides the watermark band."""
        safe = {key: html.escape(str(value)) for key, value in fields.items()}
        safe["watermark"] = html.escape(watermark)
        return self._template.substitute(safe)
