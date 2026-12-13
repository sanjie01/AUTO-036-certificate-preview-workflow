"""Errors raised by the mock connectors."""


class MockServiceError(Exception):
    """A transient failure of a mock external service. Safe to retry."""
