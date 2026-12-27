"""The password gate and the limits on costly requests."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth
from app.config import settings


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "correct horse")
    auth._hits.clear()
    app = FastAPI()
    app.middleware("http")(auth.guard)
    app.include_router(auth.router)
    app.get("/api/health")(lambda: {"ok": True})
    app.get("/api/news")(lambda: [])
    app.post("/api/research/run")(lambda: {"started": True})
    return TestClient(app)


def test_data_needs_a_login_but_health_does_not(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/news").status_code == 401
    assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"password": "correct horse"}).status_code == 200
    assert client.get("/api/news").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/news").status_code == 401


def test_tokens_expire_and_cannot_be_forged(client):
    assert auth.valid_token(auth.make_token())
    assert not auth.valid_token(auth.make_token(now=0))
    assert not auth.valid_token("9999999999.deadbeef")


def test_costly_requests_and_password_guessing_are_limited(client):
    for _ in range(auth.LOGIN_TRIES):
        client.post("/api/auth/login", json={"password": "no"})
    assert client.post("/api/auth/login", json={"password": "correct horse"}).status_code == 429
    client.cookies.set(auth.COOKIE, auth.make_token())
    codes = [client.post("/api/research/run").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
