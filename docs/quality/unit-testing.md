# Unit & White-Box Testing Report

Unit and white-box testing verifies individual functions, services, and route handlers in isolation or against the local PostGIS test database, using **branch, path, and condition coverage** to exercise internal edge cases, error paths, and concurrency guards.

---

## 1. White-Box Testing Strategy

1. **Control-Flow & Branch Coverage (`pytest-cov`):** Every new or low-coverage module is inspected line-by-line to ensure error branches, fallback chains, and boundary conditions are exercised.
2. **Isolated Unit Tests (No DB):** External HTTP dependencies (Google Maps Geocoding, OSM Nominatim, SMTP, upstream GeoJSON endpoints) and database connections are mocked to test retry, timeout, 304 Not Modified, and error-handling paths deterministically.
3. **PostGIS-Backed Integration Tests (`@pytest.mark.db`):** Real PostgreSQL 16 + PostGIS queries verify row locking (`SELECT ... FOR UPDATE`), advisory locks (`pg_advisory_lock`), trigger-enforced audit immutability, and RBAC permission boundaries.
4. **Mutation Testing Feedback (`mutmut 3`):** Surviving mutants from [Mutation Testing](mutation-testing.md) drove targeted white-box assertions in `ratelimit.py`, `resources.py`, `dispatch.py`, `security.py`, `uploads.py`, `csv_export.py`, `donation_endings.py`, `signal_matching.py`, and `duplicate_similarity.py`.

---

## 2. Coverage Improvements Added in This Phase

| Module | Before | After | Key White-Box Paths Covered | Test File |
|---|---|---|---|---|
| `app/services/spatial_sync.py` | 0% | **100%** | ETag/Last-Modified 304 skip, HTTP error fallback, GeoJSON parse errors, empty features, district upserts, `conn` vs `db.transaction()` | `backend/tests/test_spatial_sync.py` |
| `app/routers/dm/staff.py` | 40% | **100%** | Direct provisioning + MFA, email invitation flow, duplicate email 409, invalid permission 422, self-modify 400, non-DM user 400, MFA reset session revocation | `backend/tests/test_dm_staff.py` |
| `app/routers/dm/ingestion.py` | 58% | **100%** | `DISPATCH`/`SUPERVISOR` permission guard, no-DB fallback, `run_ingestion("ALL")` delegation | `backend/tests/test_dm_ingestion_router.py` |
| `app/migrate.py` | 0% | **93%** | Session advisory lock acquire/unlock (including on exception), incremental migration tracking, reference vs. `development`-only demo seeds | `backend/tests/test_migrate.py` |
| `app/geo.py` | 57% | **97%*** | PostGIS `MultiPolygon`/`Polygon`/Box2D cache loading, Google Maps → OSM Nominatim fallback, dynamic PostGIS district caching, non-Gujarat `is_in_state` | `backend/tests/test_geo_cache_and_geocoding.py` |
| `app/services/email.py` | 68% | **100%*** | SMTP SSL (port 465), STARTTLS + auth (port 587), HTML alternative part, transport failure returning `False` | `backend/tests/test_email_smtp.py` |
| `app/errors.py` | 80% | **100%*** | Global `ConfigError` (503), `psycopg.Error` (503), and unhandled `Exception` (500) handlers | `backend/tests/test_error_handlers.py` |

*\*Combined coverage when executed alongside the full backend test suite.*

---

## 3. Running with Coverage

```bash
cd backend
export TEST_DATABASE_URL="postgresql://postgres:postgres@localhost:5432/drch_test"
python -m pytest tests/ --cov=app --cov-report=term-missing -v
```

See [`testing.md`](testing.md) for Docker PostGIS setup, fixtures, and CI guard (`REQUIRE_DB_TESTS=1`).
