"""Webhook trigger: a local Flask server that feeds the same pipeline as run.py.

Usage (from the python/ folder):
    python -m workflow.server
    # then POST JSON to http://127.0.0.1:5000/webhook/certificate-request

The server binds to 127.0.0.1 only, so no other machine can reach it.
Approval is not exposed over HTTP; use `python -m workflow.approve`.
"""
from __future__ import annotations

from flask import Flask, jsonify, request

from workflow.config import load_env_file
from workflow.models import Status
from workflow.pipeline import CertificatePipeline

HOST = "127.0.0.1"  # localhost only: never 0.0.0.0
PORT = 5000
MAX_BODY_BYTES = 64 * 1024

# A duplicate always returns 200: nothing new was accepted.
HTTP_STATUS = {
    Status.PENDING_APPROVAL: 202,  # accepted, waiting for a human
    Status.INVALID: 400,
    Status.FAILED: 503,  # a (mock) dependency was unavailable
}


def create_app(pipeline: CertificatePipeline | None = None) -> Flask:
    """Build the Flask app. Tests pass their own pipeline (temp folders, fake registry)."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
    app.extensions["pipeline"] = pipeline or CertificatePipeline.from_settings()

    @app.post("/webhook/certificate-request")
    def certificate_request():  # type: ignore[no-untyped-def]
        """Run the posted event through the pipeline and return the result as JSON."""
        result = app.extensions["pipeline"].process_json(request.get_data(as_text=True), source="webhook")
        code = 200 if result.duplicate else HTTP_STATUS.get(result.status, 200)
        return jsonify(result.to_dict()), code

    return app


def main() -> None:
    """Start the local development server."""
    load_env_file()
    create_app().run(host=HOST, port=PORT, debug=False)


if __name__ == "__main__":
    main()
