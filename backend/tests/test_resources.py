"""Resource reservation and release: quantity limits, status changes and the audit trail."""

from decimal import Decimal

import pytest

from app import db
from app.auth import Principal
from app.errors import ApiError
from app.services import resources

pytestmark = pytest.mark.db

IP = "203.0.113.7"


@pytest.fixture
def setup(make):
    """A supply of five units, an open dispatch and the dispatcher who reserves from it."""
    dispatch = make.field_dispatch(make.field_team_user())
    staff = dispatch["staff"]
    principal = Principal(
        user_id=staff["user_id"], email=staff["email"], full_name="Dispatcher",
        role="DISASTER_MGMT", mfa_verified=True, ip=IP,
    )
    return principal, dispatch, make.resource(quantity=5, type_="SUPPLY")


def _reserve(principal, dispatch, resource, quantity):
    with db.transaction() as conn:
        return resources.reserve(
            conn, principal, resource_id=resource["resource_id"], dispatch=dispatch, quantity=Decimal(quantity)
        )


def _row(sql, resource):
    return sql.execute(
        "SELECT quantity_available, status, version FROM resources WHERE resource_id = %s",
        (resource["resource_id"],),
    ).fetchone()


def _audit(sql, resource, action):
    return sql.execute(
        "SELECT actor_id, entity_type, rationale, before_state, after_state, host(ip_address) AS ip "
        "FROM audit_logs WHERE entity_id = %s AND action = %s",
        (resource["resource_id"], action),
    ).fetchall()


@pytest.mark.parametrize(("current", "available", "expected"), [
    ("AVAILABLE", "0", "ASSIGNED"),
    ("ASSIGNED", "0.5", "AVAILABLE"),
    ("UNAVAILABLE", "3", "UNAVAILABLE"),
    ("MAINTENANCE", "0", "MAINTENANCE"),
])
def test_status_follows_availability_unless_an_operator_set_it(current, available, expected):
    assert resources.derive_status(current, Decimal(available)) == expected


@pytest.mark.parametrize("quantity", ["0", "-1"])
def test_a_reservation_must_be_for_more_than_nothing(sql, setup, quantity):
    principal, dispatch, resource = setup

    with pytest.raises(ApiError) as caught:
        _reserve(principal, dispatch, resource, quantity)

    assert (caught.value.status, caught.value.code) == (422, "VALIDATION_FAILED")
    assert _row(sql, resource)["quantity_available"] == 5


def test_reserving_everything_leaves_none_and_marks_the_resource_assigned(sql, setup):
    principal, dispatch, resource = setup

    _reserve(principal, dispatch, resource, "5")

    row = _row(sql, resource)
    assert (row["quantity_available"], row["status"]) == (0, "ASSIGNED")
    assert row["version"] == resource["version"] + 1


def test_more_than_is_available_is_refused_with_the_figures(sql, setup):
    principal, dispatch, resource = setup

    with pytest.raises(ApiError) as caught:
        _reserve(principal, dispatch, resource, "6")

    assert caught.value.code == "RESOURCE_CONFLICT"
    details = caught.value.details
    assert details["resource_id"] == str(resource["resource_id"])
    assert (Decimal(details["available"]), Decimal(details["requested"])) == (5, 6)
    assert _row(sql, resource)["quantity_available"] == 5


@pytest.mark.parametrize("status", resources.TERMINAL_DISPATCH)
def test_nothing_can_be_reserved_for_a_finished_dispatch(setup, status):
    principal, dispatch, resource = setup

    with pytest.raises(ApiError) as caught:
        _reserve(principal, {**dispatch, "status": status}, resource, "1")

    assert caught.value.code == "DISPATCH_CLOSED"


