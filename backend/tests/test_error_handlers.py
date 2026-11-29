"""Unit tests for global exception handlers in app.errors."""

from __future__ import annotations

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import ConfigError
from app.errors import install_error_handlers


def _make_app() -> TestClient:
    mini = FastAPI()
    install_error_handlers(mini)

    @mini.get("/cfg")
    def _cfg():
        raise ConfigError("missing key")

    @mini.get("/pg")
    def _pg():
        raise psycopg.OperationalError("connection lost")

    @mini.get("/boom")
    def _boom():
        raise RuntimeError("unexpected")

    return TestClient(mini, raise_server_exceptions=False)


def test_unhandled_exception_handlers():
    c = _make_app()

    r_cfg = c.get("/cfg")
    assert r_cfg.status_code == 503
    assert r_cfg.json()["error"]["code"] == "CONFIG_ERROR"

    r_pg = c.get("/pg")
    assert r_pg.status_code == 503
    assert r_pg.json()["error"]["code"] == "DATABASE_UNAVAILABLE"

    r_boom = c.get("/boom")
    assert r_boom.status_code == 500
    assert r_boom.json()["error"]["code"] == "INTERNAL_ERROR"
