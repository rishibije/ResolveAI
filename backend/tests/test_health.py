"""Foundation tests for /health, CORS headers, settings, and error handling."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.base import Base


def test_health_liveness_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "ResolveAI API"
    assert body["database"] == "not_checked"
    assert "version" in body
    assert "environment" in body


def test_health_check_db_without_database_url_returns_503(
    client: TestClient,
    monkeypatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "")
    from app.core import config

    config.get_settings.cache_clear()
    try:
        response = client.get("/health?check_db=true")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["database"] == "unreachable"
    finally:
        config.get_settings.cache_clear()


def test_not_found_returns_structured_error(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "HTTP_404"
    assert "message" in body["error"]


def test_validation_error_returns_structured_422(client: TestClient) -> None:
    response = client.get("/health?check_db=not-a-bool")
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(body["error"]["details"], list)


def test_cors_allows_configured_origin(client: TestClient) -> None:
    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_settings_parses_comma_and_json_cors_origins() -> None:
    csv_settings = Settings(CORS_ORIGINS="http://localhost:5173, http://localhost:3000")
    assert csv_settings.CORS_ORIGINS == ["http://localhost:5173", "http://localhost:3000"]

    json_settings = Settings(CORS_ORIGINS='["https://app.example.com"]')
    assert json_settings.CORS_ORIGINS == ["https://app.example.com"]


def test_base_metadata_naming_convention() -> None:
    assert "pk" in Base.metadata.naming_convention
    assert "fk" in Base.metadata.naming_convention
    assert "uq" in Base.metadata.naming_convention
    assert "ck" in Base.metadata.naming_convention
    assert "ix" in Base.metadata.naming_convention
