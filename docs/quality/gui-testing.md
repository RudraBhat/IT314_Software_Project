# GUI & End-to-End Browser Testing Report

GUI testing verifies the rendered Next.js 16 frontend in a real headless Chromium browser using **Playwright**, covering interactive UI flows, keyboard accessibility, responsive layout, XSS sanitization in map popups, language persistence, and BFF proxy routing.

---

## 1. Test Suite Inventory (`frontend/e2e/`)

| Spec File | Tests | Focus Area |
|---|---|---|
| `citizen-information-reply.spec.ts` | 2 | Dispatcher-to-citizen information request flow, inline backend refusal handling |
| `donation-receipts.spec.ts` | 3 | Empty state, confirmed donation receipt & print action, donor-friendly failure reasons |
| `keyboard-citizen.spec.ts` | 2 | Single tab-stop radio groups with arrow-key navigation, keyboard-only reply submission |
| `language-selector.spec.ts` | 4 | English default, Gujarati keyboard search & persistence across refresh, native-name search, Escape/no-match announcement, mobile touch |
| `navigation-consistency.spec.ts` | 8 | Standardized `max-w-7xl` header & branding across `/`, `/about`, `/how-to`, `/safety`, `/donate`, `/my-donations`; desktop links & mobile drawer |
| `public-alerts.spec.ts` | 1 | Leaflet alert popup XSS neutralization (`<img onerror=...>` rendered as text) and basemap repaint |
| `reset-password.spec.ts` | 2 | Token validation through Next.js BFF (`/api/...`), missing-token guidance |
| `scroll-layout.spec.ts` | 12 | Full vertical scroll with zero horizontal overflow at `375px` (mobile) and `1280px` (desktop) across 6 routes |
| `cyclone.spec.ts` | 1 | Full-stack Cyclone E2E lifecycle (requires live backend on `:8000`) |
| `industrial-fire.spec.ts` | 1 | Full-stack Industrial Fire E2E lifecycle & negative isolation (requires live backend on `:8000`) |
| `urban-flooding.spec.ts` | 1 | Full-stack Urban Flooding E2E lifecycle & negative boundary verification (requires live backend on `:8000`) |
| **Total** | **37** | **34 browser UI specs + 3 full-stack scenario specs** |

---

## 2. Browser Execution Results (30 November 2026)

All **34 browser UI tests** across the 8 mocked-BFF UI spec files were executed against `next dev` (`http://localhost:3000`) in headless Chromium (`playwright` desktop Chrome project):

```bash
cd frontend
npx playwright test \
  e2e/public-alerts.spec.ts \
  e2e/citizen-information-reply.spec.ts \
  e2e/donation-receipts.spec.ts \
  e2e/keyboard-citizen.spec.ts \
  e2e/language-selector.spec.ts \
  e2e/navigation-consistency.spec.ts \
  e2e/reset-password.spec.ts \
  e2e/scroll-layout.spec.ts
```

- **Result:** **34 passed, 0 failed** in **41.3s**.
- The 3 full-stack scenario specs (`cyclone.spec.ts`, `industrial-fire.spec.ts`, `urban-flooding.spec.ts`) run in CI against the live FastAPI + PostGIS stack and are also mirrored in `backend/tests/test_scenario_dispatch_field_flow.py`.