def test_a_resource_under_maintenance_cannot_be_reserved(sql, setup):
    principal, dispatch, resource = setup
    sql.execute("UPDATE resources SET status = 'MAINTENANCE' WHERE resource_id = %s", (resource["resource_id"],))

    with pytest.raises(ApiError) as caught:
        _reserve(principal, dispatch, resource, "1")

    assert caught.value.code == "RESOURCE_UNAVAILABLE"
    assert caught.value.details == {"resource_id": str(resource["resource_id"])}
    assert "maintenance" in caught.value.message


def test_a_reservation_is_audited_with_who_what_and_before_and_after(sql, setup):
    principal, dispatch, resource = setup

    assignment = _reserve(principal, dispatch, resource, "2")

    [entry] = _audit(sql, resource, "RESOURCE_RESERVED")
    assert (entry["actor_id"], entry["entity_type"], entry["ip"]) == (principal.user_id, "resource", IP)
    assert entry["before_state"]["status"] == "AVAILABLE"
    assert Decimal(str(entry["before_state"]["quantity_available"])) == 5
    assert Decimal(str(entry["after_state"]["quantity_available"])) == 3
    assert entry["after_state"]["dispatch_id"] == str(dispatch["dispatch_id"])
    assert entry["after_state"]["assignment_id"] == str(assignment["assignment_id"])


def test_release_returns_the_quantity_closes_the_assignment_and_is_audited(sql, setup):
    principal, dispatch, resource = setup
    assignment = _reserve(principal, dispatch, resource, "5")

    with db.transaction() as conn:
        resources.release(conn, principal, assignment, "Mission over")

    row = _row(sql, resource)
    assert (row["quantity_available"], row["status"]) == (5, "AVAILABLE")
    closed = sql.execute("SELECT released_at FROM resource_assignments WHERE assignment_id = %s",
                         (assignment["assignment_id"],)).fetchone()
    assert closed["released_at"] is not None
    [entry] = _audit(sql, resource, "RESOURCE_RELEASED")
    assert (entry["actor_id"], entry["entity_type"], entry["rationale"], entry["ip"]) == (
        principal.user_id, "resource", "Mission over", IP)
    assert Decimal(str(entry["after_state"]["quantity_available"])) == 5
    assert entry["after_state"]["assignment_id"] == str(assignment["assignment_id"])


def test_release_never_returns_more_than_the_total(sql, setup):
    principal, dispatch, resource = setup
    assignment = _reserve(principal, dispatch, resource, "2")
    # The stock was topped back up by hand while the units were still out.
    sql.execute("UPDATE resources SET quantity_available = quantity_total WHERE resource_id = %s",
                (resource["resource_id"],))

    with db.transaction() as conn:
        resources.release(conn, principal, assignment, "Mission over")

    assert _row(sql, resource)["quantity_available"] == 5


def test_releasing_a_dispatch_releases_every_open_assignment_once(sql, setup, make):
    principal, dispatch, resource = setup
    second = make.resource(quantity=3, type_="SUPPLY")
    _reserve(principal, dispatch, resource, "2")
    _reserve(principal, dispatch, second, "3")

    with db.transaction() as conn:
        # Two supplies reserved here, plus the field team the fixture assigned.
        assert resources.release_all_for_dispatch(conn, principal, dispatch["dispatch_id"], "Stand down") == 3
    with db.transaction() as conn:
        assert resources.release_all_for_dispatch(conn, principal, dispatch["dispatch_id"], "Stand down") == 0

    assert _row(sql, resource)["quantity_available"] == 5
    assert _row(sql, second)["quantity_available"] == 3
    [entry] = _audit(sql, second, "RESOURCE_RELEASED")
    assert (entry["actor_id"], entry["rationale"]) == (principal.user_id, "Stand down")


def test_an_automatic_release_has_no_actor(sql, setup):
    principal, dispatch, resource = setup
    assignment = _reserve(principal, dispatch, resource, "1")

    with db.transaction() as conn:
        resources.release(conn, None, assignment, "Timed out")

    [entry] = _audit(sql, resource, "RESOURCE_RELEASED")
    assert (entry["actor_id"], entry["ip"]) == (None, None)
