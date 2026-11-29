"""Tests for DM ingestion control routes (app.routers.dm.ingestion)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest


@pytest.mark.db
def test_ingestion_health_and_poll_require_operator_and_work(client, staff_user, make):
    # Staff without DISPATCH or SUPERVISOR -> 403
    mod = make.staff("MODERATOR")
    r_forbidden = client.get("/api/v1/dm/ingestion/health", headers=mod["headers"])
    assert r_forbidden.status_code == 403
    assert client.post("/api/v1/dm/ingestion/poll", headers=mod["headers"]).status_code == 403

    # Authorized operator -> health returns sources & history_available=True
    r_health = client.get("/api/v1/dm/ingestion/health", headers=staff_user["headers"])
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["history_available"] is True
    assert isinstance(body["sources"], list)

    # Poll delegates to run_ingestion("ALL")
    with patch("app.routers.dm.ingestion.run_ingestion", return_value=[{"source": "SACHET", "status": "SUCCESS"}]) as mock_run:
        r_poll = client.post("/api/v1/dm/ingestion/poll", headers=staff_user["headers"])
    assert r_poll.status_code == 200
    assert r_poll.json() == [{"source": "SACHET", "status": "SUCCESS"}]
    mock_run.assert_called_once_with("ALL")


def test_ingestion_health_no_database_fallback(client, monkeypatch):
    from app.auth import Principal, require_dm
    from app.routers.dm import ingestion as ing_mod

    fake_user = Principal(
        user_id="00000000-0000-0000-0000-000000000001",
        email="op@example.in",
        role="DISASTER_MGMT",
        full_name="Op",
        mfa_verified=True,
        permissions=frozenset({"DISPATCH"}),
    )
    client.app.dependency_overrides[require_dm] = lambda: fake_user
    monkeypatch.setattr(ing_mod, "get_settings", lambda: SimpleNamespace(database_url=""))
    try:
        r = client.get("/api/v1/dm/ingestion/health")
        assert r.status_code == 200
        assert r.json() == {"sources": [], "history_available": False}
    finally:
        client.app.dependency_overrides.pop(require_dm, None)
