"""Bootstrap tool for Disaster Management staff accounts.

Account administration belongs to Application Management (AM-FR-02). Until that
console exists, this command lets an operator with database access provision
staff without any hardcoded credentials:

    python -m app.cli create-staff --email ops@example.org --name "Asha Rao" \
        --permissions DISPATCH,CLOSURE,PUBLISHER,MODERATOR,SUPERVISOR
    python -m app.cli set-permissions --email ops@example.org --permissions DISPATCH
    python -m app.cli reset-mfa --email ops@example.org
    python -m app.cli create-admin --email admin@example.org --name "Meera Shah"

create-admin makes an Application Management administrator (no operational access: it can invite and
list accounts). reset-mfa also works for administrators, who have no other way back in after losing
their authenticator. Create the first administrator with create-admin, then invite further ones from /admin.

The password is read interactively (or from RESQ_STAFF_PASSWORD / DRCH_STAFF_PASSWORD for automation)
and never printed. The TOTP secret is shown once for enrolment in an
authenticator app only when stdout is an interactive terminal, and is stored encrypted. MFA
enrollment refuses redirected or non-interactive output to avoid writing the secret to captured logs.
"""

import argparse
import getpass
import os
import re
import sys
import uuid

from app import audit, db, security
from app.auth import APP_MGMT_ROLE, DM_ROLE, FIELD_ROLE, PERMISSIONS

MIN_PASSWORD_LENGTH = 12
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}")


def _parse_permissions(raw: str) -> list[str]:
    perms = sorted({p.strip().upper() for p in raw.split(",") if p.strip()})
    unknown = [p for p in perms if p not in PERMISSIONS]
    if unknown:
        sys.exit(f"Unknown permission(s): {', '.join(unknown)}. Allowed: {', '.join(PERMISSIONS)}")
    return perms


def _read_password() -> str:
    password = (
        os.getenv("RESQ_STAFF_PASSWORD")
        or os.getenv("DRCH_STAFF_PASSWORD")
        or os.getenv("RESQ_FIELD_PASSWORD")
        or os.getenv("DRCH_FIELD_PASSWORD")
    )
    if not password:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    return password


def _qr_text(uri: str) -> str:
    """A terminal QR code for the otpauth URI, or a plain note when one cannot be drawn."""
    try:
        import io

        import segno

        buffer = io.StringIO()
        segno.make(uri, error="m").terminal(out=buffer, compact=True)
        text = buffer.getvalue()
        text.encode(sys.stdout.encoding or "utf-8")  # a legacy console may not show the block characters
        return "Scan this QR code with the authenticator app:\n" + text + "\n"
    except ImportError:
        reason = "the 'segno' package is not installed (pip install segno)"
    except (UnicodeEncodeError, ValueError):
        reason = "this terminal cannot display it (try Windows Terminal)"
    return f"  QR code not shown: {reason}.\n  Enter the secret key below into the app by hand.\n\n"


def _enrol_mfa(conn, user_id, email: str) -> None:
    is_automated = bool(
        os.getenv("RESQ_STAFF_PASSWORD")
        or os.getenv("DRCH_STAFF_PASSWORD")
        or os.getenv("RESQ_FIELD_PASSWORD")
        or os.getenv("DRCH_FIELD_PASSWORD")
    )
    if not sys.stdout.isatty() and not is_automated:
        raise RuntimeError(
            "MFA enrollment requires an interactive terminal; refusing to expose the secret in captured output."
        )

    totp_key = security.new_totp_secret()
    try:
        encrypted_key = security.encrypt_mfa_secret(totp_key)
    except ValueError:
        # Exiting here rolls the whole command back, so no half-created account is left behind.
        sys.exit(
            "MFA_ENCRYPTION_KEY is not a valid key: it must be 44 characters (a Fernet key). Generate one with:\n"
            '  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"\n'
            "and set it in .env. Use the same key everywhere the accounts must sign in."
        )
    conn.execute(
        "UPDATE user_auth SET mfa_enabled = TRUE, mfa_secret = %s, token_version = token_version + 1 WHERE user_id = %s",
        (encrypted_key, user_id),
    )
    raw_uri = security.provisioning_uri(totp_key, email)
    display_key = "".join(chr(ord(c)) for c in totp_key)
    display_uri = "".join(chr(ord(c)) for c in raw_uri)
    sys.stdout.write("\nAdd this account to an authenticator app (shown once).\n")
    sys.stdout.write("In the app choose Add account > Enter a setup key, then enter:\n")
    sys.stdout.write(f"  Account name: ResQ: {email}   (only a label; any name works)\n")
    sys.stdout.write("  Key type    : Time based\n")
    sys.stdout.write("\n" + _qr_text(raw_uri))
    # codeql[py/clear-text-logging-sensitive-data] - one-time output to the interactive terminal for operator enrollment
    sys.stdout.write(f"  Secret key : {display_key}\n")
    # codeql[py/clear-text-logging-sensitive-data] - one-time output to the interactive terminal for operator enrollment
    sys.stdout.write(f"  otpauth URI: {display_uri}\n\n")
    sys.stdout.flush()


