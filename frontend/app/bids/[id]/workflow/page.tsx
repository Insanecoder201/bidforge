"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  CheckCircle2,
  Cpu,
  DollarSign,
  GitBranch,
  Layers,
  Pencil,
  RefreshCw,
  Save,
  Trash2,
  Users,
} from "lucide-react";
import { PhaseStepper } from "@/components/phase-stepper";
import { apiFetch } from "@/lib/api";

interface Deliverable {
  id: string;
  title: string;
  label: string;
  description: string;
}

interface Architecture {
  frontend: string[];
  backend: string[];
  database: string[];
  infra: string[];
  rationale: string;
}

interface StaffMember {
  consultant_id: number;
  name: string;
  role: string;
  hourly_rate_usd: number;
  matched_skills: string[];
  effective_availability_pct: number;
  allocation_pct: number;
  github_handle: string | null;
}

interface WorkstreamEst {
  title: string;
  category: string;
  raw_hours: number;
  calibrated_hours: number;
  story_points: number;
  confidence_low_hrs: number;
  confidence_high_hrs: number;
}

interface EstimatePayload {
  workstreams: WorkstreamEst[];
  raw_total_hours: number;
  total_hours: number;
  total_points: number;
  blended_hourly_rate_usd: number;
  estimated_bid_usd: number;
  calibration_factor: number;
  calibration_samples: number;
  calibration_bucket: string;
}

interface WBSEpic {
  id: number;
  title: string;
  estimated_points: number;
  actual_points: number | null;
  estimated_hours: number;
  actual_hours: number | null;
  sync_status: string;
  tracker_ref: string | null;
  tracker_url: string | null;
  remote_state: string | null;
  tasks: {
    id: number;
    title: string;
    estimated_points: number;
    actual_points: number | null;
    labels: string[];
    assignees: string[];
    sync_status: string;
    tracker_ref: string | null;
    tracker_url: string | null;
    remote_state: string | null;
  }[];
}

