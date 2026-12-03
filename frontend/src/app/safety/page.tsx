import type { Metadata } from "next";

import { PublicPage, Section } from "@/components/public/PublicPage";
import { API_URL } from "@/lib/config";

export const metadata: Metadata = { title: "Safety guidance · ResQ Gujarat" };

type Guide = {
  id: string;
  title: string;
  accent: string;
  badgeBg: string;
  tagline: string;
  before: string[];
  during: string[];
  after: string[];
  sources: { name: string; url: string }[];
};

// General public guidance, each block naming the authority it is based on.
// Dispatcher-published guidance (DM safety content) takes precedence when available.
const GUIDES: Guide[] = [
  {
    id: "cyclone",
    title: "Cyclone",
    accent: "from-sky-600 to-cyan-500",
    badgeBg: "bg-sky-50 text-sky-800 border-sky-200",
    tagline: "Coastal & high-wind preparedness for Gujarat districts",
    before: ["Follow IMD warnings and local administration announcements.", "Keep a torch, radio, drinking water, medicines and documents ready.", "Move to a cyclone shelter if told to evacuate."],
    during: ["Stay indoors, away from windows.", "Do not go out until authorities declare it safe, even if the wind drops (the eye of the storm)."],
    after: ["Avoid fallen power lines and flooded roads.", "Drink only safe water and report damage to local authorities."],
    sources: [
      { name: "India Meteorological Department (IMD)", url: "https://mausam.imd.gov.in" },
      { name: "NDMA – Guidelines for the Management of Cyclones", url: "https://ndma.gov.in/ndma-guidelines" },
    ],
  },
  {
    id: "flood",
    title: "Flood",
    accent: "from-blue-600 to-indigo-500",
    badgeBg: "bg-blue-50 text-blue-800 border-blue-200",
    tagline: "Urban waterlogging & river-basin flood response",
    before: ["Know your nearest high ground and evacuation route.", "Keep documents and essentials in a waterproof bag."],
    during: ["Move to higher ground early. Do not walk or drive through floodwater.", "Switch off electricity at the mains if safe to do so."],
    after: ["Return only when authorities say it is safe.", "Treat all floodwater as contaminated and boil drinking water."],
    sources: [
      { name: "NDMA – Guidelines for the Management of Floods", url: "https://ndma.gov.in/ndma-guidelines" },
      { name: "NDMA – Guidelines for the Management of Urban Flooding", url: "https://ndma.gov.in/ndma-guidelines" },
      { name: "Gujarat State Disaster Management Authority (GSDMA)", url: "https://gsdma.gujarat.gov.in" },
    ],
  },
  {
    id: "fire",
    title: "Fire",
    accent: "from-orange-600 to-red-600",
    badgeBg: "bg-orange-50 text-orange-800 border-orange-200",
    tagline: "Industrial & building fire evacuation protocol",
    before: ["Know two exits from every room and where extinguishers are.", "Keep cords out from under rugs and do not overload sockets."],
    during: ["Raise the alarm and leave immediately. Crawl low under smoke.", "Do not use lifts. Call 101 (Fire) or 112 (ERSS) once you are safe."],
    after: ["Do not re-enter until the fire service says it is safe.", "Seek medical help for burns or smoke inhalation."],
    sources: [
      { name: "NDMA – Guidelines (fire and chemical disasters)", url: "https://ndma.gov.in/ndma-guidelines" },
      { name: "Emergency Response Support System (ERSS 112)", url: "https://112.gov.in" },
    ],
  },
];

