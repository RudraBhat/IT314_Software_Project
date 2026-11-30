"""Every dispatch and donation state change leaves a complete audit trail.

Who did it, from where, why, and what changed: the record a review of an incident depends on.
"""

import uuid
from datetime import timedelta

import pytest

from app import db
from app.auth import Principal
from app.config import ConfigError, get_settings
from app.payments import get_gateway, is_sandbox_gateway
from app.services import dispatch as dispatch_svc
from app.services import donation_endings

pytestmark = pytest.mark.db

IP = "203.0.113.9"


@pytest.fixture
def order(make):
    """A REQUESTED dispatch and the dispatcher acting on it."""
    dispatch = make.field_dispatch(make.field_team_user())
    staff = dispatch["staff"]
    actor = Principal(
        user_id=staff["user_id"], email=staff["email"], full_name="Duty Officer",
        role="DISASTER_MGMT", mfa_verified=True, ip=IP,
    )
    return actor, dispatch["dispatch_id"]


def _apply(handler, actor, dispatch_id, **values):
    with db.transaction() as conn:
        return handler(conn, actor, dispatch_id, **values)


def _entry(sql, entity_id, action):
    return sql.execute(
        "SELECT actor_id, entity_type, result::text AS result, rationale, before_state, after_state, "
        "host(ip_address) AS ip FROM audit_logs WHERE entity_id = %s AND action = %s",
        (entity_id, action),
    ).fetchone()


def _progress(sql, dispatch_id, status):
    return sql.execute(
        "SELECT note, recorded_by FROM dispatch_progress WHERE dispatch_id = %s AND status = %s",
        (dispatch_id, status),
    ).fetchone()


def _order_row(sql, dispatch_id):
    return sql.execute("SELECT * FROM dispatch_orders WHERE dispatch_id = %s", (dispatch_id,)).fetchone()


def _held(sql, dispatch_id):
    return sql.execute(
        "SELECT COUNT(*) AS n FROM resource_assignments WHERE dispatch_id = %s AND released_at IS NULL",
        (dispatch_id,),
    ).fetchone()["n"]


def test_acknowledgement_records_who_confirmed_and_how(sql, order):
    actor, dispatch_id = order

    result = _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id,
                    acknowledged_by="  Station officer ", channel="IN_PERSON", note="Crew leaving")

    who = "Station officer (via in person)"
    assert (result["status"], result["acknowledged_by"]) == ("ACKNOWLEDGED", who)
    row = _order_row(sql, dispatch_id)
    assert (row["status"], row["acknowledged_by"]) == ("ACKNOWLEDGED", who)
    assert row["acknowledged_at"] is not None
    entry = _entry(sql, dispatch_id, "DISPATCH_ACKNOWLEDGED")
    assert (entry["actor_id"], entry["entity_type"], entry["ip"]) == (actor.user_id, "dispatch_order", IP)
    assert entry["rationale"] == "Crew leaving"
    assert entry["before_state"] == {"status": "REQUESTED"}
    assert entry["after_state"] == {"status": "ACKNOWLEDGED", "acknowledged_by": who, "channel": "IN_PERSON"}
    assert _progress(sql, dispatch_id, "ACKNOWLEDGED") == {"note": "Crew leaving", "recorded_by": actor.user_id}


def test_acknowledgement_defaults_to_the_signed_in_person_and_is_idempotent(sql, order):
    actor, dispatch_id = order

    _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)
    again = _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)

    assert again["status"] == "ACKNOWLEDGED"
    entry = _entry(sql, dispatch_id, "DISPATCH_ACKNOWLEDGED")
    assert entry["rationale"] == "Duty Officer (via other)"
    count = sql.execute("SELECT COUNT(*) AS n FROM audit_logs WHERE entity_id = %s "
                        "AND action = 'DISPATCH_ACKNOWLEDGED'", (dispatch_id,)).fetchone()["n"]
    assert count == 1


def test_rejection_records_the_reason_and_frees_the_team(sql, order):
    actor, dispatch_id = order

    _apply(dispatch_svc.apply_rejection, actor, dispatch_id,
           reason="No boat available", reported_by="Control room", channel="PHONE")

    assert _order_row(sql, dispatch_id)["status"] == "REJECTED"
    assert _held(sql, dispatch_id) == 0
    entry = _entry(sql, dispatch_id, "DISPATCH_REJECTED")
    assert (entry["actor_id"], entry["rationale"], entry["ip"]) == (actor.user_id, "No boat available", IP)
    assert entry["after_state"] == {"status": "REJECTED", "reported_by": "Control room", "channel": "PHONE"}
    assert _progress(sql, dispatch_id, "REJECTED")["note"] == "No boat available"
    released = sql.execute(
        "SELECT l.actor_id, l.rationale FROM audit_logs l JOIN resource_assignments a "
        "ON a.resource_id = l.entity_id WHERE a.dispatch_id = %s AND l.action = 'RESOURCE_RELEASED'",
        (dispatch_id,)).fetchone()
    assert released == {"actor_id": actor.user_id, "rationale": "Dispatch rejected: No boat available"}


