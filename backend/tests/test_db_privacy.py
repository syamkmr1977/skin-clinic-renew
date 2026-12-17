"""Database errors never carry the values of their parameters (review #45 F1; AC4; TR-BE-03,
TR-BE-18). A refused value can be a patient's name or mobile; every engine of the application hides
bound parameters, so neither an error message nor a log line repeats them. All values are invented.
"""

import ast
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import get_engine
from tests.conftest import sign_in

# The driver refuses a NUL inside a text parameter: the value travels only as a bound parameter, so
# only the engine's parameter list could repeat it. (A message the database server writes itself,
# such as a failed cast, can quote a value; hide_parameters does not cover that.)
SECRET = "Zephyrine\x00Quillfeather 9000077123"
BACKEND = Path(__file__).resolve().parents[1]
FAILING = text("SELECT CAST(:value AS text)")


def _error_text(engine) -> str:
    with engine.connect() as conn, pytest.raises(DBAPIError) as caught:
        conn.execute(FAILING, {"value": SECRET})
    return str(caught.value)


def test_the_application_engine_hides_parameters():
    message = _error_text(get_engine())
    assert "Zephyrine" not in message and "9000077123" not in message
    assert "hidden due to hide_parameters" in message


def test_the_test_engine_hides_parameters(engine):
    message = _error_text(engine)
    assert "Zephyrine" not in message and "9000077123" not in message


def test_every_engine_in_the_code_hides_parameters():
    """Each create_engine / engine_from_config call in app/, alembic/ and tests/conftest.py passes
    hide_parameters=True."""
    files = [
        *(BACKEND / "app").rglob("*.py"),
        BACKEND / "alembic" / "env.py",
        BACKEND / "tests" / "conftest.py",
    ]
    calls = []
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name in ("create_engine", "engine_from_config"):
                    hidden = any(
                        k.arg == "hide_parameters"
                        and isinstance(k.value, ast.Constant)
                        and k.value.value is True
                        for k in node.keywords
                    )
                    calls.append((f"{path.relative_to(BACKEND)}:{node.lineno}", hidden))
    assert len(calls) >= 4, calls
    assert all(hidden for _, hidden in calls), [where for where, hidden in calls if not hidden]


def test_a_database_error_in_a_request_logs_no_parameter_value(app, db, world, caplog, monkeypatch):
    """A forced database error with a parameter: the 500 and the app.errors log hold no value."""
    from app.modules.patients import service

    def failing_search(db_, actor, **_):
        db_.execute(FAILING, {"value": SECRET})

    monkeypatch.setattr(service, "search", failing_search)
    for name in ("app.request", "app.errors"):
        monkeypatch.setattr(logging.getLogger(name), "disabled", False)
    caplog.set_level(logging.DEBUG)
    with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as client:
        headers = sign_in(client, world.users["admin"].username)
        r = client.post("/api/v1/patients/search", json={"q": "invented"}, headers=headers)
    assert r.status_code == 500 and r.json()["error"]["code"] == "server_error"
    errors = [rec for rec in caplog.records if rec.name == "app.errors"]
    assert errors, "the error handler logged nothing"
    logged = caplog.text + " ".join(str(rec.args) + str(rec.exc_info) for rec in caplog.records)
    for secret in ("Zephyrine", "Quillfeather", "9000077123"):
        assert secret not in logged, secret
        assert secret not in r.text, secret
