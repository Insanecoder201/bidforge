"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { FileText, Plus, ArrowRight } from "lucide-react";
import { apiFetch, BidSummary } from "@/lib/api";

function phaseRoute(bid: BidSummary): string {
  if (bid.current_phase <= 1) return `/bids/${bid.id}/redaction`;
  if (bid.current_phase === 2) return `/bids/${bid.id}/chat`;
  return `/bids/${bid.id}/workflow`;
}

export default function DashboardPage() {
  const [bids, setBids] = useState<BidSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<BidSummary[]>("/api/v1/bids")
      .then(setBids)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">RFP Bid Dashboard</h1>
          <p className="text-sm text-slate-600">
            Upload a client RFP to scrub PII locally, detect risks via Hybrid RAG, and generate calibrated bids.
          </p>
        </div>
        <Link
          href="/bids/new"
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-xs hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          New RFP Bid
        </Link>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          Could not reach backend API ({error}). Make sure FastAPI is running on port 8000.
        </div>
      )}

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-36 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
      ) : bids.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <FileText className="mx-auto h-10 w-10 text-slate-400" />
          <h2 className="mt-3 text-base font-semibold text-slate-900">No bids yet</h2>
          <p className="mt-1 text-sm text-slate-500">
            Create your first bid project and upload an RFP (PDF, DOCX, or TXT).
          </p>
          <Link
            href="/bids/new"
            className="mt-4 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            Upload RFP
          </Link>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {bids.map((b) => (
            <Link
              key={b.id}
              href={phaseRoute(b)}
              className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-indigo-300 hover:shadow-sm"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="font-semibold text-slate-900 group-hover:text-indigo-600">
                    {b.name}
                  </h3>
                  <span className="shrink-0 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
                    Phase {b.current_phase}: {b.phase}
                  </span>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {b.client_name || "No client"} · {b.domain || "general"}
                </p>
                {b.document_filename && (
                  <p className="mt-3 flex items-center gap-1.5 truncate text-xs text-slate-600">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    {b.document_filename}
                  </p>
                )}
              </div>
              <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs font-medium text-indigo-600">
                <span>Open workspace</span>
                <ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" />
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
