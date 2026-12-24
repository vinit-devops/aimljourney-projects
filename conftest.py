"""Shared pytest setup: make every project importable and keep tests offline."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
for project in sorted((ROOT / "projects").glob("week-*")):
    sys.path.append(str(project))

from offline import block_network  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def _offline() -> None:
    block_network()
