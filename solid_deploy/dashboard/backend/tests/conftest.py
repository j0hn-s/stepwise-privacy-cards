"""Pytest fixtures shared across the dashboard backend test suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


# Add the backend package to PYTHONPATH so `app.*` imports resolve.
BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The stepwise-privacy-cards repo root for this test session."""
    return Path(os.environ.get("FLTA_REPO", BACKEND.parents[2]))


@pytest.fixture()
def client(repo_root: Path) -> TestClient:
    """A FastAPI TestClient pointing at the local repo's pod federation."""
    os.environ["FLTA_REPO"] = str(repo_root)
    from app.config import override_settings, Settings
    # Force-rebuild settings so any env override is picked up
    override_settings(Settings())
    from app.main import build_app
    app = build_app()
    return TestClient(app)
