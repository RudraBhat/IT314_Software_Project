"""Public API (docs/architecture/api_contracts.md s.1): privacy, filters, no demo fallback."""

import pytest

pytestmark = pytest.mark.db

FORBIDDEN = {"reporter_id", "reporter_name", "reporter_phone", "description", "address_text",
             "landmark", "details", "incident_id", "canonical_incident_id", "version"}


def _verified(make, **fields):
    staff = make.staff()
    base = {
        "status": "VERIFIED", "verified_priority": "HIGH", "verified_by": staff["user_id"],
        "verified_at": "2026-10-24T12:00:00Z", "district": "Surat", "latitude": 21.17024,
        "longitude": 72.83113, "scenario": "CYCLONE",
    }
    base.update(fields)
    return make.incident(**base)


def test_only_verified_dispatched_resolved_are_public(client, make):
    ok = _verified(make)
    hidden = [make.incident(), make.incident(status="REJECTED"), make.incident(status="NEEDS_INFORMATION"),
              _verified(make, status="CLOSED", closed_at="2026-10-25T00:00:00Z")]
    refs = {i["reference"] for i in client.get("/api/v1/public/incidents").json()}
    assert ok["incident_ref"] in refs
    assert not refs & {h["incident_ref"] for h in hidden}


def test_unverified_by_officer_is_not_public(client, make):
    row = make.incident(status="VERIFIED", verified_priority="HIGH", verified_by=None)
    assert row["incident_ref"] not in {i["reference"] for i in client.get("/api/v1/public/incidents").json()}


def test_no_pii_and_coordinates_rounded(client, make):
    row = _verified(make)
    item = next(i for i in client.get("/api/v1/public/incidents").json() if i["reference"] == row["incident_ref"])
    assert not FORBIDDEN & set(item)
    assert item["latitude"] == 21.1702 and item["longitude"] == 72.8311
    assert item["scenario"] == "cyclone" and item["status"] == "VERIFIED" and item["verified_priority"] == "HIGH"


def test_simulated_rows_hidden_outside_development(client, make, monkeypatch):
    from app.config import get_settings
    row = _verified(make, is_simulated=True)
    get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "production")
    try:
        assert row["incident_ref"] not in {i["reference"] for i in client.get("/api/v1/public/incidents").json()}
    finally:
        get_settings.cache_clear()


def test_filters(client, make):
    a = _verified(make, district="Kutch", scenario="CYCLONE", latitude=23.1139, longitude=70.0278)
    b = _verified(make, district="Surat", scenario="URBAN_FLOODING")
    by_district = {i["reference"] for i in client.get("/api/v1/public/incidents?district=kutch").json()}
    assert a["incident_ref"] in by_district and b["incident_ref"] not in by_district
    by_scn = {i["reference"] for i in client.get("/api/v1/public/incidents?scenario=urban_flooding").json()}
    assert b["incident_ref"] in by_scn and a["incident_ref"] not in by_scn
    box = {i["reference"] for i in client.get("/api/v1/public/incidents?bbox=69.5,22.5,70.5,24").json()}
    assert a["incident_ref"] in box and b["incident_ref"] not in box


def test_bad_parameters_are_422_not_demo_data(client):
    assert client.get("/api/v1/public/incidents?scenario=earthquake").status_code == 422
    assert client.get("/api/v1/public/incidents?bbox=1,2,3").status_code == 422
    assert client.get("/api/v1/public/incidents?bbox=70,25,69,20").status_code == 422


def test_campaigns_and_alerts_shape(client):
    assert client.get("/api/v1/public/campaigns").status_code == 200
    assert client.get("/api/v1/public/alerts").status_code == 200


def _insert_content(sql, status: str, title: str, scenario: str = "URBAN_FLOODING") -> None:
    sql.execute(
        "INSERT INTO safety_content (scenario, title, body, status, source, published_at) "
        "VALUES (%s::scenario_type, %s, %s, %s::content_status, 'NDMA guidelines', "
        "CASE WHEN %s = 'PUBLISHED' THEN now() END)",
        (scenario, title, "Move to higher ground early and avoid floodwater.", status, status),
    )


