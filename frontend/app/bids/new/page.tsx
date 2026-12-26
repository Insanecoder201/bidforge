"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { UploadCloud } from "lucide-react";
import { apiFetch, BidSummary } from "@/lib/api";

export default function NewBidPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [clientName, setClientName] = useState("");
  const [domain, setDomain] = useState("healthcare");
  const [file, setFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !file) {
      setError("Please enter a bid name and select an RFP file.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const bid = await apiFetch<BidSummary>("/api/v1/bids", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          client_name: clientName.trim() || null,
          domain: domain.trim() || null,
        }),
      });

      const form = new FormData();
      form.append("file", file);
      await apiFetch(`/api/v1/bids/${bid.id}/documents`, {
        method: "POST",
        body: form,
      });

      router.push(`/bids/${bid.id}/redaction`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Create New RFP Bid</h1>
        <p className="text-sm text-slate-600">
          Your RFP will be scanned 100% locally for PII &amp; NDA terms before any text reaches an LLM.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
      >
        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </div>
        )}

        <div>
          <label className="block text-sm font-medium text-slate-700">Bid Project Name *</label>
          <input
            type="text"
            required
            placeholder="e.g. Warehouse Inventory Portal v3"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-sm font-medium text-slate-700">Client Name</label>
            <input
              type="text"
              placeholder="e.g. Acme Logistics"
              value={clientName}
              onChange={(e) => setClientName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700">
              Domain (for Calibration)
            </label>
            <select
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              <option value="healthcare">healthcare</option>
              <option value="fintech">fintech</option>
              <option value="logistics">logistics</option>
              <option value="ecommerce">ecommerce</option>
              <option value="general">general</option>
            </select>
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-700">
            RFP Document (.pdf, .docx, .txt, .md) *
          </label>
          <label className="mt-1 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-center hover:border-indigo-400">
            <UploadCloud className="h-8 w-8 text-indigo-500" />
            <span className="mt-2 text-sm font-medium text-slate-700">
              {file ? file.name : "Click to select an RFP document"}
            </span>
            <span className="mt-1 text-xs text-slate-500">Max 15 MB</span>
            <input
              type="file"
              accept=".pdf,.docx,.doc,.txt,.md"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {submitting ? "Uploading & Running Local PII Scan..." : "Create Bid & Scan PII"}
        </button>
      </form>
    </div>
  );
}
