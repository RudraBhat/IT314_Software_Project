"""Public read-only endpoints - no authentication.

Contract: docs/architecture/api_contracts.md section 1. Owner: Nisarg (S1-07); consumed by the public map (S1-09).

Privacy rules enforced in SQL:
  * only VERIFIED / DISPATCHED / RESOLVED incidents that a DM officer verified;
  * duplicate child incidents are hidden;
  * no reporter identity, no free text, no internal notes;
  * coordinates rounded to 4 decimal places (about 11 m);
  * simulated rows (is_simulated) are hidden unless APP_ENV=development.

There is deliberately NO demo fallback: if the database fails the global error
handler answers 503 and the client shows an error state.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from psycopg import sql
from pydantic import BaseModel

from app import db
from app.common import Scenario, scenario_db
from app.config import get_settings
from app.errors import ApiError

router = APIRouter(prefix="/api/v1/public", tags=["public"])


class PublicIncident(BaseModel):
    reference: str
    scenario: str  # cyclone | industrial_fire | urban_flooding
    district: str | None
    status: str  # VERIFIED | DISPATCHED | RESOLVED
    verified_priority: str | None  # CRITICAL | HIGH | MEDIUM | LOW
    verified_at: datetime | None
    latitude: float
    longitude: float
    is_simulated: bool = False


class PublicCampaign(BaseModel):
    campaign_id: str
    title: str
    purpose: str
    scenario: str | None
    target_amount: float | None
    currency: str
    status: str


class PublicAlert(BaseModel):
    alert_id: str
    source: str
    event_type: str
    severity: str
    urgency: str | None = None
    certainty: str | None = None
    language: str | None = None
    area_text: str | None
    latitude: float | None = None
    longitude: float | None = None
    is_fallback: bool
    effective_at: datetime | None
    expires_at: datetime | None


_INCIDENT_SELECT = """
    SELECT i.incident_ref AS reference,
           lower(i.scenario::text) AS scenario,
           i.district,
           i.status::text AS status,
           i.verified_priority::text AS verified_priority,
           i.verified_at,
           ROUND(i.latitude::numeric, 4)::float AS latitude,
           ROUND(i.longitude::numeric, 4)::float AS longitude,
           i.is_simulated
    FROM incidents i
    WHERE i.status IN ('VERIFIED', 'DISPATCHED', 'RESOLVED')
      AND i.verified_by IS NOT NULL
      AND i.latitude IS NOT NULL AND i.longitude IS NOT NULL
      AND (i.canonical_incident_id IS NULL OR i.canonical_incident_id = i.incident_id)
