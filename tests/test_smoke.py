from typing import Any

from fastapi.testclient import TestClient


def test_docs_and_openapi_load(app: Any) -> None:
    client = TestClient(app)
    assert client.get("/docs").status_code == 200
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/auth/login" in paths
    assert "/api/auth/email/start" in paths
    assert "/api/auth/email/verify" in paths


def test_unknown_route_is_404(app: Any) -> None:
    assert TestClient(app).get("/does-not-exist").status_code == 404
