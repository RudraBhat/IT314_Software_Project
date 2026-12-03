"use client";

import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Dialog, ErrorState, Field, LoadingRows, Select, Textarea } from "@/components/ui";
import { api } from "@/lib/api";

export interface RelatedSignal {
  signal_id: string;
  source: string;
  content_text: string;
  received_at: string;
  source_created_at?: string | null;
  match_time_basis?: "source" | "received_fallback";
  latitude: number | null;
  longitude: number | null;
  location_text: string | null;
  location_precision?: string;
  ai_label: string | null;
  help_needs?: string[];
  is_simulated: boolean;
}

export interface RelatedPair {
  signal_a: RelatedSignal;
  signal_b: RelatedSignal;
  distance_m: number;
  minutes_apart: number;
  shared_words?: string[];
  shared_concepts?: string[];
  shared_needs?: string[];
  label_agreement: "match" | "conflict" | "unknown";
  ranking_score: number;
  reasons: string[];
  warnings: string[];
}

export interface MatchingIncident {
  incident_id: string;
  incident_ref: string;
  status: string;
  scenario: string;
  address_text: string | null;
  description_excerpt: string;
  distance_m: number;
  minutes_apart: number;
}

export interface RelatedCluster {
  group_id: string;
  signal_ids: string[];
  size: number;
  centre: { latitude: number; longitude: number };
  max_pairwise_distance_m: number;
  time_range: { start: string; end: string; span_minutes: number };
  top_ranking_score: number;
  avg_ranking_score: number;
  dominant_label: string | null;
  help_needs: string[];
  signals: RelatedSignal[];
  reasons: string[];
  matching_incidents: MatchingIncident[];
}

export interface RelatedSignalsResponse {
  note: string;
  rules: { radius_m: number; window_hours: number };
  pairs: RelatedPair[];
  pairs_total: number;
  groups: Array<Omit<RelatedCluster, "signals" | "reasons" | "matching_incidents">>;
  clusters?: RelatedCluster[];
  ignored_count?: number;
  unlocated: Array<
    RelatedSignal & {
      location_missing: boolean;
      location_approximate: boolean;
      note: string;
    }
  >;
  unlocated_total: number;
  truncated: boolean;
}

export interface ClusterFilterState {
  radius_m: number;
  window_hours: number;
}

const SCENARIO_OPTIONS = [
  { value: "urban_flooding", label: "Urban Flooding" },
  { value: "cyclone", label: "Cyclone / Coastal Flooding" },
  { value: "industrial_fire", label: "Industrial / Building Fire" },
];

const SPECIFIC_LABELS = new Set(["CYCLONE", "URBAN_FLOODING", "INDUSTRIAL_FIRE"]);

function defaultScenarioFor(label: string | null): string {
  const upper = (label ?? "").toUpperCase();
  if (SPECIFIC_LABELS.has(upper)) return upper.toLowerCase();
  return "urban_flooding";
}

function formatNeed(need: string): string {
  return need.replace(/_/g, " ");
}