function HazardIcon({ id }: { id: string }) {
  if (id === "cyclone") {
    return (
      <svg viewBox="0 0 64 64" className="resq-spin-slow h-12 w-12 shrink-0 text-sky-600" fill="none" aria-hidden="true">
        <circle cx="32" cy="32" r="8" stroke="currentColor" strokeWidth="3.5" />
        <path d="M32 10c12 0 22 9 22 22M32 54c-12 0-22-9-22-22" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" />
        <path d="M14 20c5-7 14-10 22-8M50 44c-5 7-14 10-22 8" stroke="currentColor" strokeWidth="3" strokeLinecap="round" opacity="0.7" />
      </svg>
    );
  }
  if (id === "flood") {
    return (
      <svg viewBox="0 0 64 64" className="resq-float h-12 w-12 shrink-0 text-blue-600" fill="none" aria-hidden="true">
        <path d="M10 38c6-5 12-5 18 0s12 5 18 0 8-3 8-3" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" />
        <path d="M10 49c6-5 12-5 18 0s12 5 18 0 8-3 8-3" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" opacity="0.7" />
        <path d="M32 10l-12 12h6v10h12V22h6L32 10z" fill="currentColor" opacity="0.2" stroke="currentColor" strokeWidth="2.5" strokeLinejoin="round" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 64 64" className="resq-float h-12 w-12 shrink-0 text-orange-600" fill="none" aria-hidden="true">
      <path
        d="M32 8c4 9 14 14 14 26a14 14 0 11-28 0c0-6 3-11 7-15 1 4 4 6 6 6-2-6 1-12 1-17z"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinejoin="round"
      />
      <path d="M32 34c3 3 4 6 4 9a4 4 0 11-8 0c0-3 1-6 4-9z" fill="currentColor" />
    </svg>
  );
}

type PublishedGuidance = { content_id: string; scenario: string; title: string; body: string; source: string | null; version: number };
type PublishedUpdate = { update_id: string; scenario: string; title: string; body: string; area_label: string | null; published_at: string | null };

const SCENARIO_NAME: Record<string, string> = { cyclone: "Cyclone", industrial_fire: "Fire", urban_flooding: "Flood" };

/** Dispatcher-published guidance and updates. null means the service could not be reached; the static guidance below still shows. */
async function loadPublished<T>(path: string): Promise<T[] | null> {
  try {
    const res = await fetch(`${API_URL}/api/v1/public/${path}`, { next: { revalidate: 60 }, signal: AbortSignal.timeout(5000) });
    return res.ok ? ((await res.json()) as T[]) : null;
  } catch {
    return null;
  }
}

const PhaseCard = ({ phase, tone, items }: { phase: string; tone: "amber" | "red" | "emerald"; items: string[] }) => {
  const styles = {
    amber: "border-amber-200 bg-amber-50/70 text-amber-950",
    red: "border-red-200 bg-red-50/70 text-red-950",
    emerald: "border-emerald-200 bg-emerald-50/70 text-emerald-950",
  }[tone];
  const badge = {
    amber: "bg-amber-600 text-white",
    red: "bg-red-600 text-white",
    emerald: "bg-emerald-600 text-white",
  }[tone];

  return (
    <div className={`rounded-xl border p-4 ${styles}`}>
      <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-bold uppercase tracking-wide ${badge}`}>
        {phase}
      </span>
      <ul className="mt-3 list-disc space-y-1.5 pl-4 text-sm">
        {items.map((i) => (
          <li key={i}>{i}</li>
        ))}
      </ul>
    </div>
  );
};

export default async function SafetyPage() {
  const [guidance, updates] = await Promise.all([
    loadPublished<PublishedGuidance>("safety-content"),
    loadPublished<PublishedUpdate>("updates"),
  ]);
  return (
    <PublicPage activeHref="/safety" title="Safety guidance" intro="Basic guidance for the hazards most likely in Gujarat. Always follow instructions from local authorities first.">
      {/* Visual Quick-Jump & Emergency Banner */}
      <div className="resq-page-enter overflow-hidden rounded-2xl border border-sky-200 bg-gradient-to-br from-sky-900 via-sky-800 to-slate-900 p-6 text-white shadow-md">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-sky-100">
              <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
              Gujarat Hazard Playbooks
            </span>
            <h2 className="mt-2 text-xl font-bold">Prepare before disaster strikes</h2>
            <p className="mt-1 max-w-xl text-sm text-sky-100/90">
              Jump directly to verified Before, During, and After checklists for Cyclone, Flood, and Fire emergencies.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {GUIDES.map((g) => (
                <a
                  key={g.id}
                  href={`#${g.id}`}
                  className="rounded-lg bg-white/15 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/25"
                >
                  {g.title} →
                </a>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 text-center sm:w-52">
            {[
              ["112", "ERSS"],
              ["108", "Ambulance"],
              ["101", "Fire"],
              ["1070", "GSDMA"],
            ].map(([num, label]) => (
              <div key={num} className="rounded-xl bg-white/10 px-3 py-2 backdrop-blur-xs">
                <div className="text-lg font-extrabold text-sky-200">{num}</div>
                <div className="text-[11px] text-sky-100/80">{label}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {updates && updates.length > 0 && (
        <Section title="Verified updates from Gujarat dispatchers">
          {updates.map((u) => (
            <div key={u.update_id} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <h3 className="font-semibold text-slate-900">{u.title}</h3>
              <p className="text-xs text-slate-500">
                {SCENARIO_NAME[u.scenario] ?? u.scenario}
                {u.area_label ? ` · ${u.area_label}` : ""}
                {u.published_at ? ` · ${new Date(u.published_at).toLocaleString("en-IN")}` : ""}
              </p>
              <p className="mt-1 whitespace-pre-wrap">{u.body}</p>
            </div>
          ))}
        </Section>
      )}
      {guidance && guidance.length > 0 && (
        <Section title="Approved guidance from dispatchers">
          {guidance.map((g) => (
            <div key={g.content_id} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <h3 className="font-semibold text-slate-900">{g.title}</h3>
              <p className="text-xs text-slate-500">
                {SCENARIO_NAME[g.scenario] ?? g.scenario}
                {g.source ? ` · Source: ${g.source}` : ""}
              </p>
              <p className="mt-1 whitespace-pre-wrap">{g.body}</p>
            </div>
          ))}
        </Section>
      )}
      {(guidance === null || updates === null) && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" role="status">
          Live dispatcher guidance could not be loaded right now. The general guidance below is still available.
        </p>
      )}
      {GUIDES.map((g) => (
        <section
          key={g.title}
          id={g.id}
          className="resq-page-enter resq-card-hover overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"
        >
          <div className={`h-1.5 w-full bg-gradient-to-r ${g.accent}`} />
          <div className="p-5">
            <div className="flex items-center gap-4">
              <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl border border-slate-100 bg-slate-50">
                <HazardIcon id={g.id} />
              </div>
              <div>
                <h2 className="text-xl font-bold text-slate-900">{g.title}</h2>
                <p className="text-sm text-slate-600">{g.tagline}</p>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-3 md:grid-cols-3">
              <PhaseCard phase="Before" tone="amber" items={g.before} />
              <PhaseCard phase="During" tone="red" items={g.during} />
              <PhaseCard phase="After" tone="emerald" items={g.after} />
            </div>

            <p className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-500">
              Sources:{" "}
              {g.sources.map((s, i) => (
                <span key={s.name}>
                  {i > 0 && " · "}
                  <a className="text-sky-700 underline hover:text-sky-900" href={s.url} target="_blank" rel="noreferrer">
                    {s.name}
                  </a>
                </span>
              ))}
            </p>
          </div>
        </section>
      ))}
    </PublicPage>
  );
}
