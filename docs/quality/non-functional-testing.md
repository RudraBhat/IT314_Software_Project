# Non-Functional Testing Report

This report consolidates all **Non-Functional Testing** performed on ResQ across Performance, Security, Reliability, Usability/Accessibility, Compatibility/Responsiveness, and Maintainability.

---

## 1. Summary Matrix

| Quality Attribute | Standard / Target | Method & Tools | Measured Result | Detailed Report |
|---|---|---|---|---|
| **Performance & Scalability** | p95 < 800 ms (public, citizen read) and < 1,500 ms (citizen write, dispatcher); < 1% errors; > 99% checks | k6 multi-profile suite (`smoke`, `load`, `stress`, `spike`, `soak`) on isolated 1 CPU / 512 MB Docker stack | Load (50 VUs): all SLOs met, public p95 **16.9 ms**, **0.00% errors**. Spike (300 VUs): public p95 **20.1 ms** on the original host (-95.3% after #219/#220); a re-run on a second host measured **821 ms**, narrowly over the public SLO, and showed a 1,000-row map default failing every spike SLO (**3,492 ms**), so the default stays 200 | [`load-test.md`](load-test.md) (sections 5, 5.1, 6) |
| **Endurance / Memory Stability** | Zero memory leaks over sustained load | k6 10-minute `soak` profile (40 VUs) | **10,721 requests**, 0% failure, backend RSS flat at **99.5 MiB** | [`load-test.md`](load-test.md) |
| **Security, RBAC & Privacy** | Zero unauthenticated operational routes; zero PII leaks; CSRF & XSS protection | OpenAPI automated RBAC matrix (`test_rbac_matrix.py`), BFF `Origin` checks, Bandit, Semgrep, Gitleaks, Trivy, `pip-audit`, `npm audit`, Playwright XSS test | Every non-public `/api/v1/*` route enforces its role & permission guards; public coords rounded to 4 decimals; XSS payload neutralized in Leaflet popups | [`security-review.md`](security-review.md) |
| **Reliability & Audit Integrity** | Append-only SHA-256 hash-chained audit logs; race-free resource allocation | `SELECT ... FOR UPDATE` concurrency tests, DB trigger immutability tests, `verify-audit` CLI, savepoint transaction tests (#206) | Concurrent over-allocation cleanly returns `409 RESOURCE_CONFLICT`; audit hash-chain intact | [`testing.md`](testing.md) |
| **Usability & Accessibility (WCAG)** | Keyboard-only operation, screen-reader announcements, no horizontal overflow | Playwright E2E accessibility & layout specs (`keyboard-citizen.spec.ts`, `language-selector.spec.ts`, `scroll-layout.spec.ts`) | Radio groups use single tab stop + arrow keys; citizen reply works keyboard-only; language selector announces no-match & Escape closes | [`gui-testing.md`](gui-testing.md) |
| **Compatibility & Responsiveness** | Clean layout across mobile (`375px`) and desktop (`1280px`) viewports | Playwright viewport tests (`scroll-layout.spec.ts`, `navigation-consistency.spec.ts`, `language-selector.spec.ts`) | Zero horizontal overflow at `375px` and `1280px` across `/how-to`, `/about`, `/safety`, `/login`, `/signup`, `/forgot-password`; touch menu verified | [`gui-testing.md`](gui-testing.md) |
| **Maintainability & Test Effectiveness** | Clean static analysis; high mutation kill rate | Ruff, mypy, Radon (avg complexity A / 3.95), `mutmut 3` (3,787 mutants) | Mutation score improved **64.2% → 84.7%** (3,205 killed) | [`static-testing.md`](static-testing.md), [`mutation-testing.md`](mutation-testing.md) |

---

## 2. Key Non-Functional Defects Found & Resolved

1. **Event-Loop Blocking on Async Routes (#207):** Google OAuth and payment webhook ran synchronous DB calls on the FastAPI event loop. Moved to `run_in_threadpool` (verified by `test_event_loop_blocking.py`).
2. **Silent Transaction Rollback on Swallowed DB Errors (#206):** `_email_copy` and `record_dispatch_progress` caught DB errors without savepoints, poisoning the outer transaction. Wrapped in `SAVEPOINT`s (verified by `test_transaction_safety.py`).
3. **JWT Clock-Skew Rejection (#214):** Docker/VM clock drift caused intermittent `401` errors on freshly issued tokens. Added 5 s leeway in `decode_token` (verified by `test_token_clock_skew.py`).
4. **Read-Only Transaction Lock Contention (#219):** `GET /api/v1/public/shelters` used `db.transaction()` instead of `db.read_only()`, creating unnecessary transaction overhead under concurrent load.
5. **Unbounded Public Map Payload (#220):** `GET /api/v1/public/incidents` returned up to 1,000 rows unconditionally; added bounded `limit` query parameter (default 200, max 1000).