"""


def _parse_bbox(raw: str) -> tuple[float, float, float, float]:
    try:
        min_lon, min_lat, max_lon, max_lat = (float(p) for p in raw.split(","))
    except ValueError:
        raise ApiError(422, "VALIDATION_FAILED", "bbox must be min_lon,min_lat,max_lon,max_lat") from None
    if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
        raise ApiError(422, "VALIDATION_FAILED", "bbox coordinates are out of range or inverted")
    return min_lon, min_lat, max_lon, max_lat


def build_public_incident_query(
    district: str | None = None,
    scenario: Scenario | None = None,
    bbox: str | None = None,
    limit: int = 200,
) -> tuple[sql.Composed, dict]:
    """The exact public-map query and parameters (also used by scripts/explain_queries.py)."""
    clauses: list[sql.Composable] = [sql.SQL(_INCIDENT_SELECT)]
    params: dict = {}
    if get_settings().app_env != "development":
        clauses.append(sql.SQL(" AND i.is_simulated = FALSE"))
    if district:
        clauses.append(sql.SQL(" AND lower(i.district) = lower(%(district)s)"))
        params["district"] = district.strip()
    if scenario:
        clauses.append(sql.SQL(" AND i.scenario = %(scenario)s::scenario_type"))
        params["scenario"] = scenario_db(scenario)
    if bbox:
        min_lon, min_lat, max_lon, max_lat = _parse_bbox(bbox)
        clauses.append(
            sql.SQL(" AND i.geom && ST_MakeEnvelope(%(x1)s, %(y1)s, %(x2)s, %(y2)s, 4326)::geography")
        )
        params.update(x1=min_lon, y1=min_lat, x2=max_lon, y2=max_lat)
    clauses.append(sql.SQL(" ORDER BY i.verified_at DESC NULLS LAST LIMIT %(limit)s"))
    params["limit"] = limit
    return sql.Composed(clauses), params


@router.get("/incidents", response_model=list[PublicIncident], summary="Verified incidents for the public map")
def list_public_incidents(
    district: Annotated[str | None, Query(max_length=100)] = None,
    scenario: Scenario | None = None,
    bbox: Annotated[str | None, Query(description="min_lon,min_lat,max_lon,max_lat")] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="Max incidents to return")] = 200,
):
    query, params = build_public_incident_query(district, scenario, bbox, limit=limit)
    with db.read_only() as conn:
        return conn.execute(query, params).fetchall()


@router.get("/campaigns", response_model=list[PublicCampaign], summary="Active donation campaigns")
def list_public_campaigns():
    with db.read_only() as conn:
        rows = conn.execute(
            """
            SELECT campaign_id::text AS campaign_id, title, purpose, lower(scenario::text) AS scenario,
                   target_amount::float AS target_amount, currency::text AS currency, status::text AS status
            FROM donation_campaigns WHERE status = 'ACTIVE' ORDER BY created_at DESC
            """
        ).fetchall()
    return rows


class PublicShelter(BaseModel):
    id: str
    name: str
    type: str  # SHELTER | RELIEF_CAMP | MEDICAL_POST
    lat: float
    lon: float
    address: str
    district: str | None
    total_capacity: int | None
    current_occupancy: int | None
    available_beds: int | None
    contact_number: str | None
    status: str  # OPERATIONAL | FULL
    notes: str | None
    is_simulated: bool = False


@router.get("/shelters", response_model=list[PublicShelter], summary="Open relief shelters and medical posts")
def list_public_shelters():
    """Shelters that are open or full; closed ones are hidden. Coordinates are rounded to 4 decimals."""
    with db.read_only() as conn:
        rows = conn.execute(
            """
            SELECT shelter_id::text AS id, name, type, round(latitude::numeric, 4)::float AS lat,
                   round(longitude::numeric, 4)::float AS lon, address_text AS address, district,
                   total_capacity, current_occupancy,
                   CASE WHEN total_capacity IS NULL OR current_occupancy IS NULL THEN NULL
                        ELSE GREATEST(total_capacity - current_occupancy, 0) END AS available_beds,
                   contact_number, status, notes, is_simulated
            FROM shelters WHERE status <> 'CLOSED' ORDER BY name LIMIT 500
            """
        ).fetchall()
    return rows


@router.get("/alerts", response_model=list[PublicAlert], summary="Active early warnings and external alerts")
def list_public_alerts():
    with db.read_only() as conn:
        rows = conn.execute(
            """
            SELECT alert_id::text AS alert_id, source, event_type, severity, urgency, certainty, language,
                   area_text, ROUND(latitude::numeric, 4)::float AS latitude, ROUND(longitude::numeric, 4)::float AS longitude,
                   is_fallback, effective_at, expires_at
            FROM external_alerts
            WHERE source IN ('SACHET', 'GDACS', 'IMD')
              AND (expires_at IS NULL OR expires_at > now())
            ORDER BY effective_at DESC NULLS LAST LIMIT 200
            """
        ).fetchall()
    return rows


class PublicSafetyContent(BaseModel):
    content_id: str
    scenario: str
    title: str
    body: str
    source: str | None
    version: int
    published_at: datetime | None


class PublicUpdate(BaseModel):
    update_id: str
    scenario: str
    title: str
    body: str
    area_label: str | None
    published_at: datetime | None


@router.get(
    "/safety-content",
    response_model=list[PublicSafetyContent],
    summary="Approved safety guidance published by dispatchers (NU-FR-08)",
)
def list_public_safety_content(scenario: Scenario | None = None):
    """Only PUBLISHED guidance (approved by a publisher); drafts, approvals and superseded versions stay internal.
    Author and approver names are never returned."""
    query = (
        "SELECT content_id::text AS content_id, lower(scenario::text) AS scenario, title, body, source, version, "
        "published_at FROM safety_content WHERE status = 'PUBLISHED'"
    )
    params: dict = {}
    if scenario:
        query += " AND scenario = %(scenario)s::scenario_type"
        params["scenario"] = scenario_db(scenario)
    query += " ORDER BY scenario, title LIMIT 200"
    with db.read_only() as conn:
        return conn.execute(query, params).fetchall()


@router.get(
    "/updates",
    response_model=list[PublicUpdate],
    summary="Verified public updates published by dispatchers",
)
def list_public_updates(scenario: Scenario | None = None):
    """Only PUBLISHED broadcast updates. No incident link, author or internal notes."""
    query = (
        "SELECT update_id::text AS update_id, lower(scenario::text) AS scenario, title, body, area_label, "
        "published_at FROM public_updates WHERE status = 'PUBLISHED'"
    )
    params: dict = {}
    if scenario:
        query += " AND scenario = %(scenario)s::scenario_type"
        params["scenario"] = scenario_db(scenario)
    query += " ORDER BY published_at DESC NULLS LAST LIMIT 50"
    with db.read_only() as conn:
        return conn.execute(query, params).fetchall()
