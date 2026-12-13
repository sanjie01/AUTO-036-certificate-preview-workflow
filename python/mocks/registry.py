"""Mock participant registry: an in-memory lookup that can be told to fail.

Set MOCK_REGISTRY_FAIL_TIMES=N to make the first N lookups raise
MockServiceError. This is how the retry behaviour is demonstrated.
"""
from __future__ import annotations

from mocks.errors import MockServiceError
from workflow.config import env_int
from workflow.models import RegistryRecord

# participant_id -> status. All data is fictional.
DEFAULT_RECORDS: dict[str, str] = {
    "P-1001": "active",
    "P-1002": "active",
    "P-1003": "active",
    "P-1004": "active",
    "P-1005": "inactive",
}


class MockParticipantRegistry:
    """Looks up a participant's registry status. Never uses the network."""

    def __init__(self, records: dict[str, str] | None = None, fail_times: int | None = None) -> None:
        """`fail_times` defaults to the MOCK_REGISTRY_FAIL_TIMES environment variable."""
        self._records = dict(DEFAULT_RECORDS if records is None else records)
        if fail_times is None:
            fail_times = env_int("MOCK_REGISTRY_FAIL_TIMES", 0, minimum=0)
        self._fail_remaining = fail_times
        self.calls = 0

    def lookup(self, participant_id: str) -> RegistryRecord | None:
        """Return the participant's record, or None if unknown.

        Raises MockServiceError while simulated failures remain.
        """
        self.calls += 1
        if self._fail_remaining > 0:
            self._fail_remaining -= 1
            raise MockServiceError(f"registry unavailable (simulated failure on call {self.calls})")
        status = self._records.get(participant_id)
        return None if status is None else RegistryRecord(participant_id, status)
