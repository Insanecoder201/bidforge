"use client";

import Link from "next/link";

const STEPS = [
  { num: 1, label: "1. PII Redaction", slug: "redaction" },
  { num: 2, label: "2. RAG Chat & Risks", slug: "chat" },
  { num: 3, label: "3-7. LangGraph & Sync", slug: "workflow" },
];

export function PhaseStepper({
  bidId,
  activeStep,
  showMetrics = false,
}: {
  bidId: number | string;
  activeStep: 1 | 2 | 3 | "metrics";
  showMetrics?: boolean;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
      <div className="flex flex-wrap items-center gap-2">
        {STEPS.map((step) => {
          const isActive = activeStep === step.num;
          return (
            <Link
              key={step.slug}
              href={`/bids/${bidId}/${step.slug}`}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                isActive
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {step.label}
            </Link>
          );
        })}
      </div>
      <Link
        href={`/bids/${bidId}/metrics`}
        className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
          activeStep === "metrics" || showMetrics
            ? "bg-emerald-600 text-white"
            : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
        }`}
      >
        Observability &amp; Metrics
      </Link>
    </div>
  );
}
