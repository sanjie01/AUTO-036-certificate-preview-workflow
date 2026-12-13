"""Fixtures shared by all test files (pytest loads this file automatically)."""
from __future__ import annotations

from pathlib import Path

import pytest

from helpers import Env


@pytest.fixture
def env(tmp_path: Path) -> Env:
    """A fresh, isolated workflow environment for one test."""
    return Env(tmp_path)
