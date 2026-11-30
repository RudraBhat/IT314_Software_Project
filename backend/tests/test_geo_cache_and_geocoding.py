"""Unit tests for PostGIS boundary cache, geocoding fallbacks, and spatial helpers in app.geo."""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from app import geo


class _FakeResult:
    def __init__(self, one=None, many=None):
        self._one = one
        self._many = many if many is not None else []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class _FakeConn:
    def __init__(self, responses=None, raise_on_execute=False):
        self.calls = []
        self._responses = list(responses or [])
        self._raise = raise_on_execute
        self.committed = False

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if self._raise:
            raise RuntimeError("db failure")
        if self._responses:
            return self._responses.pop(0)
        return _FakeResult()

    def commit(self):
        self.committed = True


def test_load_boundary_cache_no_db_url(monkeypatch):
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(database_url=""))
    assert geo.load_boundaries_from_db() is False


def test_load_boundary_cache_no_state_row(monkeypatch):
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(database_url="postgres://x"))
    conn = _FakeConn([_FakeResult(one=None)])
    assert geo.load_boundaries_from_db(conn=conn) is False


def test_load_boundary_cache_multipolygon_and_centroids(monkeypatch):
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(database_url="postgres://x"))
    orig_bbox = dict(geo.GUJARAT_BBOX)
    orig_poly = list(geo._GUJARAT_POLYGON)
    orig_centroids = list(geo._DISTRICT_CENTROIDS)
    orig_cache = dict(geo._GEO_CACHE)

    multipoly = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[70.0, 21.0], [71.0, 21.0], [71.0, 22.0], [70.0, 21.0]]],
            [[[68.0, 20.0], [74.0, 20.0], [74.0, 24.0], [68.0, 24.0], [68.0, 20.0]]],
        ],
    }
    conn = _FakeConn([
        _FakeResult(one={"geojson": json.dumps(multipoly), "box2d": "BOX(68.1 20.1,74.5 24.7)"}),
        _FakeResult(many=[{"district_name": "Ahmedabad", "lat": 23.02, "lon": 72.57}]),
    ])
    try:
        ok = geo.load_boundaries_from_db(conn=conn)
        assert ok is True
        assert geo.GUJARAT_BBOX["min_lon"] == 68.1
        assert geo.GUJARAT_BBOX["max_lat"] == 24.7
        assert len(geo._GUJARAT_POLYGON) == 5
        assert geo._DISTRICT_CENTROIDS == [("Ahmedabad", 23.02, 72.57)]
        assert geo.get_boundary_cache_status()["source"] == "postgis"
    finally:
        geo.GUJARAT_BBOX.clear()
        geo.GUJARAT_BBOX.update(orig_bbox)
        geo._GUJARAT_POLYGON[:] = orig_poly
        geo._DISTRICT_CENTROIDS[:] = orig_centroids
        geo._GEO_CACHE.clear()
        geo._GEO_CACHE.update(orig_cache)


def test_load_boundary_cache_polygon_via_transaction_and_exception(monkeypatch):
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(database_url="postgres://x"))
    orig_bbox = dict(geo.GUJARAT_BBOX)
    orig_poly = list(geo._GUJARAT_POLYGON)
    orig_centroids = list(geo._DISTRICT_CENTROIDS)
    orig_cache = dict(geo._GEO_CACHE)

    poly = {"type": "Polygon", "coordinates": [[[69.0, 21.0], [73.0, 21.0], [73.0, 24.0], [69.0, 21.0]]]}
    tx_conn = _FakeConn([
        _FakeResult(one={"geojson": json.dumps(poly), "box2d": "BOX(69.0 21.0, 73.0 24.0)"}),
        _FakeResult(many=[]),
    ])

    @contextmanager
    def _fake_tx():
        yield tx_conn

    try:
        with patch("app.db.transaction", _fake_tx):
            assert geo.load_boundaries_from_db() is True
            assert len(geo._GUJARAT_POLYGON) == 4

        bad_conn = _FakeConn(raise_on_execute=True)
        assert geo.load_boundaries_from_db(conn=bad_conn) is False
    finally:
        geo.GUJARAT_BBOX.clear()
        geo.GUJARAT_BBOX.update(orig_bbox)
        geo._GUJARAT_POLYGON[:] = orig_poly
        geo._DISTRICT_CENTROIDS[:] = orig_centroids
        geo._GEO_CACHE.clear()
        geo._GEO_CACHE.update(orig_cache)


