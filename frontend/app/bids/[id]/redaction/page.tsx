"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ShieldCheck, RefreshCw, ArrowRight } from "lucide-react";
import { PhaseStepper } from "@/components/phase-stepper";
import { apiFetch, RedactionDecision } from "@/lib/api";

export default function RedactionReviewPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const bidId = Number(params.id);

  const [items, setItems] = useState<RedactionDecision[]>([]);
  const [decisions, setDecisions] = useState<Record<number, boolean>>({});
  const [filter, setFilter] = useState<"all" | "redact" | "keep">("all");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadDetections = useCallback(async () => {
    try {
      const data = await apiFetch<RedactionDecision[]>(
        `/api/v1/bids/${bidId}/redaction-decisions`,
      );
      setItems(data);
      setDecisions((prev) => {
        const next: Record<number, boolean> = { ...prev };
        for (const d of data) {
          if (!(d.id in next)) {
            // Default: redact unless explicitly overridden
            next[d.id] = !d.overridden;
          }
        }
        return next;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load detections");
    } finally {
      setLoading(false);
    }
  }, [bidId]);

  useEffect(() => {
    loadDetections();
  }, [loadDetections]);

  function toggleDecision(id: number) {
    setDecisions((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  async function handleProceed() {
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        decisions: items.map((d) => ({
          detection_id: d.id,
          confirmed: decisions[d.id] ?? true,
        })),
      };
      await apiFetch(`/api/v1/bids/${bidId}/redaction-decisions`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      router.push(`/bids/${bidId}/chat`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to apply redactions");
      setSubmitting(false);
    }
  }

  const redactCount = items.filter((d) => decisions[d.id] ?? true).length;
  const keepCount = items.length - redactCount;

  const filtered = items.filter((d) => {
    const willRedact = decisions[d.id] ?? true;
    if (filter === "redact") return willRedact;
    if (filter === "keep") return !willRedact;
    return true;
  });

  return (
    <div>
      <PhaseStepper bidId={bidId} activeStep={1} />

      <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              <h1 className="text-xl font-bold text-slate-900">
                Phase 1: Local PII &amp; NDA Redaction Review
              </h1>
            </div>
            <p className="mt-1 text-sm text-slate-600">
              Detected 100% locally via Presidio, E.164 phone parser &amp; header rules. Zero raw PII was sent to any LLM.
            </p>
          </div>
          <button
            type="button"
            onClick={loadDetections}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh Scan
          </button>
        </div>

        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
          <div className="flex items-center gap-2 text-sm">
            <span className="font-semibold text-slate-900">{items.length} detections</span>
            <span className="text-slate-400">·</span>
            <span className="text-rose-600">{redactCount} will redact</span>
            <span className="text-slate-400">·</span>
            <span className="text-emerald-600">{keepCount} kept</span>
          </div>

          <div className="flex gap-1.5">
            {(["all", "redact", "keep"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setFilter(tab)}
                className={`rounded-md px-3 py-1 text-xs font-medium capitalize ${
                  filter === tab
                    ? "bg-indigo-600 text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="py-10 text-center text-sm text-slate-500">Loading PII detections...</div>
        ) : filtered.length === 0 ? (
          <div className="py-10 text-center text-sm text-slate-500">
            No PII detections in this view. Click &ldquo;Refresh Scan&rdquo; if upload just finished, or proceed directly.
          </div>
        ) : (
          <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {filtered.map((d) => {
              const willRedact = decisions[d.id] ?? true;
              return (
                <div
                  key={d.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-700">
                      {d.pii_type}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-xs ${
                        willRedact
                          ? "bg-rose-50 text-rose-700 line-through"
                          : "bg-emerald-50 text-emerald-700"
                      }`}
                    >
                      {d.text_original}
                    </span>
                    <span className="text-slate-400">→</span>
                    <span className="font-mono text-xs text-slate-600">{d.text_replacement}</span>
                  </div>

                  <div className="flex items-center gap-3">
                    <span className="text-xs text-slate-500">
                      {d.detection_method} · {Math.round(d.confidence * 100)}%
                    </span>
                    <button
                      type="button"
                      onClick={() => toggleDecision(d.id)}
                      className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                        willRedact
                          ? "bg-rose-100 text-rose-800 hover:bg-rose-200"
                          : "bg-emerald-100 text-emerald-800 hover:bg-emerald-200"
                      }`}
                    >
                      {willRedact ? "Redact" : "Keep"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="flex items-center justify-end border-t border-slate-100 pt-4">
          <button
            type="button"
            disabled={submitting}
            onClick={handleProceed}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {submitting ? "Redacting & Indexing to ChromaDB..." : "Approve Redactions & Proceed"}
            <ArrowRight className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
