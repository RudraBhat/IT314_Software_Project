import type { Metadata } from "next";
import Link from "next/link";

import { PublicPage, Section } from "@/components/public/PublicPage";

export const metadata: Metadata = { title: "About · ResQ Gujarat" };

export default function AboutPage() {
  return (
    <PublicPage
      activeHref="/about"
      title="About ResQ"
      intro="A disaster response coordination platform for Gujarat that connects citizens, dispatchers and field teams."
    >
      {/* Visual Hero Card with Animated Radar SVG */}
      <div className="resq-page-enter overflow-hidden rounded-2xl border border-slate-200 bg-gradient-to-br from-slate-900 via-sky-950 to-slate-900 p-6 text-white shadow-md">
        <div className="flex flex-col items-start gap-6 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-3">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/20 px-3 py-1 text-xs font-semibold text-sky-200">
              <span className="h-2 w-2 animate-ping rounded-full bg-sky-400" />
              Gujarat Disaster Coordination Hub
            </span>
            <h2 className="text-xl font-bold sm:text-2xl">Built for verified, human-led emergency response</h2>
            <div className="flex flex-wrap gap-2 pt-1">
              {["Cyclone · Flood · Fire", "Human-in-the-Loop", "4-Decimal Privacy", "PostGIS Geofenced"].map((tag) => (
                <span key={tag} className="rounded-lg border border-white/15 bg-white/10 px-2.5 py-1 text-xs font-medium text-sky-100">
                  {tag}
                </span>
              ))}
            </div>
          </div>
          <svg viewBox="0 0 120 120" className="h-28 w-28 shrink-0 self-center text-sky-400" fill="none" aria-hidden="true">
            <circle cx="60" cy="60" r="50" stroke="currentColor" strokeOpacity="0.2" strokeWidth="2" />
            <circle cx="60" cy="60" r="34" stroke="currentColor" strokeOpacity="0.35" strokeWidth="2" />
            <circle cx="60" cy="60" r="18" stroke="currentColor" strokeOpacity="0.55" strokeWidth="2" />
            <g className="resq-spin-slow origin-center" style={{ transformOrigin: "60px 60px" }}>
              <path d="M60 60L102 36" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
            </g>
            <circle cx="60" cy="60" r="5" fill="#38BDF8" />
            <circle cx="86" cy="44" r="4" fill="#EF4444" className="animate-pulse" />
          </svg>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Section title="What it does">
          <p>
            Citizens report cyclones, urban floods and industrial fires. Trained dispatchers verify each report, and only
            verified incidents appear on the public map. Dispatchers then assign response teams, and field teams update
            their progress until the incident is resolved.
          </p>
        </Section>
        <Section title="Privacy">
          <p>
            The public map shows only the reference, scenario, district, status, priority and an approximate location.
            Reporter identity and free-text descriptions are never published.
          </p>
        </Section>
      </div>

      <Section title="What is real and what is simulated">
        <ul className="list-disc space-y-1.5 pl-5">
          <li>Incident reports, verification and dispatch run on the live platform.</li>
          <li>Some map entries and alerts are marked <strong>simulated</strong> or <strong>sample</strong> for demonstration.</li>
          <li>AI suggestions are advisory only. A human dispatcher always makes the decision.</li>
          <li>Donations run in a <strong>sandbox</strong>; no real money moves.</li>
        </ul>
      </Section>

      <Section title="Emergency numbers">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {[
            { num: "112", desc: "National emergency response", tone: "border-red-200 bg-red-50 text-red-900" },
            { num: "108", desc: "Ambulance", tone: "border-emerald-200 bg-emerald-50 text-emerald-900" },
            { num: "101", desc: "Fire", tone: "border-orange-200 bg-orange-50 text-orange-900" },
            { num: "1070", desc: "Gujarat State Disaster helpline", tone: "border-sky-200 bg-sky-50 text-sky-900" },
          ].map((item) => (
            <div key={item.num} className={`flex items-center justify-between rounded-xl border px-4 py-3 ${item.tone}`}>
              <span className="text-sm font-medium">{item.desc}</span>
              <span className="text-base font-extrabold">{item.num}</span>
            </div>
          ))}
        </div>
        <p className="pt-2 text-slate-500">
          This portal does not replace emergency services. In immediate danger, call 112.
        </p>
      </Section>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Section title="Safety guidance">
          <p>
            Read the <Link className="text-sky-700 underline" href="/safety">safety guidance</Link> for cyclone, flood
            and fire, with the source for each.
          </p>
        </Section>
        <Section title="Map data">
          <p>
            Map tiles © <a className="text-sky-700 underline" href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>{" "}
            contributors.
          </p>
        </Section>
      </div>
    </PublicPage>
  );
}
