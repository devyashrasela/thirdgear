import json
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import AppError
from app.core.settings import Settings
from app.core_deps import DbSession
from app.main import create_app

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts" / "examples"


def load_example(operation: str, filename: str) -> dict:
    return json.loads((CONTRACTS / operation / filename).read_text(encoding="utf-8"))


def test_health_matches_example_without_database():
    app = create_app(Settings(database_url=None))
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == load_example("getHealth", "success.json")
        assert response.headers["X-Request-ID"].startswith("req_")
        schema = client.get("/openapi.json").json()
        assert schema["paths"]["/health"]["get"]["operationId"] == "getHealth"
        assert "/api/v1/health" not in schema["paths"]


def test_domain_and_router_errors_use_the_shared_envelope():
    app = create_app(Settings(database_url=None))
    example = load_example("createBooking", "conflict.json")

    @app.post("/conflict")
    def conflict():
        error = example["error"]
        raise AppError(409, error["code"], error["message"])

    with TestClient(app) as client:
        response = client.post("/conflict")
        assert response.status_code == 409
        example["error"]["request_id"] = response.headers["X-Request-ID"]
        assert response.json() == example

        assert client.get("/missing").json()["error"]["code"] == "NOT_FOUND"
        response = client.post("/health")
        assert response.status_code == 405
        assert response.headers["Allow"] == "GET"
        assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_validation_envelope_omits_submitted_values():
    app = create_app(Settings(database_url=None))

    class Payload(BaseModel):
        count: int

    @app.post("/validate")
    def validate(payload: Payload):
        return payload

    with TestClient(app) as client:
        response = client.post("/validate", json={"count": "private-input"})
    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "INVALID_INPUT",
        "message": "Check the input.",
        "fields": {"body.count": ["Invalid value."]},
        "request_id": response.headers["X-Request-ID"],
    }


def test_session_dependency_fails_closed_without_database_configuration():
    app = create_app(Settings(database_url=None))

    @app.get("/needs-session")
    def needs_session(session: DbSession):
        return {"open": session.is_active}

    with TestClient(app) as client:
        response = client.get("/needs-session")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_unexpected_error_keeps_cors_and_sanitizes_the_response():
    origin = "http://localhost:5173"
    app = create_app(Settings(database_url=None, web_origin=origin))

    @app.get("/broken")
    def broken():
        raise RuntimeError("private-internal-detail")

    with TestClient(app) as client:
        response = client.get("/broken", headers={"Origin": origin})
        assert response.status_code == 500
        assert response.headers["Access-Control-Allow-Origin"] == origin
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"
        assert "private-internal-detail" not in response.text
        disallowed = client.get("/health", headers={"Origin": "https://other.example"})
        assert "Access-Control-Allow-Origin" not in disallowed.headers
