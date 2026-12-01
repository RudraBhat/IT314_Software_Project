"use client";

import { AiBadge } from "@/components/badges";
import { Badge, Button, Card, ErrorState, LoadingRows, type Tone } from "@/components/ui";
import { useQuery } from "@/lib/api";
import { formatDateTime, label, scenarioLabel } from "@/lib/format";

type Classification = {
  classification_id: string;
  version: number;
  is_current: boolean;
  status: "QUEUED" | "RUNNING" | "COMPLETED" | "DEGRADED" | "FAILED";
  trigger_event: string;
  error_code: string | null;
  user_label: string | null;
  final_label: "FLOOD" | "FIRE" | "CYCLONE" | "UNDETERMINED" | null;
  label_source: "FUSED" | "ML_ONLY" | "USER_ONLY" | null;
  model_confidence: number | null;
  confidence_level: "HIGH" | "MEDIUM" | "LOW" | null;
  margin: number | null;
  agreement: "AGREE" | "MAJORITY" | "CONFLICT" | "SINGLE_SOURCE" | null;
  human_review_required: boolean | null;
  review_reasons: string[];
  mapped_scenario: string | null;
  fused_probabilities: Record<string, number> | null;
  models_used: { text?: string | null; image?: string | null } | null;
  created_at: string;
  completed_at: string | null;
};

type ClassificationResponse = { current: Classification | null; history: Classification[]; advisory_notice: string };

const reasonText: Record<string, string> = {
  NO_SUPPORTED_LABEL: "No supported scenario could be determined",
  PREDICTED_OTHER_DISASTER: "Looks like a disaster type the platform does not support",
  PREDICTED_NOT_DISASTER: "The models found no disaster",
  LOW_CONFIDENCE: "Confidence is low",
  LOW_MARGIN: "The top two labels are close",
  USER_LABEL_DISAGREES: "The citizen's chosen scenario disagrees with the models",
  TEXT_IMAGE_CONFLICT: "The text and the photos point to different scenarios",
  IMAGE_NEEDS_REVIEW: "The image model flagged a photo for review",
  MODELS_UNAVAILABLE: "The models were unavailable; only the citizen's label was used",
};

const levelTone: Record<string, Tone> = { HIGH: "low", MEDIUM: "medium", LOW: "high" };
const PROB_ORDER = ["FLOOD", "FIRE", "CYCLONE", "OTHER"];

function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
}

/** Fusion-v2 report classification (DM-FR-29). Read-only: it never changes the incident. */
export function ClassificationPanel({ incidentId }: { incidentId: string }) {
  const q = useQuery<ClassificationResponse>(`incidents/${incidentId}/classification`);
  const c = q.data?.current ?? null;
  const pending = c?.status === "QUEUED" || c?.status === "RUNNING";
  const finished = c?.status === "COMPLETED" || c?.status === "DEGRADED";

  return (
    <Card
      title={<span className="flex items-center gap-2">Report classification <AiBadge /></span>}
      subtitle="Text, photos and the citizen's choice combined. Advisory only; it never changes the incident."
      actions={<Button size="sm" variant="ghost" onClick={q.reload}>Refresh</Button>}
    >
      {q.error && <ErrorState message={q.error} onRetry={q.reload} />}
      {q.loading && !q.data && <LoadingRows rows={2} />}
      {q.data && !c && (
        <p className="text-sm text-muted">This report has not been classified. Manual triage is always available.</p>
      )}

      {c && (
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Not verified</Badge>
            <Badge tone={c.status === "COMPLETED" ? "ai" : c.status === "FAILED" ? "critical" : "medium"}>{label(c.status)}</Badge>
            {c.human_review_required && <Badge tone="high">Needs human review</Badge>}
            <span className="text-xs text-muted">
              v{c.version} · {label(c.trigger_event)} · {formatDateTime(c.completed_at ?? c.created_at)}
            </span>
          </div>

          {pending && <p className="text-xs text-muted">Classification is in progress. Refresh in a minute.</p>}
          {c.status === "FAILED" && (
            <p className="text-xs text-muted">Classification failed{c.error_code ? ` (${label(c.error_code)})` : ""}. Triage manually.</p>
          )}

          {finished && (
            <>
              <dl className="grid grid-cols-2 gap-2">
                <div>
                  <dt className="text-xs text-muted">Suggested scenario</dt>
                  <dd>{c.mapped_scenario ? scenarioLabel[c.mapped_scenario] ?? label(c.mapped_scenario) : "Undetermined"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">Confidence</dt>
                  <dd className="flex items-center gap-2 tabular-nums">
                    {pct(c.model_confidence)}
                    {c.confidence_level && <Badge tone={levelTone[c.confidence_level] ?? "neutral"}>{label(c.confidence_level)}</Badge>}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">Sources</dt>
                  <dd>{c.label_source ? label(c.label_source) : "—"}{c.agreement ? ` · ${label(c.agreement)}` : ""}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">Citizen chose</dt>
                  <dd>{c.user_label ? label(c.user_label) : "—"}</dd>
                </div>
              </dl>

              {c.fused_probabilities && (
                <ul className="space-y-1" aria-label="Combined probabilities">
                  {PROB_ORDER.filter((k) => k in c.fused_probabilities!).map((k) => {
                    const v = c.fused_probabilities![k];
                    return (
                      <li key={k} className="grid grid-cols-[5rem_1fr_3rem] items-center gap-2 text-xs">
                        <span>{label(k)}</span>
                        <span className="h-1.5 overflow-hidden rounded bg-border">
                          <span className="block h-full rounded bg-ai" style={{ width: `${Math.round(v * 100)}%` }} />
                        </span>
                        <span className="text-right tabular-nums">{pct(v)}</span>
                      </li>
                    );
                  })}
                </ul>
              )}

              {c.review_reasons.length > 0 && (
                <div>
                  <p className="text-xs font-medium">Why it needs review</p>
                  <ul className="mt-1 list-disc pl-5 text-xs">
                    {c.review_reasons.map((r) => <li key={r}>{reasonText[r] ?? label(r)}</li>)}
                  </ul>
                </div>
              )}

              <p className="text-xs text-muted">
                Models: {[c.models_used?.text, c.models_used?.image].filter(Boolean).join(", ") || "none (citizen label only)"}
              </p>
            </>
          )}

          {q.data && q.data.history.length > 1 && (
            <details className="text-xs">
              <summary className="cursor-pointer text-muted">Earlier versions ({q.data.history.length - 1})</summary>
              <ul className="mt-2 space-y-1">
                {q.data.history.filter((h) => !h.is_current).map((h) => (
                  <li key={h.classification_id}>
                    v{h.version} · {label(h.status)} · {h.final_label ? label(h.final_label) : "—"} · {pct(h.model_confidence)} · {formatDateTime(h.created_at)}
                  </li>
                ))}
              </ul>
            </details>
          )}

          {q.data && <p className="text-[11px] text-muted">{q.data.advisory_notice}</p>}
        </div>
      )}
    </Card>
  );
}