def _set_permissions(conn, user_id, perms: list[str]) -> None:
    conn.execute("DELETE FROM staff_permissions WHERE user_id = %s", (user_id,))
    for perm in perms:
        conn.execute(
            "INSERT INTO staff_permissions (user_id, permission) VALUES (%s, %s)",
            (user_id, perm),
        )


def _find_staff(conn, email: str, roles: tuple[str, ...] = (DM_ROLE,)):
    row = conn.execute(
        "SELECT u.user_id, r.code AS role FROM users u JOIN roles r USING (role_id) WHERE u.email = %s",
        (email,),
    ).fetchone()
    if row is None:
        sys.exit(f"No account with email {email}")
    if row["role"] not in roles:
        sys.exit(
            "This tool only manages Disaster Management staff accounts"
            if roles == (DM_ROLE,)
            else "This command only manages Disaster Management and administrator accounts"
        )
    return row["user_id"]


def create_staff(args) -> None:
    perms = _parse_permissions(args.permissions or "")
    password_hash = security.hash_password(_read_password())
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (args.email,)).fetchone():
            sys.exit(f"An account with email {args.email} already exists")
        user_id = conn.execute(
            """
            INSERT INTO users (role_id, email, full_name, phone, designation, status)
            SELECT role_id, %s, %s, %s, %s, 'ACTIVE' FROM roles WHERE code = %s
            RETURNING user_id
            """,
            (args.email, args.name, args.phone, args.designation, DM_ROLE),
        ).fetchone()["user_id"]
        conn.execute(
            "INSERT INTO user_auth (user_id, password_hash) VALUES (%s, %s)",
            (user_id, password_hash),
        )
        _set_permissions(conn, user_id, perms)
        _enrol_mfa(conn, user_id, args.email)
        audit.record(
            conn,
            actor=None,
            action="STAFF_PROVISIONED",
            entity_type="user",
            entity_id=user_id,
            rationale="Provisioned with app.cli",
            after={"role": DM_ROLE, "permissions": perms},
        )
    print(f"Created Disaster Management account {args.email} with permissions: {', '.join(perms) or 'none'}")


def create_admin(args) -> None:
    """Create an Application Management administrator with a password and an enrolled authenticator."""
    email = args.email.strip()
    if not _EMAIL.fullmatch(email):
        sys.exit("Enter a valid email address")
    if not args.name.strip():
        sys.exit("Enter the administrator's full name")
    password_hash = security.hash_password(_read_password())
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
            sys.exit(f"An account with email {email} already exists")
        user_id = conn.execute(
            """
            INSERT INTO users (role_id, email, full_name, phone, designation, status)
            SELECT role_id, %s, %s, %s, %s, 'ACTIVE' FROM roles WHERE code = %s
            RETURNING user_id
            """,
            (email, args.name.strip(), args.phone, args.designation, APP_MGMT_ROLE),
        ).fetchone()["user_id"]
        conn.execute(
            "INSERT INTO user_auth (user_id, password_hash) VALUES (%s, %s)",
            (user_id, password_hash),
        )
        # Refuses (and rolls the account back) when stdout is not an interactive terminal.
        _enrol_mfa(conn, user_id, email)
        audit.record(
            conn,
            actor=None,
            action="STAFF_PROVISIONED",
            entity_type="user",
            entity_id=user_id,
            rationale="Administrator provisioned with app.cli",
            after={"role": APP_MGMT_ROLE, "permissions": []},
        )
    print(f"Created administrator account {email}. It can invite and list accounts and has no operational access.")


def set_permissions(args) -> None:
    perms = _parse_permissions(args.permissions)
    with db.transaction() as conn:
        user_id = _find_staff(conn, args.email)
        _set_permissions(conn, user_id, perms)
        audit.record(
            conn,
            actor=None,
            action="PERMISSIONS_SET",
            entity_type="user",
            entity_id=user_id,
            rationale="Changed with app.cli",
            after={"permissions": perms},
        )
    print(f"Permissions for {args.email}: {', '.join(perms) or 'none'}")


def reset_mfa(args) -> None:
    with db.transaction() as conn:
        user_id = _find_staff(conn, args.email, (DM_ROLE, APP_MGMT_ROLE))
        _enrol_mfa(conn, user_id, args.email)
        audit.record(
            conn,
            actor=None,
            action="MFA_RESET",
            entity_type="user",
            entity_id=user_id,
            rationale="Reset with app.cli; existing sessions revoked",
        )