def test_resolve_district_online_google_and_nominatim(monkeypatch):
    # 1. Google Maps succeeds
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(google_maps_api_key="gkey"))
    g_resp = MagicMock(
        json=lambda: {
            "status": "OK",
            "results": [
                {
                    "address_components": [
                        {"types": ["administrative_area_level_2"], "long_name": "Kutch"},
                        {"types": ["administrative_area_level_1"], "long_name": "Gujarat"},
                    ]
                }
            ],
        }
    )
    with patch("app.geo.httpx.get", return_value=g_resp):
        assert geo.resolve_district_online(23.2, 69.6) == ("Kutch", "Gujarat")

    # 2. Google fails -> falls back to Nominatim
    nom_resp = MagicMock(
        json=lambda: {"address": {"state_district": "Porbandar District", "state": "Gujarat"}}
    )
    with patch("app.geo.httpx.get", side_effect=[httpx.ConnectError("gfail"), nom_resp]):
        assert geo.resolve_district_online(21.6, 69.6) == ("Porbandar", "Gujarat")

    # 3. Both fail -> (None, None)
    monkeypatch.setattr(geo, "get_settings", lambda: SimpleNamespace(google_maps_api_key=""))
    with patch("app.geo.httpx.get", side_effect=httpx.ReadTimeout("timeout")):
        assert geo.resolve_district_online(21.6, 69.6) == (None, None)


def test_postgis_query_helpers_and_cache_write():
    conn = _FakeConn([_FakeResult(one={"district": "Surat"}), _FakeResult(one={"inside": True})])
    assert geo._query_postgis_district(conn, 21.17, 72.83) == "Surat"
    assert geo._query_postgis_in_state(conn, 21.17, 72.83, "Gujarat") is True

    geo._cache_district_in_postgis(conn, "Surat", "Gujarat", 21.17, 72.83)
    assert conn.committed is True

    bad_conn = _FakeConn(raise_on_execute=True)
    assert geo._query_postgis_district(bad_conn, 21.17, 72.83) is None
    assert geo._query_postgis_in_state(bad_conn, 21.17, 72.83) is None
    geo._cache_district_in_postgis(bad_conn, "Surat", "Gujarat", 21.17, 72.83)  # swallows error


def test_is_in_state_and_is_in_gujarat_fallbacks(monkeypatch):
    # Non-Gujarat via PostGIS
    conn_true = _FakeConn([_FakeResult(one={"inside": True})])
    assert geo.is_in_state(19.07, 72.87, state="Maharashtra", conn=conn_true) is True

    # Non-Gujarat via online geocoder
    monkeypatch.setattr(geo, "resolve_district_online", lambda lat, lon: ("Mumbai", "Maharashtra"))
    assert geo.is_in_state(19.07, 72.87, state="Maharashtra") is True
    assert geo.is_in_state(19.07, 72.87, state="Rajasthan") is False

    # is_in_gujarat with PostGIS confirmation
    conn_gj = _FakeConn([_FakeResult(one={"inside": True})])
    assert geo.is_in_gujarat(23.02, 72.57, conn=conn_gj) is True

    # is_in_gujarat near-border: inside BBOX, outside polygon -> asks geocoder
    monkeypatch.setattr(geo, "_bbox_check", lambda lat, lon: True)
    monkeypatch.setattr(geo, "_pip_polygon", lambda lat, lon: False)
    monkeypatch.setattr(geo, "resolve_district_online", lambda lat, lon: ("Valsad", "Gujarat"))
    assert geo.is_in_gujarat(20.3, 72.9) is True

    monkeypatch.setattr(geo, "resolve_district_online", lambda lat, lon: (None, None))
    assert geo.is_in_gujarat(20.3, 72.9) is False


def test_district_for_and_get_known_districts(monkeypatch):
    # 1. PostGIS hit
    conn_hit = _FakeConn([_FakeResult(one={"district": "Vadodara"})])
    assert geo.district_for(22.3, 73.18, conn=conn_hit) == "Vadodara"

    # 2. Online geocoder fallback with state mismatch -> None
    monkeypatch.setattr(geo, "_bbox_check", lambda lat, lon: True)
    monkeypatch.setattr(geo, "_pip_polygon", lambda lat, lon: False)
    monkeypatch.setattr(geo, "resolve_district_online", lambda lat, lon: ("Udaipur", "Rajasthan"))
    assert geo.district_for(24.5, 73.7, state_filter="Gujarat") is None

    # 3. Online geocoder match + cache in PostGIS
    conn_cache = _FakeConn([_FakeResult(one=None)])  # _query_postgis_district returns None
    monkeypatch.setattr(geo, "resolve_district_online", lambda lat, lon: ("Bharuch", "Gujarat"))
    assert geo.district_for(21.7, 72.99, conn=conn_cache) == "Bharuch"
    assert conn_cache.committed is True

    # 4. get_known_districts
    conn_d = _FakeConn([_FakeResult(many=[{"district_name": "Ahmedabad"}, {"district_name": "Surat"}])])
    assert geo.get_known_districts(conn=conn_d) == ["Ahmedabad", "Surat"]
    assert geo.get_known_districts(conn=_FakeConn(raise_on_execute=True)) == []
    assert geo.get_known_districts() == []
