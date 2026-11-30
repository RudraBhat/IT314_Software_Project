# ResQ Backend Mutation Testing Report

This document reports the mutation testing methodology, control experiments, baseline and final mutation scores, and survivor analysis conducted for the ResQ Disaster Response Coordination Hub (FastAPI + Neon PostgreSQL / PostGIS).

Related Issue: [#210](https://github.com/Siddhcreator-1706/IT314_Software_Project/issues/210)  
Discovered Defect: [#214](https://github.com/Siddhcreator-1706/IT314_Software_Project/issues/214)

---

## 1. Executive Summary

Traditional code coverage (line and branch) measures which lines of code execute during test suites, but cannot verify whether the assertions would fail if business logic, security guards, or state transitions were corrupted. Mutation testing systematically inserts small faults ("mutants") into the code base to determine whether existing tests detect and kill those faults.

Mutation testing was executed across 15 business-critical backend modules using `mutmut` 3.8.1 over a total of **3,787 mutants**:
- **Baseline Mutation Score**: **64.2%** (2,430 killed, 1,278 survived, 79 un-tested mutants).
- **Intermediate Mutation Score**: **75.0%** (after initial targeted test additions).
- **Final Mutation Score**: **84.7%** (**3,205 killed**, 1 timeout, **581 survived**).
- **Overall Suite Verification**: 1,294 passed tests in the mutation container, 81% combined line and branch coverage.

---

## 2. Scope & Target Modules

The mutation scope was targeted at security-critical, financial, state machine, and algorithmic coordination services (`backend/setup.cfg`):

| Category | Modules | Rationale |
|---|---|---|
| **Security & Auth** | `app/security.py`, `app/ratelimit.py`, `app/services/sessions.py` | Token parsing, clock skew, password hashing, and token revocation. |
| **Financial & Donations**| `app/payments/base.py`, `app/payments/__init__.py`, `app/payments/razorpay_gateway.py`, `app/payments/mock_gateway.py`, `app/services/donation_endings.py` | Webhook verification, signature validation, payment reconciliation, and automated campaign closure. |
| **State Machines & Ops**| `app/services/dispatch.py`, `app/services/incidents.py`, `app/services/resources.py` | Incident lifecycle transitions, concurrency row locking (`FOR UPDATE`), resource reservation guards, and dispatch states. |
| **Ingestion & Data Flow**| `app/uploads.py`, `app/services/signal_matching.py`, `app/services/duplicate_similarity.py`, `app/services/csv_export.py` | Magic byte MIME validation, metadata stripping, geospatial candidate matching, text similarity, and sanitized CSV generation. |

---

## 3. Environment & Methodology

### 3.1 Test Infrastructure
- **Container**: `resq_mutation` (`python:3.12-slim` running on Docker Desktop, Linux kernel 6.6).
- **Database**: `drch_test_db` (`postgis/postgis:16-3.4` on internal network `resq_testnet`, mapped to port 55432).
- **Runner**: `scripts/mutation_test.sh` running `mutmut run` with `mutmut export-cicd-stats`.
- Two external tests (`tests/test_ops_scripts.py::test_backups_are_ignored_by_git` and `tests/test_security_review.py::test_every_bff_proxy_rejects_cross_site_writes`) were deselected during mutation runs as they inspect repository paths outside `backend/`.

### 3.2 Methodological Discovery: Parallel Database Isolation
In an initial trial, parallel mutation workers shared a single PostGIS database. This produced an inflated baseline score of 78.8%. An unmutated parallel control run revealed **2 to 12 false test failures per run** caused by concurrent table mutations and cross-test interference, which mutmut incorrectly counted as killed mutants.

**Solution (`TEST_DB_CLONE=1`)**:
We introduced per-session database cloning in `backend/tests/conftest.py`:
- A template database is prepared and seeded once.
- Each worker process acquires an exclusive file lock (`fcntl.flock`) on a slot ID and creates an isolated copy of the template database (`CREATE DATABASE ... TEMPLATE ...`).
- A slot's copy is dropped and re-created at the start of the next session that claims the same slot. Nothing drops it when a session ends, so after a run the `<name>_slotN_test` databases stay on the server until you drop them or run again.

**Control Verification**:
- An unmutated control of **12 parallel runs (12,972 total test executions)** executed with **0 failures**, confirming that mutant kills are strictly attributable to test assertions and not concurrency noise.

### 3.3 Discovered Defect: Token Clock Skew Tolerance (Issue #214)
During control runs on the expanded test suite, intermittent `401 NOT_AUTHENTICATED` errors were observed in Docker Desktop. Investigation revealed that the Docker Desktop Linux VM system clock stepped backwards by up to 1.6 seconds within a 100-second window.

Because `decode_token` in `backend/app/security.py` enforced strict `iat` checking without clock tolerance, freshly minted tokens verified milliseconds later on a stepped-back clock were rejected by PyJWT.

- **Resolution (commit `4b07a57`, Fixes #214)**: Added `_CLOCK_SKEW_SECONDS = 5` tolerance leeway to `decode_token`.
- **Regression Tests**: Added unit tests in `backend/tests/test_token_clock_skew.py` proving tolerance for $\le 5$s skew while maintaining strict rejection of expired or future tokens beyond 5s.

---

## 4. Mutation Score Results by Module

The table below contrasts the baseline mutation score (prior to adding mutation-targeted tests) with the final mutation score:

| Module | Total Mutants | Baseline Score (%) | Final Score (%) | Absolute Gain (%) | Final Status (Killed / Survived / Timeout) |
|---|:---:|:---:|:---:|:---:|:---:|
| `app/ratelimit.py` | 58 | 13.8% | **86.2%** | +72.4% | 50 / 8 / 0 |
| `app/services/dispatch.py` | 929 | 53.0% | **77.0%** | +24.0% | 715 / 214 / 0 |
| `app/payments/__init__.py` | 30 | 53.3% | **90.0%** | +36.7% | 27 / 3 / 0 |
| `app/services/resources.py` | 249 | 54.2% | **92.0%** | +37.8% | 229 / 20 / 0 |
| `app/services/csv_export.py` | 75 | 57.3% | **86.7%** | +29.4% | 65 / 10 / 0 |
| `app/services/donation_endings.py` | 85 | 60.0% | **98.8%** | +38.8% | 84 / 1 / 0 |
| `app/payments/razorpay_gateway.py` | 158 | 62.7% | **83.5%** | +20.8% | 132 / 26 / 0 |
| `app/services/incidents.py` | 232 | 66.8% | **68.1%** | +1.3% | 158 / 74 / 0 |
| `app/security.py` | 118 | 66.9% | **78.0%** | +11.1% | 92 / 26 / 0 |
| `app/services/signal_matching.py` | 696 | 68.4% | **85.3%** | +16.9% | 594 / 102 / 0 |
| `app/services/duplicate_similarity.py` | 217 | 68.7% | **97.7%** | +29.0% | 212 / 5 / 0 |
| `app/payments/mock_gateway.py` | 107 | 70.1% | **86.9%** | +16.8% | 93 / 14 / 0 |
| `app/uploads.py` | 470 | 74.0% | **90.9%** | +16.9% | 427 / 43 / 0 |
| `app/services/sessions.py` | 275 | 83.6% | **89.8%** | +6.2% | 247 / 28 / 0 |
| `app/payments/base.py` | 88 | 84.1% | **92.0%** | +7.9% | 81 / 7 / 0 |
| **Total / Overall** | **3,787** | **64.2%** | **84.7%** | **+20.5%** | **3,205 / 581 / 1** |

---

## 5. Analysis of Surviving Mutants (581 Survivors)

An in-depth review of the remaining 581 surviving mutants categorizes them into three distinct types:

### 5.1 Equivalent Mutants (Semantically Identical)
- **SQL Keywords**: `mutmut` replaces uppercase SQL keywords with lowercase (e.g., `SELECT * ... FOR UPDATE` $\rightarrow$ `select * ... for update`). In PostgreSQL, unquoted keywords and identifiers are case-insensitive.
- **String Encoding Formats**: Mutations such as `.encode("utf-8")` $\rightarrow$ `.encode("UTF-8")` yield byte-for-byte identical results in Python.
- **Default Argument Fallbacks**: In `security.generate_secure_token(nbytes=32)`, replacing `secrets.token_urlsafe(nbytes)` with `secrets.token_urlsafe(None)` defaults internally to 32 bytes in Python 3.12, maintaining identical entropy.

### 5.2 Non-Contractual Human Error Messages
- Multiple survivors in `uploads.py`, `resources.py`, `dispatch.py`, and `incidents.py` alter the human-readable error descriptions:
  - e.g., `raise not_found("Incident")` $\rightarrow$ `raise not_found("XXIncidentXX")` or `raise not_found(None)`.
  - The API contract specifies HTTP status codes (`404 NOT_FOUND`, `409 VERSION_CONFLICT`, `422 VALIDATION_FAILED`) and machine-readable error codes (`NOT_FOUND`, `VERSION_CONFLICT`), which existing tests assert strictly. Asserting fragile English prose strings would create brittle tests without adding functional safety.

### 5.3 Module Vulnerability: `app/services/incidents.py` (68.1%)
`incidents.py` is the weakest module in the final run (74 survivors out of 232 mutants). Detailed inspection showed:
1. **Error Detail Payload Variations**: Mutants in `check_version` altered dictionary keys such as `{"current_version": row["version"]}` $\rightarrow$ `{"XXcurrent_versionXX": ...}`.
2. **Reopen Status Fallbacks**: In `reopen_target(previous or "", ...)`, mutations substituting default string `"XXXX"` do not alter behavior because `"XXXX"` is not present in `_REOPEN_AS` and falls back identically to `"SUBMITTED"`.
3. **Internal Helpers vs End-to-End Handlers**: Direct state transitions are checked thoroughly in API route integration tests, but internal service helper mutants that don't bubble up unique HTTP deviations survived.

---

## 6. Test Suite Additions Summary

The following test suites were added or expanded to raise the mutation score from 64.2% to 84.7%:
- `backend/tests/test_csv_export.py`: Spreadsheet formula injection is neutralised, ordinary text is unchanged, values are formatted for people, and the response is an uncached attachment with a byte order mark that says whether rows were cut.
- `backend/tests/test_matching_scores.py`: Signal matching scores: trigram similarity, the weight of each signal, distance and time limits (inclusive), label agreement, weak-evidence and missing-label flags, and how groups are capped and ordered.
- `backend/tests/test_ratelimit.py`: The in-memory sliding-window limiter: the exact limit boundary, window expiry, the retry hint, separate budgets per client address and per limit name, a shared budget for requests without an address, and the on/off switch.
- `backend/tests/test_resources.py`: Reserving and releasing resources: quantity limits and over-allocation refusal, status changes, finished dispatches and maintenance, and the audit entry for each reservation and release. It does not test row locking; the concurrent double-booking test is the existing one in `test_dispatch.py`.
- `backend/tests/test_security_primitives.py`: Password verification, one-time code clock drift and format, the provisioning URI, and link tokens (length, uniqueness, stored as a hash).
- `backend/tests/test_state_change_audit.py`: The audit entries written for dispatch acknowledgement, rejection, progress and completion, and for donation expiry and failure: who acted, the reason, the address and the before and after state. It does not verify the SHA-256 hash chain; `python -m app.cli verify-audit` does that.
- `backend/tests/test_token_clock_skew.py`: The 5 second clock tolerance in `decode_token` (issue #214).
- `backend/tests/test_uploads.py`: File type from the leading bytes; EXIF, comment, IPTC and other metadata removed from JPEG, PNG and WebP while orientation and colour profile stay; damaged files refused; file name and size limits.
- `backend/tests/test_dispatch.py`, `backend/tests/test_razorpay_gateway.py`, `backend/tests/test_refresh_tokens.py`: Expanded with boundary and error-condition assertions.

---

## 7. How to Reproduce Mutation Testing

Mutation testing requires Linux (or Docker) due to `mutmut`'s reliance on `os.fork`:

```bash
# 1. Start the PostGIS test database container
docker run -d --name drch_test_db -p 55432:5432 \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=drch_mutation_test \
  postgis/postgis:16-3.4

# 2. Install the backend requirements and mutmut
pip install -r backend/requirements.txt -r backend/requirements-dev.txt mutmut==3.8.1

# 3. Run the mutation script pointing to the database
export TEST_DATABASE_URL="postgresql://postgres:postgres@localhost:55432/drch_mutation_test"
bash scripts/mutation_test.sh

# 4. View results summary
cd backend && mutmut results
```
