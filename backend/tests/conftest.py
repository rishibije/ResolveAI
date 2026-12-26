"""Shared pytest fixtures for ResolveAI backend foundation tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client() -> TestClient:
    """Return a TestClient bound to a fresh FastAPI app instance."""
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
