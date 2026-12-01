"""Tests for DM staff management routes (app.routers.dm.staff)."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest


@pytest.mark.db
def test_staff_lifecycle_create_list_permissions_and_reset_mfa(client, sql, staff_user, citizen_user):
    # Ensure staff_user has SUPERVISOR permission (fixture gives DISPATCH, SUPERVISOR)
    headers = staff_user["headers"]

    # 1. Create staff directly with password
    email1 = f"dm-direct-{uuid.uuid4().hex[:8]}@example.in"
    r1 = client.post(
        "/api/v1/dm/staff",
        headers=headers,
        json={
            "email": email1,
            "full_name": "Direct Staff",
            "password": "StrongPassword!123",
            "phone": "+919876543210",
            "designation": "Duty Officer",
            "permissions": ["DISPATCH", "CLOSURE"],
        },
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    uid1 = d1["user_id"]
    assert d1["email"] == email1
    assert d1["permissions"] == ["CLOSURE", "DISPATCH"]
    assert d1["mfa_secret"]
    assert "otpauth://" in d1["mfa_uri"]

    # 2. Duplicate email -> 409 EMAIL_TAKEN
    r_dup = client.post(
        "/api/v1/dm/staff",
        headers=headers,
        json={
            "email": email1,
            "full_name": "Duplicate",
            "password": "StrongPassword!123",
            "permissions": [],
        },
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["error"]["code"] == "EMAIL_TAKEN"

    # 3. Unknown permission -> 422
    r_bad_perm = client.post(
        "/api/v1/dm/staff",
        headers=headers,
        json={
            "email": f"bad-{uuid.uuid4().hex[:8]}@example.in",
            "full_name": "Bad Perm",
            "permissions": ["NONEXISTENT_PERM"],
        },
    )
    assert r_bad_perm.status_code == 422

    # 4. Create staff via email invitation (no password)
    email2 = f"dm-invite-{uuid.uuid4().hex[:8]}@example.in"
    with patch("app.routers.dm.staff.email_service.send_invitation_email") as mock_invite:
        r2 = client.post(
            "/api/v1/dm/staff",
            headers=headers,
            json={
                "email": email2,
                "full_name": "Invited Staff",
                "permissions": ["MODERATOR"],
            },
        )
    assert r2.status_code == 201, r2.text
    d2 = r2.json()
    assert d2["status"] == "PENDING_SETUP"
    mock_invite.assert_called_once()

    # 5. List staff includes both created accounts
    r_list = client.get("/api/v1/dm/staff", headers=headers)
    assert r_list.status_code == 200
    emails = {item["email"]: item for item in r_list.json()}
    assert email1 in emails
    assert email2 in emails
    assert emails[email1]["mfa_enabled"] is True

    # 6. Set permissions on uid1
    r_perm = client.put(
        f"/api/v1/dm/staff/{uid1}/permissions",
        headers=headers,
        json={"permissions": ["PUBLISHER"]},
    )
    assert r_perm.status_code == 200
    assert r_perm.json()["permissions"] == ["PUBLISHER"]

    # Invalid permission in PUT -> 422
    r_perm_bad = client.put(
        f"/api/v1/dm/staff/{uid1}/permissions",
        headers=headers,
        json={"permissions": ["INVALID"]},
    )
    assert r_perm_bad.status_code == 422

    # 7. Self-modify guards -> 400 SELF_MODIFY
    my_id = staff_user["user_id"]
    assert client.put(
        f"/api/v1/dm/staff/{my_id}/permissions",
        headers=headers,
        json={"permissions": ["DISPATCH"]},
    ).status_code == 400
    assert client.post(f"/api/v1/dm/staff/{my_id}/reset-mfa", headers=headers).status_code == 400

    # 8. Not found & Non-DM user -> 404 / 400
    assert client.put(
        f"/api/v1/dm/staff/{uuid.uuid4()}/permissions",
        headers=headers,
        json={"permissions": []},
    ).status_code == 404
    r_non_dm = client.put(
        f"/api/v1/dm/staff/{citizen_user['user_id']}/permissions",
        headers=headers,
        json={"permissions": []},
    )
    assert r_non_dm.status_code == 400
    assert r_non_dm.json()["error"]["code"] == "NOT_DM_STAFF"

    # 9. Reset MFA on uid1 -> new secret + token_version incremented
    before_tv = sql.execute("SELECT token_version FROM user_auth WHERE user_id = %s", (uid1,)).fetchone()[
        "token_version"
    ]
    r_reset = client.post(f"/api/v1/dm/staff/{uid1}/reset-mfa", headers=headers)
    assert r_reset.status_code == 200
    assert r_reset.json()["mfa_secret"] != d1["mfa_secret"]
    after_tv = sql.execute("SELECT token_version FROM user_auth WHERE user_id = %s", (uid1,)).fetchone()[
        "token_version"
    ]
    assert after_tv == before_tv + 1
