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


@pytest.mark.db
def test_ingestion_health_counts_all_states_and_identifies_latest_error(
    client, staff_user, monkeypatch, sql
):
    from uuid import uuid4

    from app.routers.dm import ingestion as ing_mod

    source = f"HEALTH_TEST_{uuid4().hex[:12]}"
    monkeypatch.setattr(ing_mod, "enabled_adapters", lambda: [SimpleNamespace(name=source)])
    statuses = ["SUCCESS", "PARTIAL", "FAILED", "RUNNING", "SKIPPED", "PREVIEW", "CUSTOM"]
    for index, status in enumerate(statuses):
        message = "newest partial detail" if status == "PARTIAL" else "older failure" if status == "FAILED" else None
        sql.execute(
            """INSERT INTO ingest_runs (source, status, started_at, finished_at, error_message)
               VALUES (%s, %s, now() - (%s * interval '1 minute'), now(), %s)""",
            (source, status, index + 1, message),
        )

    response = client.get("/api/v1/dm/ingestion/health", headers=staff_user["headers"])
    assert response.status_code == 200, response.text
    row = response.json()["sources"][0]
    assert row["status"] == "SUCCESS"
    assert row["runs_24h"] == 7
    assert sum(row[key] for key in (
        "successes_24h", "partials_24h", "failures_24h", "running_24h",
        "skipped_24h", "previews_24h", "other_24h",
    )) == row["runs_24h"]
    assert row["last_error_status"] == "PARTIAL"
    assert row["last_error"] == "newest partial detail"
    assert row["last_error_at"] is not None