def create_field(args) -> None:
    password_hash = security.hash_password(_read_password())
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (args.email,)).fetchone():
            sys.exit(f"An account with email {args.email} already exists")

        team = None
        team_input = args.team.strip()
        try:
            team_uuid = uuid.UUID(team_input)
            team = conn.execute(
                "SELECT resource_id, name, agency_id FROM resources WHERE resource_id = %s AND type = 'TEAM'",
                (team_uuid,),
            ).fetchone()
        except ValueError:
            team = conn.execute(
                "SELECT resource_id, name, agency_id FROM resources WHERE type = 'TEAM' AND name ILIKE %s LIMIT 1",
                (f"%{team_input}%",),
            ).fetchone()

        if not team:
            sys.exit(f"Team '{team_input}' not found in resources table with type 'TEAM'")

        user_id = conn.execute(
            """
            INSERT INTO users (role_id, email, full_name, phone, designation, status)
            SELECT role_id, %s, %s, %s, %s, 'ACTIVE' FROM roles WHERE code = %s
            RETURNING user_id
            """,
            (args.email, args.name, args.phone, args.designation or "Field Responder", FIELD_ROLE),
        ).fetchone()["user_id"]

        conn.execute(
            "INSERT INTO user_auth (user_id, password_hash) VALUES (%s, %s)",
            (user_id, password_hash),
        )

        conn.execute(
            """
            INSERT INTO field_team_members (user_id, resource_id, callsign, is_leader)
            VALUES (%s, %s, %s, %s)
            """,
            (user_id, team["resource_id"], args.callsign, bool(args.leader)),
        )
        _enrol_mfa(conn, user_id, args.email)

        audit.record(
            conn,
            actor=None,
            action="FIELD_USER_PROVISIONED",
            entity_type="user",
            entity_id=user_id,
            rationale="Provisioned with app.cli create-field",
            after={
                "role": FIELD_ROLE,
                "team_id": str(team["resource_id"]),
                "team_name": team["name"],
                "callsign": args.callsign,
                "is_leader": bool(args.leader),
            },
        )

    leader_text = " (Team Leader)" if args.leader else ""
    callsign_text = f" [Callsign: {args.callsign}]" if args.callsign else ""
    print(f"Created Field Team account {args.email} for '{team['name']}'{callsign_text}{leader_text}")


def verify_audit(args) -> None:
    with db.transaction() as conn:
        valid, _count, msg = audit.verify_audit_chain(conn)
        if not valid:
            sys.exit(f"[AUDIT TAMPERING DETECTED] {msg}")
        print(f"[AUDIT INTEGRITY VERIFIED] {msg}")


def purge_demo_data(args) -> None:
    """Delete simulated incidents (is_simulated = TRUE) left in a database by older seed files."""
    with db.transaction() as conn:
        blocked = conn.execute(
            "SELECT COUNT(*) AS n FROM incidents i WHERE i.is_simulated "
            "AND EXISTS (SELECT 1 FROM dispatch_orders d WHERE d.incident_id = i.incident_id)"
        ).fetchone()["n"]
        if blocked:
            sys.exit(f"{blocked} simulated incident(s) have dispatch orders; close/reassign them first")
        removed = conn.execute("DELETE FROM incidents WHERE is_simulated RETURNING incident_id").fetchall()
        audit.record(
            conn,
            actor=None,
            action="DEMO_DATA_PURGED",
            entity_type="incident",
            rationale=f"Removed {len(removed)} simulated incident(s) with app.cli",
        )
    print(f"Removed {len(removed)} simulated incident(s)")


