import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { TRANSLATIONS } from "../src/lib/citizenI18n";

test("CitizenDashboardView uses i18n keys instead of hardcoded English strings for helpline, reports, and map summary", () => {
  const viewPath = path.resolve(__dirname, "../src/components/role-views/CitizenDashboardView.tsx");
  const source = fs.readFileSync(viewPath, "utf8");

  const forbiddenHardcodedStrings = [
    "Official toll-free dispatch lines across Gujarat",
    "National Emergency (Police, Fire, Medical)",
    "Gujarat Emergency Medical & Ambulance",
    "District Disaster Control Room",
    "Gujarat State Disaster Mgmt (GSDMA)",
    "When you submit a report for floods, cyclones, or fires, its verification and response telemetry will appear here.",
    "Gujarat SEOC & NDMA Feeds",
    "Confirmed Emergency Incidents",
    "No active disasters reported in this area.",
    "All monitored regional zones in Gujarat are normal.",
    "No active verified incidents.",
  ];

  for (const literal of forbiddenHardcodedStrings) {
    expect(source, `Hardcoded English string found in CitizenDashboardView.tsx: ${literal}`).not.toContain(literal);
  }

  for (const key of Object.keys(TRANSLATIONS.en) as Array<keyof typeof TRANSLATIONS.en>) {
    expect(TRANSLATIONS.gu[key], `Missing or empty Gujarati translation for ${key}`).toBeTruthy();
    expect(TRANSLATIONS.hi[key], `Missing or empty Hindi translation for ${key}`).toBeTruthy();
    if (key !== "appTitle") {
      expect(TRANSLATIONS.gu[key], `Untranslated Gujarati string for ${key}`).not.toBe(TRANSLATIONS.en[key]);
    }
  }
});
