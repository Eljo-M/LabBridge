"""Shared pytest fixtures for LabBridge backend tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.db import DatabaseStore  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def tmp_db_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'test_labbridge.db'}"


@pytest.fixture()
def db_store(tmp_db_url: str) -> DatabaseStore:
    store = DatabaseStore(tmp_db_url)
    yield store
    store.close()


@pytest.fixture()
def client(tmp_db_url: str) -> TestClient:
    settings = Settings(
        environment="test",
        database_url=tmp_db_url,
        provider_mode="offline",
        enforce_pii_redaction=True,
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
    app.state.store.close()