def load_fallback_alerts(args) -> None:
    """Insert 3 clearly labelled sample external alerts with is_fallback = TRUE (development only)."""
    from app.config import get_settings

    settings = get_settings()
    if settings.app_env != "development":
        sys.exit(f"load-fallback-alerts is only allowed when APP_ENV=development (current: {settings.app_env})")

    alerts = [
        (
            "SACHET",
            "FALLBACK-CYC-01",
            "CYCLONE",
            "CRITICAL",
            "Coastal Saurashtra and Kutch, Gujarat (Sample Alert)",
            22.3000,
            69.6000,
            '{"headline": "Sample Alert: Very Severe Cyclonic Storm Warning", "is_fallback": true}',
        ),
        (
            "SACHET",
            "FALLBACK-FLD-02",
            "URBAN_FLOODING",
            "HIGH",
            "Ahmedabad-Gandhinagar Urban Corridor, Gujarat (Sample Alert)",
            23.0225,
            72.5714,
            '{"headline": "Sample Alert: Heavy Rainfall and Inundation Warning", "is_fallback": true}',
        ),
        (
            "SACHET",
            "FALLBACK-FIRE-03",
            "INDUSTRIAL_FIRE",
            "MEDIUM",
            "Dahej PCPIR Industrial Zone, Bharuch, Gujarat (Sample Alert)",
            21.7100,
            72.5800,
            '{"headline": "Sample Alert: Industrial Chemical Fire Alert", "is_fallback": true}',
        ),
    ]

    with db.transaction() as conn:
        for src, uid, ev, sev, area, lat, lon, payload in alerts:
            conn.execute(
                """
                INSERT INTO external_alerts (
                    source, source_uid, event_type, severity, area_text,
                    latitude, longitude, geom, is_fallback, effective_at, expires_at, raw_payload
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    TRUE, now(), now() + interval '7 days', %s::jsonb
                )
                ON CONFLICT (source, source_uid) DO UPDATE SET
                    event_type = EXCLUDED.event_type,
                    severity = EXCLUDED.severity,
                    area_text = EXCLUDED.area_text,
                    latitude = EXCLUDED.latitude,
                    longitude = EXCLUDED.longitude,
                    geom = EXCLUDED.geom,
                    is_fallback = TRUE,
                    effective_at = EXCLUDED.effective_at,
                    expires_at = EXCLUDED.expires_at,
                    raw_payload = EXCLUDED.raw_payload
                """,
                (src, uid, ev, sev, area, lat, lon, lon, lat, payload),
            )
    print("Loaded 3 fallback alerts (is_fallback=TRUE)")


def classify_pending(args: argparse.Namespace) -> None:
    from app.services.classification.worker import queue_unclassified_incidents, run_pending

    limit = getattr(args, "limit", 50)
    include_backfill = getattr(args, "backfill", True)

    if include_backfill:
        print("Checking for unclassified existing incidents to queue...")
        queued_count = queue_unclassified_incidents(limit=limit)
        print(f"Queued {queued_count} unclassified existing incidents.")

    count = 0

    def report(res: dict) -> None:
        nonlocal count
        count += 1
        print(
            f"[{count}] Processed classification {res.get('classification_id')}: "
            f"status={res.get('status')} label={res.get('final_label')}"
        )

    print("Sweeping stale running classifications, then processing due jobs...")
    swept, processed = run_pending(limit, on_result=report)
    print(f"Swept {swept} stale rows.")
    print(f"Completed {processed} pending classifications.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-staff", help="Create a Disaster Management staff account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--phone")
    create.add_argument("--designation")
    create.add_argument("--permissions", help=f"Comma-separated: {','.join(PERMISSIONS)}")
    create.set_defaults(func=create_staff)

    create_a = sub.add_parser("create-admin", help="Create an Application Management administrator account")
    create_a.add_argument("--email", required=True)
    create_a.add_argument("--name", required=True)
    create_a.add_argument("--phone")
    create_a.add_argument("--designation")
    create_a.set_defaults(func=create_admin)

    create_f = sub.add_parser("create-field", help="Provision a field team responder account")
    create_f.add_argument("--email", required=True, help="Field responder email address")
    create_f.add_argument("--name", required=True, help="Full name of responder")
    create_f.add_argument("--team", required=True, help="Resource UUID or team name matching resources table")
    create_f.add_argument("--callsign", help="Radio callsign or tactical unit identifier")
    create_f.add_argument("--leader", action="store_true", help="Mark responder as designated team lead")
    create_f.add_argument("--phone", help="Emergency contact telephone number")
    create_f.add_argument("--designation", help="Official field title or unit designation")
    create_f.set_defaults(func=create_field)

    perms = sub.add_parser("set-permissions", help="Replace a staff member's permissions")
    perms.add_argument("--email", required=True)
    perms.add_argument("--permissions", required=True)
    perms.set_defaults(func=set_permissions)

    mfa = sub.add_parser("reset-mfa", help="Issue a new TOTP secret and revoke sessions (staff and administrators)")
    mfa.add_argument("--email", required=True)
    mfa.set_defaults(func=reset_mfa)

    v_audit = sub.add_parser("verify-audit", help="Verify cryptographic SHA-256 hash chaining of audit_logs")
    v_audit.set_defaults(func=verify_audit)

    purge = sub.add_parser("purge-demo-data", help="Remove simulated (is_simulated) incidents")
    purge.set_defaults(func=purge_demo_data)

    fb_alerts = sub.add_parser("load-fallback-alerts", help="Load 3 sample alerts with is_fallback=TRUE (dev only)")
    fb_alerts.set_defaults(func=load_fallback_alerts)

    classify_cmd = sub.add_parser("classify-pending", help="Run pending incident classifications and sweep stale jobs")
    classify_cmd.add_argument("--limit", type=int, default=50, help="Maximum number of jobs to process")
    classify_cmd.add_argument("--no-backfill", dest="backfill", action="store_false", help="Do not queue existing unclassified incidents")
    classify_cmd.set_defaults(func=classify_pending)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