def test_progress_records_the_position_only_when_both_coordinates_are_given(sql, order):
    actor, dispatch_id = order
    _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)

    _apply(dispatch_svc.apply_progress, actor, dispatch_id, event="on_scene", note="At the bridge",
           latitude=23.0, longitude=72.5)
    _apply(dispatch_svc.apply_progress, actor, dispatch_id, event="UPDATE", latitude=23.0)

    scene = _entry(sql, dispatch_id, "DISPATCH_PROGRESS_ON_SCENE")
    assert (scene["actor_id"], scene["ip"], scene["rationale"]) == (actor.user_id, IP, "At the bridge")
    assert scene["after_state"] == {
        "event": "ON_SCENE", "channel": "OTHER", "reported_by": "Duty Officer", "note": "At the bridge",
        "latitude": 23.0, "longitude": 72.5,
    }
    update = _entry(sql, dispatch_id, "DISPATCH_PROGRESS_UPDATE")
    assert update["rationale"] == "Progress: UPDATE"
    assert "latitude" not in update["after_state"]


def test_en_route_moves_the_dispatch_and_the_incident(sql, order):
    actor, dispatch_id = order
    _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)

    _apply(dispatch_svc.apply_progress, actor, dispatch_id, event="EN_ROUTE", reported_by="Team lead",
           channel="RADIO", note="Rolling")

    row = _order_row(sql, dispatch_id)
    assert row["status"] == "DISPATCHED"
    entry = _entry(sql, dispatch_id, "DISPATCH_EN_ROUTE")
    assert (entry["actor_id"], entry["rationale"], entry["ip"]) == (actor.user_id, "Rolling", IP)
    assert entry["before_state"] == {"status": "ACKNOWLEDGED"}
    assert entry["after_state"] == {
        "status": "DISPATCHED", "event": "EN_ROUTE", "channel": "RADIO",
        "reported_by": "Team lead", "note": "Rolling",
    }
    incident = _entry(sql, row["incident_id"], "INCIDENT_DISPATCHED")
    assert (incident["actor_id"], incident["rationale"]) == (actor.user_id, f"{row['dispatch_ref']} en route")


def test_completion_records_the_outcome_and_leaves_the_incident_open(sql, order):
    actor, dispatch_id = order
    _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)
    _apply(dispatch_svc.apply_progress, actor, dispatch_id, event="EN_ROUTE")

    _apply(dispatch_svc.apply_completion, actor, dispatch_id, confirmed_by="Team lead", channel="RADIO",
           summary="Twelve people moved", civilians_evacuated=12, civilians_treated=0)

    row = _order_row(sql, dispatch_id)
    assert row["status"] == "COMPLETED"
    assert _held(sql, dispatch_id) == 0
    entry = _entry(sql, dispatch_id, "DISPATCH_COMPLETED")
    assert (entry["actor_id"], entry["rationale"], entry["ip"]) == (actor.user_id, "Twelve people moved", IP)
    assert entry["after_state"] == {
        "status": "COMPLETED", "confirmed_by": "Team lead", "channel": "RADIO",
        "summary": "Twelve people moved", "civilians_evacuated": 12, "civilians_treated": 0,
    }
    incident = _entry(sql, row["incident_id"], "DISPATCH_COMPLETED")
    assert (incident["entity_type"], incident["actor_id"], incident["ip"]) == ("incident", actor.user_id, IP)
    assert "remains open for dispatcher resolution" in incident["rationale"]
    status = sql.execute("SELECT status FROM incidents WHERE incident_id = %s",
                         (row["incident_id"],)).fetchone()["status"]
    assert status == "DISPATCHED"
    assert _progress(sql, dispatch_id, "COMPLETED")["note"] == "Twelve people moved"


def test_completion_without_figures_names_who_confirmed_it(sql, order):
    actor, dispatch_id = order
    _apply(dispatch_svc.apply_acknowledgement, actor, dispatch_id)
    _apply(dispatch_svc.apply_progress, actor, dispatch_id, event="EN_ROUTE")

    _apply(dispatch_svc.apply_completion, actor, dispatch_id)

    entry = _entry(sql, dispatch_id, "DISPATCH_COMPLETED")
    assert entry["rationale"] == "Confirmed by Duty Officer"
    assert not {"civilians_evacuated", "civilians_treated"} & entry["after_state"].keys()