def test_public_safety_content_lists_only_published_guidance(client, sql):
    import uuid

    tag = uuid.uuid4().hex[:8]
    _insert_content(sql, "PUBLISHED", f"Flood guidance {tag}")
    _insert_content(sql, "DRAFT", f"Draft guidance {tag}")
    _insert_content(sql, "ARCHIVED", f"Old guidance {tag}")
    r = client.get("/api/v1/public/safety-content")
    assert r.status_code == 200
    titles = [i["title"] for i in r.json() if tag in i["title"]]
    assert titles == [f"Flood guidance {tag}"]
    item = next(i for i in r.json() if tag in i["title"])
    assert item["source"] == "NDMA guidelines" and item["scenario"] == "urban_flooding"
    assert not {"author_id", "approved_by", "published_by", "author_name", "approver_name"} & set(item)


def test_public_shelters_uses_read_only_mode(client, monkeypatch):
    """Public shelters must use read_only autocommit mode, not transaction."""
    from app import db

    transaction_called = False
    read_only_called = False

    orig_transaction = db.transaction
    orig_read_only = db.read_only

    def spy_transaction():
        nonlocal transaction_called
        transaction_called = True
        return orig_transaction()

    def spy_read_only():
        nonlocal read_only_called
        read_only_called = True
        return orig_read_only()

    monkeypatch.setattr(db, "transaction", spy_transaction)
    monkeypatch.setattr(db, "read_only", spy_read_only)

    res = client.get("/api/v1/public/shelters")
    assert res.status_code == 200
    assert read_only_called, "GET /api/v1/public/shelters must use db.read_only()"
    assert not transaction_called, "GET /api/v1/public/shelters must not use db.transaction()"


def test_public_incidents_limit_parameter_and_bounds(client, make):
    """The public map returns the 200 most recent incidents by default; ?limit= accepts 1..1000."""
    import uuid

    # A district of its own, so incidents left by other tests in the shared database are not counted.
    district = f"Limit-{uuid.uuid4().hex[:8]}"
    staff = make.staff()
    for _ in range(5):
        make.incident(
            status="VERIFIED", verified_priority="HIGH", verified_by=staff["user_id"],
            verified_at="2026-10-24T12:00:00Z", district=district, scenario="CYCLONE",
        )
    res_default = client.get(f"/api/v1/public/incidents?district={district}")
    assert res_default.status_code == 200
    assert len(res_default.json()) == 5

    res_limited = client.get(f"/api/v1/public/incidents?district={district}&limit=2")
    assert res_limited.status_code == 200
    assert len(res_limited.json()) == 2

    assert client.get("/api/v1/public/incidents?limit=0").status_code == 422
    assert client.get("/api/v1/public/incidents?limit=1001").status_code == 422


def test_public_safety_content_filters_by_scenario_and_rejects_unknown(client, sql):
    import uuid

    tag = uuid.uuid4().hex[:8]
    _insert_content(sql, "PUBLISHED", f"Cyclone guidance {tag}", "CYCLONE")
    only_cyclone = client.get("/api/v1/public/safety-content", params={"scenario": "cyclone"}).json()
    assert any(tag in i["title"] for i in only_cyclone) and all(i["scenario"] == "cyclone" for i in only_cyclone)
    assert client.get("/api/v1/public/safety-content", params={"scenario": "earthquake"}).status_code == 422


def test_public_updates_list_only_published_and_hide_internal_fields(client, sql):
    import uuid

    tag = uuid.uuid4().hex[:8]
    for status in ("PUBLISHED", "DRAFT"):
        sql.execute(
            "INSERT INTO public_updates (scenario, title, body, area_label, status, published_at) "
            "VALUES ('URBAN_FLOODING', %s, 'Avoid the underpass until further notice.', 'Ward 12', %s::content_status, "
            "CASE WHEN %s = 'PUBLISHED' THEN now() END)",
            (f"{status} update {tag}", status, status),
        )
    r = client.get("/api/v1/public/updates")
    assert r.status_code == 200
    mine = [i for i in r.json() if tag in i["title"]]
    assert [i["title"] for i in mine] == [f"PUBLISHED update {tag}"]
    assert not {"incident_id", "incident_ref", "created_by", "published_by", "author_name"} & set(mine[0])
