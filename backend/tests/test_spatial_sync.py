"""Unit tests for automated spatial boundary synchronization service."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services import spatial_sync
from app.services.spatial_sync import (
    BoundarySource,
    _check_upstream_headers,
    check_and_sync_all_sources,
    get_registered_sources,
    get_sync_status,
    is_source_due_for_check,
    sync_boundary_source,
)


def _sample_source(url: str = "https://example.org/gujarat.geojson", interval: int = 720) -> BoundarySource:
    return BoundarySource(
        key="gujarat_districts",
        name="Gujarat Administrative Districts",
        level="DISTRICT",
        state_name="Gujarat",
        url=url,
        check_interval_hours=interval,
    )


class _FakeCursor:
    def __init__(self, one=None, many=None):
        self._one = one
        self._many = many if many is not None else []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class _FakeConn:
    def __init__(self, responses=None):
        self.calls = []
        self._responses = list(responses or [])

    def execute(self, query, params=None):
        self.calls.append((query, params))
        if self._responses:
            return self._responses.pop(0)
        return _FakeCursor()


def test_get_registered_sources_empty_when_unconfigured(monkeypatch):
    monkeypatch.setattr(spatial_sync, "get_settings", lambda: MagicMock(geojson_gujarat_districts_url=""))
    assert get_registered_sources() == []


def test_get_registered_sources_returns_gujarat_source(monkeypatch):
    monkeypatch.setattr(
        spatial_sync,
        "get_settings",
        lambda: MagicMock(
            geojson_gujarat_districts_url="https://example.org/gj.geojson",
            boundary_sync_interval_hours=480,
        ),
    )
    sources = get_registered_sources()
    assert len(sources) == 1
    assert sources[0].key == "gujarat_districts"
    assert sources[0].url == "https://example.org/gj.geojson"
    assert sources[0].check_interval_hours == 480


def test_check_upstream_headers_304_not_modified():
    resp = MagicMock(status_code=304)
    with patch("app.services.spatial_sync.httpx.get", return_value=resp) as mock_get:
        modified, etag, last_mod, body = _check_upstream_headers(
            "https://example.org/gj.geojson", etag='"v1"', last_modified="Mon, 01 Jan 2026 00:00:00 GMT"
        )
    assert modified is False
    assert etag == '"v1"'
    assert last_mod == "Mon, 01 Jan 2026 00:00:00 GMT"
    assert body is None
    sent_headers = mock_get.call_args.kwargs["headers"]
    assert sent_headers["If-None-Match"] == '"v1"'
    assert sent_headers["If-Modified-Since"] == "Mon, 01 Jan 2026 00:00:00 GMT"


def test_check_upstream_headers_200_ok():
    resp = MagicMock(
        status_code=200,
        headers={"ETag": '"v2"', "Last-Modified": "Tue, 02 Jan 2026 00:00:00 GMT"},
        content=b'{"type":"FeatureCollection","features":[]}',
    )
    with patch("app.services.spatial_sync.httpx.get", return_value=resp):
        modified, etag, last_mod, body = _check_upstream_headers("https://example.org/gj.geojson", None, None)
    assert modified is True
    assert etag == '"v2"'
    assert last_mod == "Tue, 02 Jan 2026 00:00:00 GMT"
    assert body == b'{"type":"FeatureCollection","features":[]}'


def test_check_upstream_headers_http_error_propagates():
    with (
        patch("app.services.spatial_sync.httpx.get", side_effect=httpx.ConnectError("boom")),
        pytest.raises(httpx.HTTPError),
    ):
        _check_upstream_headers("https://example.org/gj.geojson", None, None)


def test_is_source_due_for_check_branches():
    src = _sample_source(interval=24)

    # No state row -> due
    conn_none = _FakeConn([_FakeCursor(one=None)])
    due, row = is_source_due_for_check(src, conn=conn_none)
    assert due is True
    assert row is None

    # last_synced_at is None -> due
    conn_unsynced = _FakeConn([_FakeCursor(one={"last_synced_at": None, "last_checked_at": None})])
    due, _ = is_source_due_for_check(src, conn=conn_unsynced)
    assert due is True

    # last_checked_at is None -> due
    conn_unchecked = _FakeConn([_FakeCursor(one={"last_synced_at": datetime.now(UTC), "last_checked_at": None})])
    due, _ = is_source_due_for_check(src, conn=conn_unchecked)
    assert due is True

    # Recent naive timestamp -> not due
    recent_naive = (datetime.now(UTC) - timedelta(hours=2)).replace(tzinfo=None)
    conn_recent = _FakeConn([_FakeCursor(one={"last_synced_at": datetime.now(UTC), "last_checked_at": recent_naive})])
    due, _ = is_source_due_for_check(src, conn=conn_recent)
    assert due is False

    # Old timestamp via db.transaction() -> due
    old_ts = datetime.now(UTC) - timedelta(hours=30)
    conn_old = _FakeConn([_FakeCursor(one={"last_synced_at": old_ts, "last_checked_at": old_ts})])

    @contextmanager
    def _fake_tx():
        yield conn_old

    with patch.object(spatial_sync.db, "transaction", _fake_tx):
        due, _ = is_source_due_for_check(src)
    assert due is True


def test_sync_boundary_source_skips_when_not_due(monkeypatch):
    src = _sample_source()
    monkeypatch.setattr(spatial_sync, "is_source_due_for_check", lambda s, conn=None: (False, {"etag": '"v1"'}))
    res = sync_boundary_source(src, force=False)
    assert res == {"status": "skipped", "reason": "not_due", "source": "gujarat_districts"}


def test_sync_boundary_source_skips_on_remote_error(monkeypatch):
    src = _sample_source()
    monkeypatch.setattr(spatial_sync, "is_source_due_for_check", lambda s, conn=None: (True, None))
    monkeypatch.setattr(
        spatial_sync,
        "_check_upstream_headers",
        MagicMock(side_effect=httpx.ReadTimeout("timed out")),
    )
    res = sync_boundary_source(src)
    assert res["status"] == "skipped"
    assert res["reason"].startswith("remote_unavailable_")


def test_sync_boundary_source_304_updates_timestamp_with_and_without_conn(monkeypatch):
    src = _sample_source()
    state = {"etag": '"v1"', "last_modified": "Mon"}
    monkeypatch.setattr(spatial_sync, "is_source_due_for_check", lambda s, conn=None: (True, state))
    monkeypatch.setattr(
        spatial_sync,
        "_check_upstream_headers",
        lambda u, e, lm: (False, '"v1"', "Mon", None),
    )

    conn = _FakeConn()
    res = sync_boundary_source(src, conn=conn)
    assert res == {"status": "skipped", "reason": "304_not_modified", "source": "gujarat_districts", "etag": '"v1"'}
    assert "UPDATE boundary_sync_state" in conn.calls[0][0]

    tx_conn = _FakeConn()

    @contextmanager
    def _fake_tx():
        yield tx_conn

    with patch.object(spatial_sync.db, "transaction", _fake_tx):
        res2 = sync_boundary_source(src)
    assert res2["reason"] == "304_not_modified"
    assert len(tx_conn.calls) == 1


def test_sync_boundary_source_invalid_or_empty_geojson(monkeypatch):
    src = _sample_source()
    monkeypatch.setattr(spatial_sync, "is_source_due_for_check", lambda s, conn=None: (True, None))

    monkeypatch.setattr(spatial_sync, "_check_upstream_headers", lambda u, e, lm: (True, '"v2"', None, b"not-json"))
    assert sync_boundary_source(src)["reason"] == "invalid_or_empty_geojson"

    monkeypatch.setattr(
        spatial_sync,
        "_check_upstream_headers",
        lambda u, e, lm: (True, '"v2"', None, b'{"type":"FeatureCollection","features":[]}'),
    )
    assert sync_boundary_source(src) == {"status": "empty", "source": "gujarat_districts", "count": 0}


def test_sync_boundary_source_upserts_valid_features(monkeypatch):
    src = _sample_source()
    payload = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"district": "  ahmedabad  "}, "geometry": {"type": "Polygon", "coordinates": []}},
            {"properties": {"dtname": "SURAT"}, "geometry": {"type": "Polygon", "coordinates": []}},
            {"properties": {}, "geometry": {"type": "Polygon", "coordinates": []}},  # skipped: no name
            {"properties": {"name": "Kutch"}, "geometry": None},  # skipped: no geometry
        ],
    }
    monkeypatch.setattr(spatial_sync, "is_source_due_for_check", lambda s, conn=None: (True, None))
    monkeypatch.setattr(
        spatial_sync,
        "_check_upstream_headers",
        lambda u, e, lm: (True, '"v3"', "Wed", json.dumps(payload).encode("utf-8")),
    )

    conn = _FakeConn()
    res = sync_boundary_source(src, force=True, conn=conn)
    assert res == {
        "status": "synced",
        "source": "gujarat_districts",
        "count": 2,
        "etag": '"v3"',
        "last_modified": "Wed",
    }
    # 2 district upserts + 1 boundary_sync_state upsert
    assert len(conn.calls) == 3
    assert conn.calls[0][1]["district_name"] == "Ahmedabad"
    assert conn.calls[1][1]["district_name"] == "Surat"
    assert conn.calls[2][1]["count"] == 2

    # Also test db.transaction() path when conn is None
    tx_conn = _FakeConn()

    @contextmanager
    def _fake_tx():
        yield tx_conn

    with patch.object(spatial_sync.db, "transaction", _fake_tx):
        res2 = sync_boundary_source(src, force=True)
    assert res2["status"] == "synced"
    assert len(tx_conn.calls) == 3


def test_check_and_sync_all_sources_handles_success_and_exception(monkeypatch):
    s1 = _sample_source()
    s2 = BoundarySource(key="other", name="Other", level="DISTRICT", state_name="Gujarat", url="https://x")
    monkeypatch.setattr(spatial_sync, "get_registered_sources", lambda: [s1, s2])

    def _sync(source, force=False, conn=None):
        if source.key == "other":
            raise RuntimeError("db error")
        return {"status": "synced", "source": source.key, "count": 5}

    monkeypatch.setattr(spatial_sync, "sync_boundary_source", _sync)
    results = check_and_sync_all_sources(force=True)
    assert results[0] == {"status": "synced", "source": "gujarat_districts", "count": 5}
    assert results[1] == {"status": "error", "source": "other", "error": "db error"}


def test_get_sync_status_with_and_without_conn():
    rows = [{"source_key": "gujarat_districts", "status": "SYNCED"}]
    conn = _FakeConn([_FakeCursor(many=rows)])
    assert get_sync_status(conn=conn) == rows

    tx_conn = _FakeConn([_FakeCursor(many=rows)])

    @contextmanager
    def _fake_tx():
        yield tx_conn

    with patch.object(spatial_sync.db, "transaction", _fake_tx):
        assert get_sync_status() == rows