def test_a_late_report_is_kept_as_a_failed_audit_entry(sql, order):
    actor, dispatch_id = order

    with db.transaction() as conn:
        dispatch = dispatch_svc.lock_dispatch(conn, dispatch_id)
        error = dispatch_svc.state_conflict(conn, actor, dispatch, "COMPLETION")

    assert (error.status, error.code) == (409, "DISPATCH_NOT_ACKNOWLEDGED")
    entry = _entry(sql, dispatch_id, "DISPATCH_COMPLETION_CONFLICT")
    assert (entry["actor_id"], entry["result"], entry["ip"]) == (actor.user_id, "FAILURE", IP)
    assert entry["rationale"] == "COMPLETION reported while dispatch is REQUESTED"


# ── donations ───────────────────────────────────────────────────────────


def _pending_donation(sql, campaign, age_minutes=0):
    return sql.execute(
        """
        INSERT INTO donations (campaign_id, amount, currency, status, gateway_name, gateway_order_id,
                               idempotency_key, is_anonymous, created_at)
        VALUES (%s, 100, 'INR', 'PENDING', 'MOCK_GATEWAY', %s, %s, TRUE, now() - make_interval(mins => %s))
        RETURNING *
        """,
        (campaign["campaign_id"], f"order_{uuid.uuid4().hex}", uuid.uuid4().hex, age_minutes),
    ).fetchone()


def test_the_payment_window_is_whole_minutes(monkeypatch):
    assert donation_endings.ttl_minutes() == 30
    monkeypatch.setattr(donation_endings, "PENDING_TTL", timedelta(seconds=1_859))

    assert donation_endings.ttl_minutes() == 30


def test_expiry_is_audited_for_each_donation(sql, campaign):
    stale, fresh = _pending_donation(sql, campaign, 31), _pending_donation(sql, campaign, 29)

    with db.transaction() as conn:
        assert donation_endings.expire_stale_donations(conn, donation_id=stale["donation_id"]) == 1
        assert donation_endings.expire_stale_donations(conn, donation_id=fresh["donation_id"]) == 0

    entry = _entry(sql, stale["donation_id"], "DONATION_EXPIRED")
    assert (entry["actor_id"], entry["entity_type"], entry["result"]) == (None, "donation", "FAILURE")
    assert entry["rationale"] == "No verified payment within 30 minutes"
    assert entry["after_state"] == {"status": "FAILED", "failure_reason": "EXPIRED"}


def test_a_failure_is_audited_with_actor_reason_and_address(sql, campaign, order):
    actor, _ = order
    donation = _pending_donation(sql, campaign)

    with db.transaction() as conn:
        updated = donation_endings.mark_failed(
            conn, donation, "ABANDONED", actor=actor, rationale="Donor closed the payment window", ip=IP)

    assert (updated["status"], updated["failure_reason"]) == ("FAILED", "ABANDONED")
    entry = _entry(sql, donation["donation_id"], "DONATION_FAILED")
    assert (entry["actor_id"], entry["entity_type"], entry["result"], entry["ip"]) == (
        actor.user_id, "donation", "FAILURE", IP)
    assert entry["rationale"] == "Donor closed the payment window"
    assert entry["after_state"] == {"status": "FAILED", "failure_reason": "ABANDONED"}


def test_a_donation_that_already_ended_is_left_alone(sql, campaign):
    donation = _pending_donation(sql, campaign)
    with db.transaction() as conn:
        donation_endings.mark_failed(conn, donation, "ABANDONED", actor=None, rationale="first")
        again = donation_endings.mark_failed(conn, donation, "EXPIRED", actor=None, rationale="second")

    assert again == donation
    reason = sql.execute("SELECT failure_reason FROM donations WHERE donation_id = %s",
                         (donation["donation_id"],)).fetchone()["failure_reason"]
    assert reason == "ABANDONED"


def test_an_unknown_failure_reason_is_a_programming_error():
    with pytest.raises(ValueError, match="'TIMEOUT'"):
        donation_endings.mark_failed(None, {}, "TIMEOUT", actor=None, rationale="x")


# ── gateway selection ───────────────────────────────────────────────────


@pytest.mark.parametrize("name", [None, "", "SOMETHING_OLD"])
def test_a_donation_from_an_unknown_gateway_is_shown_as_sandbox(name):
    assert is_sandbox_gateway(name) is True


def test_a_broken_gateway_configuration_names_every_missing_value(monkeypatch):
    monkeypatch.setenv("PAYMENT_GATEWAY", "razorpay")
    for variable in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        monkeypatch.delenv(variable, raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(ConfigError) as caught:
            get_gateway()
    finally:
        get_settings.cache_clear()

    assert str(caught.value) == (
        "PAYMENT_GATEWAY=razorpay requires RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET"
    )
