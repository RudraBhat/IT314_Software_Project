import type { Metadata } from "next";
import Link from "next/link";

import { PublicPage } from "@/components/public/PublicPage";

export const metadata: Metadata = { title: "How to use · ResQ Gujarat" };

function RoleIllustration({ role }: { role: "citizen" | "dispatcher" | "field" }) {
  if (role === "citizen") {
    return (
      <svg viewBox="0 0 64 64" className="resq-float h-12 w-12 shrink-0 text-sky-600" fill="none" aria-hidden="true">
        <rect x="18" y="8" width="28" height="48" rx="6" fill="currentColor" fillOpacity="0.12" stroke="currentColor" strokeWidth="3" />
        <circle cx="32" cy="28" r="7" stroke="currentColor" strokeWidth="3" />
        <path d="M26 44h12" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
    );
  }
  if (role === "dispatcher") {
    return (
      <svg viewBox="0 0 64 64" className="resq-float h-12 w-12 shrink-0 text-indigo-600" fill="none" aria-hidden="true">
        <rect x="8" y="12" width="48" height="32" rx="4" fill="currentColor" fillOpacity="0.12" stroke="currentColor" strokeWidth="3" />
        <path d="M16 28l9-6 8 7 15-10" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M24 52h16M32 44v8" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 64 64" className="resq-float h-12 w-12 shrink-0 text-emerald-600" fill="none" aria-hidden="true">
      <path d="M32 8L12 18v14c0 12 8.5 21 20 24 11.5-3 20-12 20-24V18L32 8z" fill="currentColor" fillOpacity="0.12" stroke="currentColor" strokeWidth="3" strokeLinejoin="round" />
      <path d="M24 32l6 6 11-12" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const RoleSteps = ({
  role,
  badge,
  title,
  accent,
  items,
}: {
  role: "citizen" | "dispatcher" | "field";
  badge: string;
  title: string;
  accent: string;
  items: string[];
}) => (
  <section className="resq-page-enter resq-card-hover overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
    <div className={`h-1.5 w-full bg-gradient-to-r ${accent}`} />
    <div className="p-5">
      <div className="flex items-center gap-4">
        <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl border border-slate-100 bg-slate-50">
          <RoleIllustration role={role} />
        </div>
        <div>
          <span className="inline-block rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider text-slate-600">
            {badge}
          </span>
          <h2 className="mt-1 text-lg font-bold text-slate-900">{title}</h2>
        </div>
      </div>
      <ol className="mt-5 space-y-2.5">
        {items.map((text, idx) => (
          <li key={text} className="flex items-start gap-3 rounded-xl border border-slate-100 bg-slate-50/70 p-3 text-sm text-slate-700">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sky-700 text-xs font-bold text-white">
              {idx + 1}
            </span>
            <span className="pt-0.5 leading-relaxed">{text}</span>
          </li>
        ))}
      </ol>
    </div>
  </section>
);

export default function HowToPage() {
  return (
    <PublicPage activeHref="/how-to" title="How to use ResQ" intro="Step-by-step guides for the three ways people use the platform.">
      {/* Visual Coordination Loop Banner */}
      <div className="resq-page-enter rounded-2xl border border-slate-200 bg-gradient-to-r from-sky-50 via-white to-emerald-50 p-5 shadow-xs">
        <p className="text-xs font-bold uppercase tracking-wider text-slate-500">End-to-End Coordination Loop</p>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
          {[
            { step: "01", label: "Citizen Reports", sub: "Submit location & scenario", tone: "border-sky-200 bg-white text-sky-900" },
            { step: "02", label: "Dispatcher Verifies", sub: "Human approval & team match", tone: "border-indigo-200 bg-white text-indigo-900" },
            { step: "03", label: "Field Team Responds", sub: "En route → On scene → Resolved", tone: "border-emerald-200 bg-white text-emerald-900" },
          ].map((node) => (
            <div key={node.step} className={`rounded-xl border p-3.5 shadow-2xs ${node.tone}`}>
              <div className="text-xs font-extrabold opacity-60">STEP {node.step}</div>
              <div className="mt-0.5 text-sm font-bold">{node.label}</div>
              <div className="text-xs text-slate-600">{node.sub}</div>
            </div>
          ))}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Link href="/signup" className="rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-800">
            Create Citizen Account →
          </Link>
          <Link href="/" className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
            Open Live Map
          </Link>
        </div>
      </div>

      <RoleSteps
        role="citizen"
        badge="Public & Citizens"
        title="Citizens: register, report, track"
        accent="from-sky-500 to-cyan-500"
        items={[
          "Create an account from Sign up, then sign in.",
          "Choose Report Incident and pick the scenario (cyclone, urban flooding or industrial fire).",
          "Describe what is happening, how many people are affected and how urgent it is.",
          "Set the location with GPS, by placing a pin inside Gujarat, or by searching an address.",
          "Submit and note your reference number.",
          "Open My Reports to follow the status. If a dispatcher asks for more information, reply on that report in My Reports or your dashboard; it then goes back for verification.",
        ]}
      />
      <RoleSteps
        role="dispatcher"
        badge="SEOC / Control Room"
        title="Dispatchers: sign in, verify, assign"
        accent="from-indigo-500 to-violet-500"
        items={[
          "Sign in at Staff login with your password and the one-time MFA code.",
          "Open Incidents and review new reports. Check for duplicates before verifying.",
          "Verify, reject, or request more information. Set the priority.",
          "Review the recommended teams. Recommendations need your confirmation and never dispatch on their own.",
          "Confirm the assignment, track progress, and mark the incident resolved once field teams complete.",
        ]}
      />
      <RoleSteps
        role="field"
        badge="First Responders"
        title="Field teams: acknowledge, update, complete"
        accent="from-emerald-500 to-teal-500"
        items={[
          "Sign in to see only the dispatches assigned to your team.",
          "Acknowledge the dispatch, or reject it with a reason.",
          "Update status to En route and On scene as you move.",
          "Request an additional team if you need one.",
          "Submit a completion summary. The dispatcher confirms resolution.",
        ]}
      />
    </PublicPage>
  );
}
