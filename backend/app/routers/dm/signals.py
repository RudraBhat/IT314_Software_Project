"""Raw signal queue, clustering merge/ignore, and promotion to incidents."""

import itertools
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app import audit, db
from app.auth import DMUser, Principal, _deny
from app.common import Rationale, Scenario, next_incident_ref, scenario_db
from app.errors import ApiError, conflict, not_found
from app.geo import district_for, is_in_gujarat
from app.services.signal_matching import find_related_signals

router = APIRouter()

SUPPORTED = ("CYCLONE", "INDUSTRIAL_FIRE", "URBAN_FLOODING")
INGEST_SYSTEM_EMAIL = "ingest-system@drch.gov.in"


def _publisher_or_supervisor(request: Request, principal: DMUser) -> Principal:
    if not (principal.has("PUBLISHER") or principal.has("SUPERVISOR")):
        raise _deny(
            principal,
            request,
            "PERMISSION_REQUIRED",
            "The publisher or supervisor permission is required",
            needed="PUBLISHER|SUPERVISOR",
        )
    return principal


Promoter = Annotated[Principal, Depends(_publisher_or_supervisor)]


@router.get("/signals")
def list_signals(
    principal: DMUser,
    status: Literal["PENDING", "PROMOTED", "MERGED", "DISMISSED"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    with db.read_only() as conn:
        return conn.execute(
            """
            SELECT signal_id, source, content_text, language, ai_label, ai_confidence::float AS ai_confidence,
                   ai_details, status, promoted_incident_id, merged_into_signal_id,
                   latitude::float AS latitude, longitude::float AS longitude, location_text,
                   location_precision, source_created_at,
                   COALESCE(raw_payload->>'source_url', raw_payload->>'link') AS source_url,
                   is_simulated, created_at
            FROM source_signals
            WHERE (%(status)s::text IS NULL OR status = %(status)s)
            ORDER BY created_at DESC LIMIT %(limit)s
            """,
            {"status": status, "limit": limit},
        ).fetchall()


@router.get("/signals/related")
def related_signals(
    principal: DMUser,
    signal_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    radius_m: Annotated[int | None, Query(ge=200, le=50000)] = None,
    window_hours: Annotated[int | None, Query(ge=1, le=168)] = None,
    include_approximate: bool = False,
    min_score: Annotated[float, Query(ge=0, le=100)] = 0.0,
):
    """Advisory, read-only cluster and pair suggestions across pending signals."""
    with db.transaction() as conn:
        return find_related_signals(
            conn,
            signal_id=signal_id,
            limit=limit,
            radius_m=radius_m,
            window_hours=window_hours,
            include_approximate=include_approximate,
            min_score=min_score,
        )


class PromoteRequest(BaseModel):
    scenario: Scenario | None = Field(default=None, description="Required when the AI label is not a supported scenario")


@router.post("/signals/{signal_id}/promote", status_code=201)
def promote_signal(signal_id: uuid.UUID, principal: Promoter, body: PromoteRequest | None = None):
    with db.transaction() as conn:
        sig = conn.execute("SELECT * FROM source_signals WHERE signal_id = %s FOR UPDATE", (signal_id,)).fetchone()
        if sig is None:
            raise not_found("Signal")
        if sig["status"] != "PENDING":
            raise conflict("SIGNAL_NOT_PENDING", f"Signal is already {sig['status']}")
        scenario = scenario_db(body.scenario) if body and body.scenario else (sig["ai_label"] or "").upper()
        if scenario not in SUPPORTED:
            raise ApiError(422, "UNSUPPORTED_SCENARIO", "Choose cyclone, industrial_fire or urban_flooding to promote")
        lat, lon = sig["latitude"], sig["longitude"]
        if lat is None or lon is None:
            raise ApiError(422, "NO_LOCATION", "The signal has no coordinates; it cannot become an incident")
        if not is_in_gujarat(float(lat), float(lon)):
            raise ApiError(422, "OUTSIDE_GUJARAT", "The signal location is outside Gujarat")
        system_user = conn.execute("SELECT user_id FROM users WHERE email = %s::citext", (INGEST_SYSTEM_EMAIL,)).fetchone()
        if system_user is None:
            raise ApiError(503, "CONFIG_ERROR", "The ingestion system account is missing; run the reference seed")
        ref = next_incident_ref(conn)
        incident = conn.execute(
            """
            INSERT INTO incidents (incident_ref, reporter_id, scenario, description, location_source, latitude,
                                   longitude, address_text, district, source, source_ref, is_simulated)
            VALUES (%s, %s, %s::scenario_type, %s, 'MANUAL', %s, %s, %s, %s, %s, %s, %s)
            RETURNING incident_id, incident_ref, status
            """,
            (
                ref,
                system_user["user_id"],
                scenario,
                sig["content_text"][:2000],
                lat,
                lon,
                sig["location_text"],
                district_for(float(lat), float(lon)),
                sig["source"],
                sig["source_uid"],
                sig["is_simulated"],
            ),
        ).fetchone()
        conn.execute(
            "INSERT INTO incident_status_history (incident_id, from_status, to_status, changed_by, reason) "
            "VALUES (%s, NULL, 'SUBMITTED', %s, %s)",
            (incident["incident_id"], principal.user_id, f"Promoted from {sig['source']} signal"),
        )
        conn.execute(
            "UPDATE source_signals SET status = 'PROMOTED', promoted_incident_id = %s, updated_at = now() WHERE signal_id = %s",
            (incident["incident_id"], signal_id),
        )
        audit.record(
            conn,
            actor=principal,
            action="SIGNAL_PROMOTED",
            entity_type="signal",
            entity_id=signal_id,
            rationale=f"Promoted to {incident['incident_ref']}",
            ip=principal.ip,
        )
    return {
        "signal_id": signal_id,
        "status": "PROMOTED",
        "incident_ref": incident["incident_ref"],
        "incident_status": incident["status"],
    }


class ClusterMergeRequest(BaseModel):
    signal_ids: list[uuid.UUID] = Field(min_length=1, max_length=25)
    primary_signal_id: uuid.UUID | None = None
    target_incident_id: uuid.UUID | None = None
    scenario: Scenario | None = None
    rationale: str = Rationale


@router.post("/signals/clusters/merge", status_code=201)
def merge_signal_cluster(body: ClusterMergeRequest, principal: Promoter):
    """Merge multiple pending alarms into one new SUBMITTED incident, or into an existing open incident."""
    unique_ids = list(dict.fromkeys(body.signal_ids))
    if body.target_incident_id is None and len(unique_ids) < 2:
        raise ApiError(422, "VALIDATION_FAILED", "Select at least 2 signals to merge into a new incident")

    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM source_signals WHERE signal_id = ANY(%s) ORDER BY signal_id FOR UPDATE",
            (unique_ids,),
        ).fetchall()
        by_id = {r["signal_id"]: r for r in rows}
        if len(by_id) != len(unique_ids):
            raise not_found("Signal")

        for sid in unique_ids:
            if by_id[sid]["status"] != "PENDING":
                raise conflict("SIGNAL_NOT_PENDING", f"Signal {sid} is already {by_id[sid]['status']}")

        ordered = [by_id[sid] for sid in unique_ids]
        combined_needs = sorted({
            str(tag)
            for s in ordered
            for tag in (((s.get("ai_details") or {}).get("needs") or {}).get("tags") or [])
        })
        summary_lines = [
            f"[{s['source']}] {(s['location_text'] or '').strip()} - {s['content_text'][:180]}".strip()
            for s in ordered
        ]

        if body.target_incident_id is not None:
            inc = conn.execute(
                "SELECT incident_id, incident_ref, status, canonical_incident_id FROM incidents WHERE incident_id = %s FOR UPDATE",
                (body.target_incident_id,),
            ).fetchone()
            if inc is None:
                raise not_found("Incident")
            if inc["status"] in ("CLOSED", "REJECTED") or inc["canonical_incident_id"] is not None:
                raise conflict("INVALID_INCIDENT", "Target incident cannot receive merged signals")

            conn.execute(
                """
                UPDATE source_signals
                SET status = 'MERGED', promoted_incident_id = %s, updated_at = now()
                WHERE signal_id = ANY(%s)
                """,
                (inc["incident_id"], unique_ids),
            )
            note_body = (
                f"Merged {len(ordered)} follow-up signal(s) ({body.rationale}): "
                + " | ".join(summary_lines)
            )[:1000]
            conn.execute(
                "INSERT INTO incident_notes (incident_id, author_id, body) VALUES (%s, %s, %s)",
                (inc["incident_id"], principal.user_id, note_body),
            )
            audit.record(
                conn,
                actor=principal,
                action="SIGNALS_MERGED",
                entity_type="incident",
                entity_id=inc["incident_id"],
                rationale=body.rationale,
                after={"merged_signal_ids": [str(sid) for sid in unique_ids], "help_needs": combined_needs},
                ip=principal.ip,
            )
            return {
                "incident_id": inc["incident_id"],
                "incident_ref": inc["incident_ref"],
                "incident_status": inc["status"],
                "merged_count": len(unique_ids),
                "merged_into_existing": True,
            }

        if body.primary_signal_id is not None:
            if body.primary_signal_id not in by_id:
                raise ApiError(422, "VALIDATION_FAILED", "primary_signal_id must be one of signal_ids")
            primary = by_id[body.primary_signal_id]
        else:
            primary = next(
                (s for s in ordered if s["latitude"] is not None and s["longitude"] is not None and s.get("location_precision") == "EXACT"),
                next((s for s in ordered if s["latitude"] is not None and s["longitude"] is not None), ordered[0]),
            )

        lat, lon = primary["latitude"], primary["longitude"]
        if lat is None or lon is None:
            raise ApiError(422, "NO_LOCATION", "Primary signal has no coordinates; choose a located primary signal")
        if not is_in_gujarat(float(lat), float(lon)):
            raise ApiError(422, "OUTSIDE_GUJARAT", "Primary signal location is outside Gujarat")

        inferred_label = next(
            ((s["ai_label"] or "").upper() for s in ordered if (s["ai_label"] or "").upper() in SUPPORTED),
            "",
        )
        scenario = scenario_db(body.scenario) if body.scenario else inferred_label
        if scenario not in SUPPORTED:
            raise ApiError(422, "UNSUPPORTED_SCENARIO", "Choose cyclone, industrial_fire or urban_flooding to merge")

        system_user = conn.execute("SELECT user_id FROM users WHERE email = %s::citext", (INGEST_SYSTEM_EMAIL,)).fetchone()
        if system_user is None:
            raise ApiError(503, "CONFIG_ERROR", "The ingestion system account is missing; run the reference seed")

        others = [s for s in ordered if s["signal_id"] != primary["signal_id"]]
        merged_description = (
            f"{primary['content_text']}\n\n"
            f"[Merged {len(others)} related alert(s)]: "
            + " | ".join(s["content_text"][:200] for s in others)
        )[:2000]
        details_payload = json.dumps({
            "merged_signal_count": len(ordered),
            "merged_signal_ids": [str(s["signal_id"]) for s in ordered],
            "help_needs": combined_needs,
        })

        ref = next_incident_ref(conn)
        incident = conn.execute(
            """
            INSERT INTO incidents (incident_ref, reporter_id, scenario, description, location_source, latitude,
                                   longitude, address_text, district, source, source_ref, is_simulated, details)
            VALUES (%s, %s, %s::scenario_type, %s, 'MANUAL', %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING incident_id, incident_ref, status
            """,
            (
                ref,
                system_user["user_id"],
                scenario,
                merged_description,
                lat,
                lon,
                primary["location_text"],
                district_for(float(lat), float(lon)),
                primary["source"],
                primary["source_uid"],
                any(bool(s["is_simulated"]) for s in ordered),
                details_payload,
            ),
        ).fetchone()

        conn.execute(
            "INSERT INTO incident_status_history (incident_id, from_status, to_status, changed_by, reason) "
            "VALUES (%s, NULL, 'SUBMITTED', %s, %s)",
            (incident["incident_id"], principal.user_id, f"Merged {len(ordered)} related signals: {body.rationale}"[:500]),
        )
        note_body = (
            f"Created from {len(ordered)} clustered alerts ({body.rationale}): " + " | ".join(summary_lines)
        )[:1000]
        conn.execute(
            "INSERT INTO incident_notes (incident_id, author_id, body) VALUES (%s, %s, %s)",
            (incident["incident_id"], principal.user_id, note_body),
        )

        conn.execute(
            "UPDATE source_signals SET status = 'PROMOTED', promoted_incident_id = %s, updated_at = now() WHERE signal_id = %s",
            (incident["incident_id"], primary["signal_id"]),
        )
        other_ids = [s["signal_id"] for s in others]
        if other_ids:
            conn.execute(
                """
                UPDATE source_signals
                SET status = 'MERGED', promoted_incident_id = %s, merged_into_signal_id = %s, updated_at = now()
                WHERE signal_id = ANY(%s)
                """,
                (incident["incident_id"], primary["signal_id"], other_ids),
            )

        audit.record(
            conn,
            actor=principal,
            action="SIGNALS_MERGED",
            entity_type="incident",
            entity_id=incident["incident_id"],
            rationale=body.rationale,
            after={
                "primary_signal_id": str(primary["signal_id"]),
                "merged_signal_ids": [str(sid) for sid in other_ids],
                "help_needs": combined_needs,
            },
            ip=principal.ip,
        )

    return {
        "incident_id": incident["incident_id"],
        "incident_ref": incident["incident_ref"],
        "incident_status": incident["status"],
        "primary_signal_id": primary["signal_id"],
        "merged_count": len(ordered),
        "merged_into_existing": False,
    }


class ClusterIgnoreRequest(BaseModel):
    signal_ids: list[uuid.UUID] = Field(min_length=2, max_length=25)
    rationale: str = Rationale


@router.post("/signals/clusters/ignore")
def ignore_signal_cluster(body: ClusterIgnoreRequest, principal: DMUser):
    """Persistently ignore false-positive pair/cluster suggestions so they stop reappearing."""
    unique_ids = sorted(set(body.signal_ids))
    if len(unique_ids) < 2:
        raise ApiError(422, "VALIDATION_FAILED", "At least 2 distinct signals are required")

    with db.transaction() as conn:
        found = conn.execute(
            "SELECT signal_id FROM source_signals WHERE signal_id = ANY(%s)",
            (unique_ids,),
        ).fetchall()
        if len(found) != len(unique_ids):
            raise not_found("Signal")

        pairs_ignored = 0
        for a_id, b_id in itertools.combinations(unique_ids, 2):
            conn.execute(
                """
                INSERT INTO signal_cluster_ignores (signal_a_id, signal_b_id, ignored_by, rationale)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (signal_a_id, signal_b_id)
                DO UPDATE SET ignored_by = EXCLUDED.ignored_by, rationale = EXCLUDED.rationale, created_at = now()
                """,
                (a_id, b_id, principal.user_id, body.rationale),
            )
            pairs_ignored += 1

        audit.record(
            conn,
            actor=principal,
            action="SIGNAL_CLUSTER_IGNORED",
            entity_type="signal",
            entity_id=unique_ids[0],
            rationale=body.rationale,
            after={"signal_ids": [str(sid) for sid in unique_ids], "pairs_ignored": pairs_ignored},
            ip=principal.ip,
        )

    return {"ignored_pairs": pairs_ignored, "signal_ids": unique_ids}


class DeleteSignalRequest(BaseModel):
    rationale: str = Rationale


@router.delete("/signals/{signal_id}")
def delete_social_signal(signal_id: uuid.UUID, body: DeleteSignalRequest, principal: DMUser, request: Request):
    """Manually remove an unpromoted public social/news signal and record the action."""
    if not principal.has("SUPERVISOR"):
        raise _deny(
            principal,
            request,
            "PERMISSION_REQUIRED",
            "The supervisor permission is required to delete an ingested signal",
            needed="SUPERVISOR",
        )
    with db.transaction() as conn:
        signal = conn.execute(
            "SELECT source, source_uid, status FROM source_signals WHERE signal_id = %s FOR UPDATE",
            (signal_id,),
        ).fetchone()
        if signal is None:
            raise not_found("Signal")
        if signal["source"] not in {"BLUESKY", "GNEWS"}:
            raise ApiError(422, "SOURCE_NOT_DELETABLE", "Only public social/news signals can be removed here")
        if signal["status"] == "PROMOTED":
            raise conflict("SIGNAL_ALREADY_PROMOTED", "The signal is part of an incident and cannot be removed here")
        conn.execute(
            """
            INSERT INTO deleted_social_signal_ids (source, source_uid, deleted_by)
            VALUES (%s, %s, %s)
            ON CONFLICT (source, source_uid) DO UPDATE SET deleted_at = now(), deleted_by = EXCLUDED.deleted_by
            """,
            (signal["source"], signal["source_uid"], principal.user_id),
        )
        audit.record(
            conn,
            actor=principal,
            action="SOCIAL_SIGNAL_DELETED",
            entity_type="signal",
            entity_id=signal_id,
            rationale=body.rationale,
            ip=principal.ip,
        )
        conn.execute("DELETE FROM source_signals WHERE signal_id = %s", (signal_id,))
    return {"signal_id": signal_id, "deleted": True}


class DismissRequest(BaseModel):
    rationale: str = Rationale


@router.post("/signals/{signal_id}/dismiss")
def dismiss_signal(signal_id: uuid.UUID, body: DismissRequest, principal: Promoter):
    with db.transaction() as conn:
        sig = conn.execute("SELECT status FROM source_signals WHERE signal_id = %s FOR UPDATE", (signal_id,)).fetchone()
        if sig is None:
            raise not_found("Signal")
        if sig["status"] != "PENDING":
            raise conflict("SIGNAL_NOT_PENDING", f"Signal is already {sig['status']}")
        conn.execute(
            "UPDATE source_signals SET status = 'DISMISSED', dismiss_rationale = %s, updated_at = now() WHERE signal_id = %s",
            (body.rationale, signal_id),
        )
        audit.record(
            conn,
            actor=principal,
            action="SIGNAL_DISMISSED",
            entity_type="signal",
            entity_id=signal_id,
            rationale=body.rationale,
            ip=principal.ip,
        )
    return {"signal_id": signal_id, "status": "DISMISSED"}
