"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PhaseStepper } from "@/components/phase-stepper";
import { apiFetch } from "@/lib/api";

interface MetricsPayload {
  token_usage: {
    total_tokens: number;
    total_cost_usd: number;
    budget_ceiling_usd: number;
    has_estimated_tokens: boolean;
    by_phase: { phase: string; input_tokens: number; output_tokens: number; cost_usd: number }[];
  };
  latency: {
    by_node: { node: string; count: number; p50_ms: number; p95_ms: number }[];
  };
  retrieval: {
    queries: { phase: string; n_retrieved: number; n_reranked: number; top_score: number }[];
  };
  quality: {
    groundedness: { score: number; reasoning: string | null }[];
    calibration: {
      calibration_factor: number;
      calibration_samples: number;
      calibration_bucket: string;
    };
  };
  errors_and_guardrails: {
    errors: { phase: string | null; error_type: string; message: string }[];
    guardrails: { layer: number; trigger: string; score: number | null; created_at: string }[];
  };
}

export default function MetricsDashboardPage() {
  const params = useParams<{ id: string }>();
  const bidId = Number(params.id);
  const [data, setData] = useState<MetricsPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<MetricsPayload>(`/api/v1/bids/${bidId}/metrics`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load metrics"));
  }, [bidId]);

  return (
    <div className="space-y-6">
      <PhaseStepper bidId={bidId} activeStep="metrics" showMetrics />

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {!data ? (
        <div className="py-12 text-center text-sm text-slate-500">Loading telemetry...</div>
      ) : (
        <>
          {/* Top KPI Cards */}
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="text-xs text-slate-500">Total Cost vs. Cap</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">
                ${data.token_usage.total_cost_usd.toFixed(4)}
              </div>
              <div className="text-xs text-slate-500">
                Ceiling: ${data.token_usage.budget_ceiling_usd.toFixed(2)}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="text-xs text-slate-500">Exact Tokens Used</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">
                {data.token_usage.total_tokens.toLocaleString()}
              </div>
              <div className="text-xs text-emerald-600">
                {data.token_usage.has_estimated_tokens ? "Includes estimates" : "100% exact usage"}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="text-xs text-slate-500">Calibration Multiplier</div>
              <div className="mt-1 text-2xl font-bold text-indigo-700">
                {data.quality.calibration.calibration_factor}x
              </div>
              <div className="text-xs text-slate-500">
                {data.quality.calibration.calibration_bucket} (
                {data.quality.calibration.calibration_samples} samples)
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="text-xs text-slate-500">Guardrail Triggers</div>
              <div className="mt-1 text-2xl font-bold text-amber-600">
                {data.errors_and_guardrails.guardrails.length}
              </div>
              <div className="text-xs text-slate-500">
                Errors: {data.errors_and_guardrails.errors.length}
              </div>
            </div>
          </div>

          {/* Charts */}
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">
                Node Latency P50 / P95 (ms)
              </h2>
              {data.latency.by_node.length === 0 ? (
                <p className="py-10 text-center text-xs text-slate-500">No latency logs yet.</p>
              ) : (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.latency.by_node}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="node" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="p50_ms" name="P50 (ms)" fill="#4f46e5" />
                      <Bar dataKey="p95_ms" name="P95 (ms)" fill="#94a3b8" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">
                Token Cost by Phase (USD)
              </h2>
              {data.token_usage.by_phase.length === 0 ? (
                <p className="py-10 text-center text-xs text-slate-500">No token logs yet.</p>
              ) : (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.token_usage.by_phase}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="phase" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="cost_usd" name="Cost (USD)" fill="#10b981" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>

          {/* Guardrail Audit Table */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Guardrail Audit Log</h2>
            {data.errors_and_guardrails.guardrails.length === 0 ? (
              <p className="text-xs text-slate-500">No guardrail triggers recorded for this bid.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-600">
                    <tr>
                      <th className="px-3 py-2">Layer</th>
                      <th className="px-3 py-2">Trigger</th>
                      <th className="px-3 py-2">Score</th>
                      <th className="px-3 py-2">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.errors_and_guardrails.guardrails.map((g, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-2 font-mono">Layer {g.layer}</td>
                        <td className="px-3 py-2 font-medium text-amber-700">{g.trigger}</td>
                        <td className="px-3 py-2">{g.score ?? "—"}</td>
                        <td className="px-3 py-2 text-slate-500">{g.created_at}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