export function RelatedSignalsPanel({
  data,
  error,
  loading,
  canPromote,
  filters,
  onFiltersChange,
  onRetry,
  onActionComplete,
}: {
  data?: RelatedSignalsResponse;
  error: string | null;
  loading: boolean;
  canPromote: boolean;
  filters: ClusterFilterState;
  onFiltersChange: (next: ClusterFilterState) => void;
  onRetry: () => void;
  onActionComplete: () => void;
}) {
  const [selectedByCluster, setSelectedByCluster] = useState<Record<string, string[]>>({});
  const [primaryByCluster, setPrimaryByCluster] = useState<Record<string, string>>({});
  const [showUnlocated, setShowUnlocated] = useState(false);

  const [mergeTarget, setMergeTarget] = useState<{
    cluster: RelatedCluster;
    signalIds: string[];
    primaryId: string;
    incident?: MatchingIncident;
  } | null>(null);
  const [mergeScenario, setMergeScenario] = useState("urban_flooding");
  const [mergeRationale, setMergeRationale] = useState("");
  const [mergeBusy, setMergeBusy] = useState(false);
  const [mergeError, setMergeError] = useState<string | null>(null);

  const [ignoreTarget, setIgnoreTarget] = useState<{
    signalIds: string[];
    label: string;
  } | null>(null);
  const [ignoreRationale, setIgnoreRationale] = useState("");
  const [ignoreBusy, setIgnoreBusy] = useState(false);
  const [ignoreError, setIgnoreError] = useState<string | null>(null);

  const getSelected = (c: RelatedCluster) => selectedByCluster[c.group_id] ?? c.signals.map((s) => s.signal_id);
  const getPrimary = (c: RelatedCluster, selected: string[]) => {
    const saved = primaryByCluster[c.group_id];
    if (saved && selected.includes(saved)) return saved;
    return c.signals.find((s) => selected.includes(s.signal_id) && s.location_precision === "EXACT")?.signal_id ?? selected[0];
  };

  const toggleSignal = (groupId: string, allIds: string[], signalId: string) => {
    const current = selectedByCluster[groupId] ?? allIds;
    const next = current.includes(signalId) ? current.filter((id) => id !== signalId) : [...current, signalId];
    setSelectedByCluster((prev) => ({ ...prev, [groupId]: next }));
  };

  const openMerge = (cluster: RelatedCluster, incident?: MatchingIncident) => {
    const selected = getSelected(cluster);
    const primaryId = getPrimary(cluster, selected);
    setMergeScenario(defaultScenarioFor(cluster.dominant_label));
    setMergeRationale(
      incident
        ? `Follow-up alarm(s) for ${incident.incident_ref} (${cluster.group_id})`
        : `Clustered ${selected.length} related alerts (${cluster.group_id})`,
    );
    setMergeError(null);
    setMergeTarget({ cluster, signalIds: selected, primaryId, incident });
  };

  const confirmMerge = async () => {
    if (!mergeTarget) return;
    if (mergeRationale.trim().length < 3) {
      setMergeError("Enter a rationale of at least 3 characters.");
      return;
    }
    setMergeBusy(true);
    setMergeError(null);
    try {
      await api("signals/clusters/merge", {
        method: "POST",
        body: {
          signal_ids: mergeTarget.signalIds,
          primary_signal_id: mergeTarget.incident ? undefined : mergeTarget.primaryId,
          target_incident_id: mergeTarget.incident?.incident_id ?? undefined,
          scenario: mergeTarget.incident ? undefined : mergeScenario,
          rationale: mergeRationale.trim(),
        },
      });
      setMergeTarget(null);
      onActionComplete();
    } catch (err: unknown) {
      setMergeError(err instanceof Error ? err.message : "Failed to merge cluster");
    } finally {
      setMergeBusy(false);
    }
  };

  const openIgnore = (signalIds: string[], label: string) => {
    setIgnoreRationale("Different events / unrelated alerts");
    setIgnoreError(null);
    setIgnoreTarget({ signalIds, label });
  };

  const confirmIgnore = async () => {
    if (!ignoreTarget) return;
    if (ignoreRationale.trim().length < 3) {
      setIgnoreError("Enter a short reason (at least 3 characters).");
      return;
    }
    setIgnoreBusy(true);
    setIgnoreError(null);
    try {
      await api("signals/clusters/ignore", {
        method: "POST",
        body: { signal_ids: ignoreTarget.signalIds, rationale: ignoreRationale.trim() },
      });
      setIgnoreTarget(null);
      onActionComplete();
    } catch (err: unknown) {
      setIgnoreError(err instanceof Error ? err.message : "Failed to ignore suggestion");
    } finally {
      setIgnoreBusy(false);
    }
  };

  const clusters = data?.clusters ?? [];

  return (
    <Card
      title="Related Alert Clusters"
      subtitle="Suggested groups of alerts from the same disaster or follow-up help alarms. Merge into one incident or ignore."
      actions={
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="flex items-center gap-1.5">
            <span className="text-muted">Radius</span>
            <select
              className="rounded border border-border bg-surface px-2 py-1 text-xs"
              value={filters.radius_m}
              onChange={(e) => onFiltersChange({ ...filters, radius_m: Number(e.target.value) })}
            >
              <option value={1000}>1 km</option>
              <option value={3000}>3 km</option>
              <option value={5000}>5 km</option>
              <option value={10000}>10 km</option>
              <option value={15000}>15 km</option>
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            <span className="text-muted">Window</span>
            <select
              className="rounded border border-border bg-surface px-2 py-1 text-xs"
              value={filters.window_hours}
              onChange={(e) => onFiltersChange({ ...filters, window_hours: Number(e.target.value) })}
            >
              <option value={6}>6 h</option>
              <option value={12}>12 h</option>
              <option value={24}>24 h</option>
              <option value={48}>48 h</option>
            </select>
          </label>
        </div>
      }
    >
      <div className="space-y-4">
        {error && !data && <ErrorState message={error} onRetry={onRetry} />}
        {loading && !data && <LoadingRows rows={2} />}

        {data && (
          <>
            {clusters.length === 0 && (
              <p className="text-sm text-muted">
                No related alert clusters found within {filters.radius_m / 1000} km and {filters.window_hours} h.
              </p>
            )}

            <div className="space-y-4">
              {clusters.map((cluster) => {
                const selected = getSelected(cluster);
                const primaryId = getPrimary(cluster, selected);
                return (
                  <div key={cluster.group_id} className="rounded-xl border border-border bg-surface p-4 shadow-xs">
                    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-3">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-foreground">
                            {cluster.group_id} · {cluster.size} related alarms
                          </span>
                          <span className="text-xs text-muted">
                            {cluster.max_pairwise_distance_m} m spread · {cluster.time_range.span_minutes} min span · Match {cluster.top_ranking_score.toFixed(0)}%
                          </span>
                          {cluster.dominant_label && SPECIFIC_LABELS.has(cluster.dominant_label.toUpperCase()) && (
                            <Badge tone="info">{cluster.dominant_label}</Badge>
                          )}
                          {cluster.help_needs.length > 0 && (
                            <Badge tone="high">Needs: {cluster.help_needs.map(formatNeed).join(", ")}</Badge>
                          )}
                        </div>
                        {cluster.reasons.length > 0 && (
                          <p className="text-xs text-muted">{cluster.reasons.slice(0, 3).join(" · ")}</p>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {canPromote && (
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={selected.length < 2}
                            onClick={() => openMerge(cluster)}
                          >
                            Merge ({selected.length}) → New Incident
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => openIgnore(selected.length >= 2 ? selected : cluster.signal_ids, cluster.group_id)}
                        >
                          Ignore Merge
                        </Button>
                      </div>
                    </div>

                    {cluster.matching_incidents.length > 0 && (
                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-500/30 bg-sky-500/5 px-3 py-2 text-xs">
                        <div>
                          <span className="font-semibold text-foreground">Matches open incident: </span>
                          {cluster.matching_incidents.map((inc) => (
                            <span key={inc.incident_id} className="mr-3">
                              <Link href={`/dm/incidents/${inc.incident_id}`} className="font-mono text-sky-600 hover:underline">
                                {inc.incident_ref}
                              </Link>{" "}
                              ({inc.status}, {inc.distance_m} m away)
                            </span>
                          ))}
                        </div>
                        {canPromote && (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={selected.length < 1}
                            onClick={() => openMerge(cluster, cluster.matching_incidents[0])}
                          >
                            Merge into {cluster.matching_incidents[0].incident_ref}
                          </Button>
                        )}
                      </div>
                    )}

                    <div className="mt-3 grid gap-2 md:grid-cols-2">
                      {cluster.signals.map((sig) => {
                        const isChecked = selected.includes(sig.signal_id);
                        const isPrimary = primaryId === sig.signal_id;
                        return (
                          <div
                            key={sig.signal_id}
                            className={`rounded-lg border p-3 text-xs transition ${
                              isChecked ? "border-sky-500/50 bg-surface-muted/40" : "border-border opacity-55"
                            }`}
                          >
                            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                              <label className="flex cursor-pointer items-center gap-2 font-semibold text-foreground">
                                <input
                                  type="checkbox"
                                  checked={isChecked}
                                  onChange={() => toggleSignal(cluster.group_id, cluster.signal_ids, sig.signal_id)}
                                />
                                <span>{sig.source}</span>
                                <span className="font-normal text-muted">
                                  {new Date(sig.source_created_at ?? sig.received_at).toLocaleString([], {
                                    dateStyle: "short",
                                    timeStyle: "short",
                                  })}
                                </span>
                                {sig.is_simulated && <span className="font-mono text-[10px] text-amber-700">SIMULATED</span>}
                              </label>
                              {isChecked && (
                                <label className="flex cursor-pointer items-center gap-1 text-[11px] text-muted">
                                  <input
                                    type="radio"
                                    name={`primary-${cluster.group_id}`}
                                    checked={isPrimary}
                                    onChange={() => setPrimaryByCluster((p) => ({ ...p, [cluster.group_id]: sig.signal_id }))}
                                  />
                                  Primary
                                </label>
                              )}
                            </div>

                            <p className="text-sm text-foreground">{sig.content_text}</p>
                            <p className="mt-1 font-mono text-[11px] text-muted">
                              {sig.location_text ? `${sig.location_text} · ` : ""}
                              {sig.latitude !== null && sig.longitude !== null
                                ? `${sig.latitude.toFixed(4)}, ${sig.longitude.toFixed(4)}`
                                : "Location missing"}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>

            {data.unlocated_total > 0 && (
              <div className="text-xs text-muted">
                <button
                  type="button"
                  onClick={() => setShowUnlocated((v) => !v)}
                  className="font-medium text-sky-600 hover:underline cursor-pointer"
                >
                  {showUnlocated
                    ? "Hide unlocated alerts"
                    : `${data.unlocated_total} pending alert${data.unlocated_total === 1 ? "" : "s"} without exact GPS (view)`}
                </button>
                {showUnlocated && (
                  <ul className="mt-2 space-y-1.5">
                    {data.unlocated.slice(0, 10).map((signal) => (
                      <li key={signal.signal_id} className="rounded-md border border-border bg-surface-muted/30 p-2">
                        <span className="font-semibold text-foreground">{signal.source}</span>
                        {signal.location_text && <span className="ml-2 text-muted">({signal.location_text})</span>}
                        <p className="mt-0.5 line-clamp-1 text-foreground">{signal.content_text}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </div>

      {/* Merge Confirmation Dialog */}
      <Dialog
        open={Boolean(mergeTarget)}
        onClose={() => setMergeTarget(null)}
        title={mergeTarget?.incident ? `Merge into ${mergeTarget.incident.incident_ref}` : "Merge Cluster into One Incident"}
        footer={
          <div className="flex gap-2">
            <Button onClick={() => setMergeTarget(null)}>Cancel</Button>
            <Button variant="primary" busy={mergeBusy} onClick={confirmMerge}>
              Confirm Merge
            </Button>
          </div>
        }
      >
        {mergeTarget && (
          <div className="space-y-4 text-sm">
            <p className="text-muted">
              {mergeTarget.incident
                ? `Links ${mergeTarget.signalIds.length} selected alert(s) as MERGED into ${mergeTarget.incident.incident_ref} and adds an incident note.`
                : `Promotes the primary alert into ONE SUBMITTED incident and marks the other ${mergeTarget.signalIds.length - 1} alert(s) as MERGED.`}
            </p>
            {mergeError && <p className="text-xs font-medium text-critical">{mergeError}</p>}
            {!mergeTarget.incident && (
              <Field label="Target Scenario">
                {(id) => (
                  <Select id={id} value={mergeScenario} onChange={(e) => setMergeScenario(e.target.value)}>
                    {SCENARIO_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            <Field label="Merge Rationale">
              {(id) => (
                <Textarea
                  id={id}
                  rows={3}
                  value={mergeRationale}
                  onChange={(e) => setMergeRationale(e.target.value)}
                />
              )}
            </Field>
          </div>
        )}
      </Dialog>

      {/* Ignore Confirmation Dialog */}
      <Dialog
        open={Boolean(ignoreTarget)}
        onClose={() => setIgnoreTarget(null)}
        title={`Ignore Suggestion (${ignoreTarget?.label ?? ""})`}
        footer={
          <div className="flex gap-2">
            <Button onClick={() => setIgnoreTarget(null)}>Cancel</Button>
            <Button variant="danger" busy={ignoreBusy} onClick={confirmIgnore}>
              Ignore Merge
            </Button>
          </div>
        }
      >
        <div className="space-y-4 text-sm">
          <p className="text-muted">
            These alerts will not be grouped together again. The individual alerts remain PENDING in the queue below.
          </p>
          {ignoreError && <p className="text-xs font-medium text-critical">{ignoreError}</p>}
          <Field label="Reason">
            {(id) => (
              <Textarea
                id={id}
                rows={2}
                value={ignoreRationale}
                onChange={(e) => setIgnoreRationale(e.target.value)}
              />
            )}
          </Field>
        </div>
      </Dialog>
    </Card>
  );
}
