# System & Black-Box Testing Report

System testing validates the **complete, integrated ResQ platform** (Next.js BFF + FastAPI + PostGIS) from an external user's perspective without relying on internal implementation details. It covers **Black-Box Test Cases** (equivalence partitioning, boundary value analysis, state transitions) and **Acceptance Level Test Cases** mapped to the three supported disaster scenarios (`cyclone`, `industrial_fire`, `urban_flooding`).

---

## 1. Execution Mechanisms

| Mechanism | Scope | Target Environment | Evidence |
|---|---|---|---|
| **HTTP Black-Box Smoke** | Core citizen-to-map loop over live HTTP | Local Docker / Staging | `scripts/smoke.py` |
| **End-to-End Scenario Runner** | Full `SUBMITTED → VERIFIED → DISPATCHED → RESOLVED → CLOSED` lifecycle (3 consecutive runs) | Local / Staging | `scripts/scenario_run.py` |
| **Full-Stack Integration Scenarios** | PostGIS-backed end-to-end API flows for Cyclone, Industrial Fire, Urban Flooding | CI / Local PostGIS | `backend/tests/test_scenario_dispatch_field_flow.py`, `frontend/e2e/cyclone.spec.ts`, `frontend/e2e/industrial-fire.spec.ts`, `frontend/e2e/urban-flooding.spec.ts` |
| **OpenAPI RBAC Matrix** | Every `/api/v1/*` route tested for 401/403 role & permission boundaries | CI / Local PostGIS | `backend/tests/test_rbac_matrix.py` |

---

## 2. Black-Box Test Cases (Equivalence Partitioning & Boundary Value Analysis)

| TC-ID | Feature / Endpoint | Input Partition / Boundary | Expected Outcome | Verified By |
|---|---|---|---|---|
| **BB-01** | `POST /api/v1/incidents` (Geofence) | Coordinates inside Gujarat (e.g., Porbandar `21.6417, 69.6293`) | `201 Created`, status `SUBMITTED`, district resolved | `scripts/smoke.py`, `cyclone.spec.ts` |
| **BB-02** | `POST /api/v1/incidents` (Geofence Boundary) | Coordinates outside Gujarat (e.g., Jaipur `26.9124, 75.7873`) | `422 Unprocessable Entity`, `OUTSIDE_GUJARAT` | `scripts/smoke.py`, `cyclone.spec.ts` |
| **BB-03** | `POST /api/v1/incidents` (Scenario Enum) | Valid: `cyclone`, `industrial_fire`, `urban_flooding`; Invalid: `earthquake` | Valid → `201`; Invalid → `422` validation error | `test_incidents.py` |
| **BB-04** | `POST /api/v1/incidents` (Idempotency) | Replay identical `Idempotency-Key` header | Returns original incident without creating a duplicate | `scripts/smoke.py` |
| **BB-05** | `GET /api/v1/public/incidents` (Privacy & Limit) | Unverified vs. `VERIFIED` incident; `limit=0`, `limit=1`, `limit=200`, `limit=1000`, `limit=1001` | Unverified hidden; `limit` `<1` or `>1000` → `422`; PII stripped, coords rounded to 4 decimals | `test_public_api.py`, `scripts/smoke.py` |
| **BB-06** | `POST /api/v1/auth/login` (Lockout & MFA) | 5+ consecutive wrong passwords; valid password without TOTP for DM staff | Account temporarily locked (`429`/`423`); DM login requires TOTP challenge | `test_auth.py`, `test_refresh_tokens.py` |
| **BB-07** | `POST /api/v1/dm/dispatches` (Resource Concurrency) | Concurrent allocation exceeding `available_qty` | Exactly one succeeds (`201`); over-allocation returns `409 RESOURCE_CONFLICT` | `test_resources.py`, `test_dispatch.py` |
| **BB-08** | `POST /api/v1/donations` (Payment Tamper & Replay) | Tampered HMAC signature; duplicate webhook delivery | Tampered → `400`/`401`, stays `PENDING`; replay → idempotent `200`, no double credit | `test_donations.py`, `test_razorpay_gateway.py` |
| **BB-09** | `POST /api/v1/dm/staff` (Permission Boundary) | `NORMAL_USER` or DM without `SUPERVISOR` calling `/dm/staff` | `403 PERMISSION_DENIED` / `ROLE_REQUIRED` | `test_rbac_matrix.py`, `test_dm_staff.py` |
| **BB-10** | `POST /api/v1/uploads` (File Validation) | Empty file, oversized payload, disallowed MIME type, valid JPEG/PNG | Invalid → `400`/`415`/`413`; valid → `201` with sanitized storage key | `test_uploads.py` |

---

## 3. Acceptance Level Test Cases (End-to-End User Flows)

### AT-01: Citizen Incident Reporting & Public Map Visibility
- **Preconditions:** Registered citizen account; no active incident at target coordinates.
- **Steps:**
  1. Citizen signs in and submits a `cyclone` report in Porbandar with description and coordinates.
  2. Query `GET /api/v1/public/incidents` — verify the `SUBMITTED` incident is **not** visible publicly.
  3. Dispatcher signs in with password + TOTP MFA and verifies the incident (`VERIFIED`).
  4. Query `GET /api/v1/public/incidents` — verify the incident is visible with **4-decimal coordinates** and **zero reporter PII**.
- **Status:** Automated & Passing (`scripts/smoke.py`, `frontend/e2e/cyclone.spec.ts`).

### AT-02: Full Operational Dispatch & Field Execution Lifecycle
- **Preconditions:** Verified incident; `AVAILABLE` field team resource assigned to an agency.
- **Steps:**
  1. Dispatcher inspects advisory AI triage recommendations (`triage_results`) — AI never auto-dispatches.
  2. Dispatcher creates dispatch order (`REQUESTED`) for the field team.
  3. Field responder acknowledges (`ACKNOWLEDGED`), transitions `EN_ROUTE` → `ON_SCENE` → `COMPLETED`.
  4. Dispatcher resolves (`RESOLVED`) and closes (`CLOSED`) the incident.
  5. Citizen timeline reflects `SUBMITTED → VERIFIED → DISPATCHED → RESOLVED → CLOSED`.
  6. Hash-chained `audit_logs` passes `python -m app.cli verify-audit`.
- **Status:** Automated & Passing (`scripts/scenario_run.py`, `backend/tests/test_scenario_dispatch_field_flow.py`).

### AT-03: Two-Way Citizen–Dispatcher Information Request
- **Preconditions:** Submitted incident needing clarification.
- **Steps:**
  1. Dispatcher requests additional information (`NEEDS_INFO`).
  2. Citizen views the dispatcher's question on their dashboard and submits a reply.
  3. Incident returns to verification queue; backend refusals display inline without losing form state.
- **Status:** Automated & Passing (`frontend/e2e/citizen-information-reply.spec.ts`).

### AT-04: Donation Checkout, Receipt & Failure Handling
- **Preconditions:** Active donation campaign.
- **Steps:**
  1. Donor initiates contribution; confirmed payment generates receipt number and printable view.
  2. Cancelled, declined, or expired payments transition cleanly to `FAILED` with donor-friendly reasons.
- **Status:** Automated & Passing (`frontend/e2e/donation-receipts.spec.ts`, `backend/tests/test_donation_endings.py`).
