"use client";

import Link from "next/link";
import { useState } from "react";

import { StatusBadge } from "@/components/badges";
import { Badge, Button, Card, Dialog, ErrorState, Field, LoadingRows, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { scenarioLabel, timeAgo } from "@/lib/format";

export interface ClusteredIncidentItem {
  incident_id: string;
  incident_ref: string;
  status: string;
  scenario: string;
  address_text: string | null;
  description_excerpt: string;
  people_affected: number;
  submitted_at: string;
  latitude: number | null;
  longitude: number | null;
  is_sos: boolean;
  can_merge: boolean;
}

export interface IncidentCluster {
  group_id: string;
  incident_ids: string[];
  size: number;
  scenario: string | null;
  centre: { latitude: number; longitude: number } | null;
  max_pairwise_distance_m: number | null;
  time_range: { start: string; end: string; span_minutes: number };
  top_score: number;
  total_people_affected: number;
  has_sos: boolean;
  reasons: string[];
  incidents: ClusteredIncidentItem[];
}

export interface IncidentClustersResponse {
  advisory: boolean;
  requires_human_review: boolean;
  rules: { radius_m: number; window_hours: number };
  clusters: IncidentCluster[];
  clusters_total: number;
}

export interface IncidentClusterFilters {
  radius_m: number;
  window_hours: number;
}

type ActionType = "MERGE" | "LINK" | "DISMISS";

const ACTION_HELP: Record<ActionType, string> = {
  MERGE: "Links selected duplicate reports to the primary incident and marks the unverified duplicates as REJECTED. No records are deleted.",
  LINK: "Records selected reports as linked duplicates of the primary incident while keeping their current workflow states.",
  DISMISS: "Marks these reports as separate events so they stop appearing together as a cluster.",
};

export function IncidentClustersPanel({
  data,
  error,
  loading,
  filters,
  onFiltersChange,
  onRetry,
  onActionComplete,
}: {
  data?: IncidentClustersResponse;
  error: string | null;
  loading: boolean;
  filters: IncidentClusterFilters;
  onFiltersChange: (next: IncidentClusterFilters) => void;
  onRetry: () => void;
  onActionComplete: () => void;
}) {
  const [selectedByCluster, setSelectedByCluster] = useState<Record<string, string[]>>({});
  const [primaryByCluster, setPrimaryByCluster] = useState<Record<string, string>>({});

  const [pending, setPending] = useState<{
    groupId: string;
    action: ActionType;
    primaryId: string;
    primaryRef: string;
    candidateIds: string[];
  } | null>(null);
  const [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const getSelected = (c: IncidentCluster) => selectedByCluster[c.group_id] ?? c.incident_ids;
  const getPrimary = (c: IncidentCluster, selected: string[]) => {
    const saved = primaryByCluster[c.group_id];
    if (saved && selected.includes(saved)) return saved;
    const preferred = c.incidents.find(
      (i) => selected.includes(i.incident_id) && !i.is_sos && i.status !== "SUBMITTED",
    ) ?? c.incidents.find((i) => selected.includes(i.incident_id) && !i.is_sos);
    return preferred?.incident_id ?? selected[0];
  };

  const toggleIncident = (groupId: string, allIds: string[], incidentId: string) => {
    const current = selectedByCluster[groupId] ?? allIds;
    const next = current.includes(incidentId) ? current.filter((id) => id !== incidentId) : [...current, incidentId];
    setSelectedByCluster((prev) => ({ ...prev, [groupId]: next }));
  };

  const openAction = (cluster: IncidentCluster, action: ActionType) => {
    const selected = getSelected(cluster);
    const primaryId = getPrimary(cluster, selected);
    const primaryObj = cluster.incidents.find((i) => i.incident_id === primaryId);
    const candidateIds = selected.filter((id) => id !== primaryId);
    setActionError(null);
    setRationale(
      action === "DISMISS"
        ? "Separate incidents"
        : `Same event reported across ${selected.length} citizen/SOS reports (${cluster.group_id})`,
    );
    setPending({
      groupId: cluster.group_id,
      action,
      primaryId,
      primaryRef: primaryObj?.incident_ref ?? "",
      candidateIds,
    });
  };

  const confirmAction = async () => {
    if (!pending) return;
    if (rationale.trim().length < 3) {
      setActionError("Enter a rationale of at least 3 characters.");
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      await api("incidents/clusters/decide", {
        method: "POST",
        body: {
          canonical_incident_id: pending.primaryId,
          candidate_ids: pending.candidateIds,
          action: pending.action,
          rationale: rationale.trim(),
        },
      });
      setPending(null);
      onActionComplete();
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "Failed to update incident cluster");
    } finally {
      setBusy(false);
    }
  };

  const clusters = data?.clusters ?? [];

  return (
    <Card
      className="mb-6"
      title="Related Incident Clusters"
      subtitle="Suggested groups of citizen and SOS reports describing the same disaster. Merge duplicates into one primary incident or ignore."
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
      {error && !data && <ErrorState message={error} onRetry={onRetry} />}
      {loading && !data && <LoadingRows rows={2} />}

      {data && clusters.length === 0 && (
        <p className="text-sm text-muted">
          No related open incident clusters found within {filters.radius_m / 1000} km and {filters.window_hours} h.
        </p>
      )}

      {clusters.length > 0 && (
        <div className="space-y-4">
          {clusters.map((cluster) => {
            const selected = getSelected(cluster);
            const primaryId = getPrimary(cluster, selected);
            const candidates = cluster.incidents.filter((i) => selected.includes(i.incident_id) && i.incident_id !== primaryId);
            const allCandidatesMergeable = candidates.length > 0 && candidates.every((c) => c.can_merge);

            return (
              <div key={cluster.group_id} className="rounded-xl border border-border bg-surface p-4 shadow-xs">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-foreground">
                        {cluster.group_id} · {cluster.size} related reports
                      </span>
                      {cluster.scenario && <Badge tone="info">{scenarioLabel[cluster.scenario] ?? cluster.scenario}</Badge>}
                      {cluster.has_sos && <Badge tone="high">Includes SOS</Badge>}
                      <span className="text-xs text-muted">
                        {cluster.max_pairwise_distance_m !== null ? `${cluster.max_pairwise_distance_m} m spread · ` : ""}
                        {cluster.time_range.span_minutes} min span · Match {Math.round(cluster.top_score * 100)}%
                      </span>
                    </div>
                    <p className="text-xs text-muted">{cluster.reasons.join(" · ")}</p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {allCandidatesMergeable && (
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={candidates.length < 1}
                        onClick={() => openAction(cluster, "MERGE")}
                      >
                        Merge ({candidates.length}) into Primary
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant={allCandidatesMergeable ? "secondary" : "primary"}
                      disabled={candidates.length < 1}
                      onClick={() => openAction(cluster, "LINK")}
                    >
                      Link ({candidates.length})
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={candidates.length < 1}
                      onClick={() => openAction(cluster, "DISMISS")}
                    >
                      Ignore
                    </Button>
                  </div>
                </div>

                <div className="mt-3 grid gap-2 md:grid-cols-2">
                  {cluster.incidents.map((inc) => {
                    const isChecked = selected.includes(inc.incident_id);
                    const isPrimary = primaryId === inc.incident_id;
                    return (
                      <div
                        key={inc.incident_id}
                        className={`rounded-lg border p-3 text-xs transition ${
                          isChecked ? "border-sky-500/50 bg-surface-muted/40" : "border-border opacity-55"
                        }`}
                      >
                        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                          <label className="flex cursor-pointer items-center gap-2">
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => toggleIncident(cluster.group_id, cluster.incident_ids, inc.incident_id)}
                            />
                            <Link href={`/dm/incidents/${inc.incident_id}`} className="font-mono text-xs font-semibold text-info hover:underline">
                              {inc.incident_ref}
                            </Link>
                            <StatusBadge status={inc.status} />
                            {inc.is_sos && <Badge tone="critical">SOS</Badge>}
                            <span className="text-muted">{timeAgo(inc.submitted_at)}</span>
                          </label>
                          {isChecked && (
                            <label className="flex cursor-pointer items-center gap-1 text-[11px] text-muted">
                              <input
                                type="radio"
                                name={`primary-inc-${cluster.group_id}`}
                                checked={isPrimary}
                                onChange={() => setPrimaryByCluster((p) => ({ ...p, [cluster.group_id]: inc.incident_id }))}
                              />
                              Primary
                            </label>
                          )}
                        </div>

                        <p className="line-clamp-2 text-sm text-foreground">{inc.description_excerpt}</p>
                        <p className="mt-1 text-[11px] text-muted">
                          {inc.address_text ?? "No address"}
                          {inc.latitude !== null && inc.longitude !== null
                            ? ` · ${Number(inc.latitude).toFixed(4)}, ${Number(inc.longitude).toFixed(4)}`
                            : ""}
                        </p>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Dialog
        open={pending !== null}
        onClose={() => setPending(null)}
        title={
          pending
            ? `${pending.action === "MERGE" ? "Merge" : pending.action === "LINK" ? "Link" : "Ignore"} Cluster ${pending.groupId}`
            : ""
        }
        footer={
          <div className="flex gap-2">
            <Button onClick={() => setPending(null)}>Cancel</Button>
            <Button
              variant={pending?.action === "DISMISS" ? "danger" : "primary"}
              busy={busy}
              onClick={confirmAction}
            >
              Confirm
            </Button>
          </div>
        }
      >
        {pending && (
          <div className="space-y-4 text-sm">
            <p className="text-muted">
              {pending.action === "DISMISS"
                ? ACTION_HELP.DISMISS
                : `${ACTION_HELP[pending.action]} Primary incident: ${pending.primaryRef}.`}
            </p>
            {actionError && <p className="text-xs font-medium text-critical">{actionError}</p>}
            <Field label="Rationale">
              {(id) => (
                <Textarea
                  id={id}
                  rows={3}
                  value={rationale}
                  onChange={(e) => setRationale(e.target.value)}
                  maxLength={2000}
                />
              )}
            </Field>
          </div>
        )}
      </Dialog>
    </Card>
  );
}