export default function WorkflowPhasesPage() {
  const params = useParams<{ id: string }>();
  const bidId = Number(params.id);

  const [deliverables, setDeliverables] = useState<Deliverable[]>([]);
  const [editingDeliv, setEditingDeliv] = useState(false);

  const [arch, setArch] = useState<Architecture | null>(null);
  const [approvedCatalog, setApprovedCatalog] = useState<Record<string, string[]>>({});
  const [editingArch, setEditingArch] = useState(false);

  const [staffing, setStaffing] = useState<{ members: StaffMember[]; rationale?: string } | null>(null);
  const [allConsultants, setAllConsultants] = useState<StaffMember[]>([]);
  const [selectedAddId, setSelectedAddId] = useState<string>("");
  const [editingStaff, setEditingStaff] = useState(false);

  const [estimates, setEstimates] = useState<EstimatePayload | null>(null);
  const [editingEst, setEditingEst] = useState(false);

  const [epics, setEpics] = useState<WBSEpic[]>([]);
  const [repoOverride, setRepoOverride] = useState("");
  const [syncResult, setSyncResult] = useState<string | null>(null);
  const [busyPhase, setBusyPhase] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWorkflow = useCallback(async () => {
    try {
      const state = await apiFetch<{
        deliverables: Deliverable[];
        architecture: Architecture | null;
        staffing: { members: StaffMember[]; rationale?: string } | null;
        bid_estimates: EstimatePayload | null;
      }>(`/api/v1/bids/${bidId}/workflow-state`);
      if (state.deliverables?.length) setDeliverables(state.deliverables);
      if (state.architecture) setArch(state.architecture);
      if (state.staffing) setStaffing(state.staffing);
      if (state.bid_estimates) setEstimates(state.bid_estimates);
    } catch {
      // ignore initial load error
    }
    try {
      const epData = await apiFetch<WBSEpic[]>(`/api/v1/bids/${bidId}/epics`);
      setEpics(epData);
    } catch {
      // ignore
    }
    try {
      const cat = await apiFetch<Record<string, string[]>>("/api/v1/architectures/approved");
      setApprovedCatalog(cat);
    } catch {
      // ignore
    }
    try {
      const bench = await apiFetch<StaffMember[]>("/api/v1/consultants");
      setAllConsultants(bench);
    } catch {
      // ignore
    }
  }, [bidId]);

  useEffect(() => {
    loadWorkflow();
  }, [loadWorkflow]);

  async function runStep(label: string, fn: () => Promise<void>) {
    setBusyPhase(label);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : `${label} failed`);
    } finally {
      setBusyPhase(null);
    }
  }

  return (
    <div className="space-y-6">
      <PhaseStepper bidId={bidId} activeStep={3} />

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {/* Phase 3: Deliverables */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-5 w-5 text-indigo-600" />
            <h2 className="font-semibold text-slate-900">Phase 3: Deliverable Workstreams</h2>
          </div>
          <div className="flex items-center gap-2">
            {deliverables.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  if (editingDeliv) {
                    runStep("save_deliv", async () => {
                      await apiFetch(`/api/v1/bids/${bidId}/deliverables`, {
                        method: "PATCH",
                        body: JSON.stringify({ deliverables }),
                      });
                      setEditingDeliv(false);
                    });
                  } else {
                    setEditingDeliv(true);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {editingDeliv ? <Save className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                {editingDeliv ? "Save Changes" : "Edit"}
              </button>
            )}
            <button
              type="button"
              disabled={busyPhase !== null}
              onClick={() =>
                runStep("deliverables", async () => {
                  const res = await apiFetch<{ deliverables: Deliverable[] }>(
                    `/api/v1/bids/${bidId}/deliverables`,
                    { method: "POST" },
                  );
                  setDeliverables(res.deliverables);
                  setEditingDeliv(false);
                })
              }
              className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {busyPhase === "deliverables" ? "Extracting..." : "Run Phase 3"}
            </button>
          </div>
        </div>

        {deliverables.length > 0 && (
          <div className="grid gap-2 sm:grid-cols-2">
            {deliverables.map((d, idx) => (
              <div key={d.id} className="rounded-lg border border-slate-200 p-3 text-xs space-y-1.5">
                {editingDeliv ? (
                  <>
                    <div className="flex gap-1.5">
                      <input
                        value={d.title}
                        onChange={(e) =>
                          setDeliverables((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, title: e.target.value } : x)),
                          )
                        }
                        className="flex-1 rounded border border-slate-300 px-2 py-1 font-semibold"
                      />
                      <input
                        value={d.label}
                        onChange={(e) =>
                          setDeliverables((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)),
                          )
                        }
                        className="w-20 rounded border border-slate-300 px-2 py-1 font-mono"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setDeliverables((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="text-rose-600 hover:text-rose-800"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <textarea
                      rows={2}
                      value={d.description}
                      onChange={(e) =>
                        setDeliverables((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, description: e.target.value } : x,
                          ),
                        )
                      }
                      className="w-full rounded border border-slate-300 px-2 py-1"
                    />
                  </>
                ) : (
                  <>
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900">{d.title}</span>
                      <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[10px] text-indigo-700">
                        {d.label}
                      </span>
                    </div>
                    <p className="text-slate-600">{d.description}</p>
                  </>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Phase 4: Reference Architecture */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-indigo-600" />
            <h2 className="font-semibold text-slate-900">
              Phase 4: Reference Architecture (ReAct + Approved Catalog)
            </h2>
          </div>
          <div className="flex items-center gap-2">
            {arch && (
              <button
                type="button"
                onClick={() => {
                  if (editingArch) {
                    runStep("save_arch", async () => {
                      const saved = await apiFetch<Architecture>(
                        `/api/v1/bids/${bidId}/architecture`,
                        { method: "PATCH", body: JSON.stringify(arch) },
                      );
                      setArch(saved);
                      setEditingArch(false);
                    });
                  } else {
                    setEditingArch(true);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {editingArch ? <Save className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                {editingArch ? "Save Changes" : "Edit"}
              </button>
            )}
            <button
              type="button"
              disabled={busyPhase !== null}
              onClick={() =>
                runStep("architecture", async () => {
                  const res = await apiFetch<Architecture>(
                    `/api/v1/bids/${bidId}/architecture`,
                    { method: "POST" },
                  );
                  setArch(res);
                  setEditingArch(false);
                })
              }
              className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {busyPhase === "architecture" ? "Reasoning..." : "Run Phase 4"}
            </button>
          </div>
        </div>
        {arch && (
          <div className="space-y-3 text-xs">
            <div className="grid gap-3 sm:grid-cols-4">
              {(["frontend", "backend", "database", "infra"] as const).map((layer) => (
                <div key={layer} className="rounded-lg bg-slate-50 p-3">
                  <div className="font-semibold uppercase text-slate-500">{layer}</div>
                  {editingArch ? (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {(approvedCatalog[layer] || []).map((tech) => {
                        const selected = arch[layer].includes(tech);
                        return (
                          <button
                            key={tech}
                            type="button"
                            onClick={() =>
                              setArch({
                                ...arch,
                                [layer]: selected
                                  ? arch[layer].filter((t) => t !== tech)
                                  : [...arch[layer], tech],
                              })
                            }
                            className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                              selected
                                ? "bg-indigo-600 text-white"
                                : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
                            }`}
                          >
                            {tech}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <ul className="mt-1.5 space-y-1 font-medium text-slate-800">
                      {arch[layer].map((t) => (
                        <li key={t}>• {t}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
            {editingArch ? (
              <textarea
                rows={2}
                value={arch.rationale}
                onChange={(e) => setArch({ ...arch, rationale: e.target.value })}
                className="w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            ) : (
              <p className="text-slate-600">{arch.rationale}</p>
            )}
          </div>
        )}
      </section>

      {/* Phase 5: Bench Staffing */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Users className="h-5 w-5 text-indigo-600" />
            <h2 className="font-semibold text-slate-900">Phase 5: Bench &amp; Staffing Plan</h2>
          </div>
          <div className="flex items-center gap-2">
            {staffing && (
              <button
                type="button"
                onClick={() => {
                  if (editingStaff) {
                    runStep("save_staff", async () => {
                      const saved = await apiFetch<{ members: StaffMember[]; rationale?: string }>(
                        `/api/v1/bids/${bidId}/staffing`,
                        { method: "PATCH", body: JSON.stringify(staffing) },
                      );
                      setStaffing(saved);
                      setEditingStaff(false);
                    });
                  } else {
                    setEditingStaff(true);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {editingStaff ? <Save className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                {editingStaff ? "Save Changes" : "Edit"}
              </button>
            )}
            <button
              type="button"
              disabled={busyPhase !== null}
              onClick={() =>
                runStep("staffing", async () => {
                  const res = await apiFetch<{ members: StaffMember[]; rationale?: string }>(
                    `/api/v1/bids/${bidId}/staffing`,
                    { method: "POST" },
                  );
                  setStaffing(res);
                  setEditingStaff(false);
                })
              }
              className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {busyPhase === "staffing" ? "Matching..." : "Run Phase 5"}
            </button>
          </div>
        </div>
        {staffing && (
          <div className="space-y-2 text-xs">
            <div className="grid gap-2 sm:grid-cols-2">
              {staffing.members.map((m, idx) => (
                <div key={m.consultant_id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex items-center justify-between font-semibold text-slate-900">
                    <span>{m.name}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-emerald-700">${m.hourly_rate_usd}/hr</span>
                      {editingStaff && (
                        <button
                          type="button"
                          onClick={() =>
                            setStaffing({
                              ...staffing,
                              members: staffing.members.filter((_, i) => i !== idx),
                            })
                          }
                          className="text-rose-600 hover:text-rose-800"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-slate-500">
                    <span>
                      {m.role} · Avail: {m.effective_availability_pct}% · Alloc:
                    </span>
                    {editingStaff ? (
                      <input
                        type="number"
                        min={10}
                        max={100}
                        value={m.allocation_pct}
                        onChange={(e) =>
                          setStaffing({
                            ...staffing,
                            members: staffing.members.map((x, i) =>
                              i === idx ? { ...x, allocation_pct: Number(e.target.value) } : x,
                            ),
                          })
                        }
                        className="w-16 rounded border border-slate-300 px-1.5 py-0.5 text-slate-900"
                      />
                    ) : (
                      <span>{m.allocation_pct}%</span>
                    )}
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {m.matched_skills.map((s) => (
                      <span key={s} className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px]">
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
            {editingStaff && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-2.5">
                <select
                  value={selectedAddId}
                  onChange={(e) => setSelectedAddId(e.target.value)}
                  className="flex-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                >
                  <option value="">Select consultant from bench...</option>
                  {allConsultants
                    .filter(
                      (c) => !staffing.members.some((m) => m.consultant_id === c.consultant_id),
                    )
                    .map((c) => (
                      <option key={c.consultant_id} value={String(c.consultant_id)}>
                        {c.name} — {c.role} (${c.hourly_rate_usd}/hr · {c.effective_availability_pct}% avail)
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  disabled={!selectedAddId}
                  onClick={() => {
                    const found = allConsultants.find(
                      (c) => String(c.consultant_id) === selectedAddId,
                    );
                    if (!found) return;
                    setStaffing({
                      ...staffing,
                      members: [...staffing.members, found],
                    });
                    setSelectedAddId("");
                  }}
                  className="rounded-md bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-40"
                >
                  + Add
                </button>
              </div>
            )}
            {editingStaff ? (
              <textarea
                rows={2}
                value={staffing.rationale || ""}
                onChange={(e) => setStaffing({ ...staffing, rationale: e.target.value })}
                placeholder="Staffing rationale (auto-refreshes if left unchanged when team changes)"
                className="w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            ) : (
              staffing.rationale && <p className="text-slate-600">{staffing.rationale}</p>
            )}
          </div>
        )}
      </section>

      {/* Phase 6: Calibrated Bid Estimation */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <DollarSign className="h-5 w-5 text-emerald-600" />
            <h2 className="font-semibold text-slate-900">Phase 6: Calibrated Bid Estimation</h2>
          </div>
          <div className="flex items-center gap-2">
            {estimates && (
              <button
                type="button"
                onClick={() => {
                  if (editingEst) {
                    runStep("save_est", async () => {
                      const saved = await apiFetch<EstimatePayload>(
                        `/api/v1/bids/${bidId}/estimate`,
                        {
                          method: "PATCH",
                          body: JSON.stringify({
                            workstreams: estimates.workstreams,
                            blended_hourly_rate_usd: estimates.blended_hourly_rate_usd,
                          }),
                        },
                      );
                      setEstimates(saved);
                      setEditingEst(false);
                    });
                  } else {
                    setEditingEst(true);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {editingEst ? <Save className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                {editingEst ? "Save & Recalculate" : "Edit Hours"}
              </button>
            )}
            <button
              type="button"
              disabled={busyPhase !== null}
              onClick={() =>
                runStep("estimate", async () => {
                  const res = await apiFetch<EstimatePayload>(
                    `/api/v1/bids/${bidId}/estimate`,
                    { method: "POST" },
                  );
                  setEstimates(res);
                  setEditingEst(false);
                })
              }
              className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {busyPhase === "estimate" ? "Estimating..." : "Run Phase 6"}
            </button>
          </div>
        </div>

        {estimates && (
          <div className="space-y-3 text-xs">
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-lg bg-emerald-50 p-3">
                <div className="text-emerald-700">Calibrated Bid Price</div>
                <div className="mt-1 text-lg font-bold text-emerald-900">
                  ${estimates.estimated_bid_usd.toLocaleString()}
                </div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-slate-500">Calibrated vs. Raw Hours</div>
                <div className="mt-1 text-lg font-bold text-slate-900">
                  {estimates.total_hours}h{" "}
                  <span className="text-xs font-normal text-slate-500">
                    (raw {estimates.raw_total_hours}h)
                  </span>
                </div>
              </div>
              <div className="rounded-lg bg-indigo-50 p-3">
                <div className="text-indigo-700">Calibration Multiplier</div>
                <div className="mt-1 text-lg font-bold text-indigo-900">
                  {estimates.calibration_factor}x
                </div>
                <div className="text-[10px] text-indigo-600">
                  {estimates.calibration_bucket} ({estimates.calibration_samples} samples)
                </div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-slate-500">Blended Team Rate</div>
                <div className="mt-1 text-lg font-bold text-slate-900">
                  ${estimates.blended_hourly_rate_usd}/hr
                </div>
              </div>
            </div>

            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-3 py-2">Workstream</th>
                    <th className="px-3 py-2">Raw</th>
                    <th className="px-3 py-2">Calibrated</th>
                    <th className="px-3 py-2">Range (Low–High)</th>
                    <th className="px-3 py-2">Points</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {estimates.workstreams.map((w, i) => (
                    <tr key={i}>
                      <td className="px-3 py-2 font-medium text-slate-900">{w.title}</td>
                      <td className="px-3 py-2">{w.raw_hours}h</td>
                      <td className="px-3 py-2 font-semibold text-indigo-700">
                        {editingEst ? (
                          <input
                            type="number"
                            step="0.5"
                            value={w.calibrated_hours}
                            onChange={(e) =>
                              setEstimates({
                                ...estimates,
                                workstreams: estimates.workstreams.map((x, idx) =>
                                  idx === i ? { ...x, calibrated_hours: Number(e.target.value) } : x,
                                ),
                              })
                            }
                            className="w-20 rounded border border-slate-300 px-1.5 py-0.5 text-slate-900"
                          />
                        ) : (
                          `${w.calibrated_hours}h`
                        )}
                      </td>
                      <td className="px-3 py-2 text-slate-500">
                        {w.confidence_low_hrs}–{w.confidence_high_hrs}h
                      </td>
                      <td className="px-3 py-2">
                        {editingEst ? (
                          <input
                            type="number"
                            value={w.story_points}
                            onChange={(e) =>
                              setEstimates({
                                ...estimates,
                                workstreams: estimates.workstreams.map((x, idx) =>
                                  idx === i ? { ...x, story_points: Number(e.target.value) } : x,
                                ),
                              })
                            }
                            className="w-16 rounded border border-slate-300 px-1.5 py-0.5 text-slate-900"
                          />
                        ) : (
                          `${w.story_points} pts`
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Phase 7: WBS Epics & FastMCP GitHub Sync */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <GitBranch className="h-5 w-5 text-indigo-600" />
            <h2 className="font-semibold text-slate-900">
              Phase 7: WBS Epics &amp; GitHub FastMCP Sync
            </h2>
          </div>
          <button
            type="button"
            disabled={busyPhase !== null}
            onClick={() =>
              runStep("epics", async () => {
                await apiFetch(`/api/v1/bids/${bidId}/epics`, { method: "POST" });
                await loadWorkflow();
              })
            }
            className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {busyPhase === "epics" ? "Generating WBS..." : "Generate WBS Epics"}
          </button>
        </div>

        {epics.length > 0 && (
          <>
            <div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-3">
              <input
                type="text"
                placeholder="Optional repo override (owner/repo)"
                value={repoOverride}
                onChange={(e) => setRepoOverride(e.target.value)}
                className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                disabled={busyPhase !== null}
                onClick={() =>
                  runStep("sync", async () => {
                    const res = await apiFetch<Record<string, unknown>>(
                      `/api/v1/bids/${bidId}/sync`,
                      {
                        method: "POST",
                        body: JSON.stringify({ repo: repoOverride.trim() || null }),
                      },
                    );
                    setSyncResult(JSON.stringify(res));
                    await loadWorkflow();
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Sync to GitHub
              </button>
              <button
                type="button"
                disabled={busyPhase !== null}
                onClick={() =>
                  runStep("pull", async () => {
                    const res = await apiFetch<Record<string, unknown>>(
                      `/api/v1/bids/${bidId}/sync/pull`,
                      {
                        method: "POST",
                        body: JSON.stringify({ repo: repoOverride.trim() || null }),
                      },
                    );
                    setSyncResult(JSON.stringify(res));
                    await loadWorkflow();
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Pull Actuals
              </button>
            </div>

            {syncResult && (
              <div className="rounded-md bg-emerald-50 px-3 py-2 font-mono text-xs text-emerald-800">
                {syncResult}
              </div>
            )}

            <div className="space-y-3">
              {epics.map((ep) => (
                <div key={ep.id} className="rounded-lg border border-slate-200 p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-900">{ep.title}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-slate-500">
                        {ep.estimated_hours}h · est {ep.estimated_points} pts
                        {ep.actual_points !== null && ep.actual_points > 0
                          ? ` · actual ${ep.actual_points} pts`
                          : ""}
                      </span>
                      {ep.remote_state && (
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            ep.remote_state === "closed"
                              ? "bg-emerald-100 text-emerald-700"
                              : "bg-amber-50 text-amber-700"
                          }`}
                        >
                          {ep.remote_state}
                        </span>
                      )}
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px]">
                        {ep.tracker_ref || ep.sync_status}
                      </span>
                    </div>
                  </div>
                  <ul className="mt-2 space-y-1 border-t border-slate-100 pt-2">
                    {ep.tasks.map((t) => (
                      <li key={t.id} className="flex items-center justify-between text-slate-700">
                        <span>• {t.title}</span>
                        <span className="flex items-center gap-2 font-mono text-[10px] text-slate-500">
                          <span>
                            est {t.estimated_points} pts
                            {t.remote_state === "closed" && t.actual_points !== null
                              ? ` · actual ${t.actual_points} pts`
                              : ""}
                          </span>
                          {t.remote_state && (
                            <span
                              className={`rounded px-1.5 py-0.5 font-sans ${
                                t.remote_state === "closed"
                                  ? "bg-emerald-100 text-emerald-700"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {t.remote_state}
                            </span>
                          )}
                          <span>{t.tracker_ref || t.sync_status}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
