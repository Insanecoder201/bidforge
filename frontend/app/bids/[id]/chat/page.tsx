"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  ArrowRight,
  Download,
  ExternalLink,
  FileText,
  Send,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { PhaseStepper } from "@/components/phase-stepper";
import {
  API_BASE,
  apiFetch,
  BidResponseOut,
  RiskItem,
  SourceCitation,
  streamChat,
} from "@/lib/api";

interface ChatMsg {
  role: "user" | "assistant";
  content: string;
  sources?: SourceCitation[];
  groundedness?: { score: number; passed: boolean; reasoning: string };
  blocked?: boolean;
}

export default function ChatAndRefinePage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const bidId = Number(params.id);

  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [activeSource, setActiveSource] = useState<SourceCitation | null>(null);

  const [risks, setRisks] = useState<RiskItem[]>([]);
  const [scanningRisks, setScanningRisks] = useState(false);
  const [answerDrafts, setAnswerDrafts] = useState<Record<number, string>>({});

  const [bidResponse, setBidResponse] = useState<BidResponseOut | null>(null);
  const [generatingResp, setGeneratingResp] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRisks = useCallback(async () => {
    try {
      const data = await apiFetch<RiskItem[]>(`/api/v1/bids/${bidId}/risks`);
      setRisks(data);
    } catch {
      // ignore initial empty
    }
  }, [bidId]);

  useEffect(() => {
    loadRisks();
    apiFetch<BidResponseOut>(`/api/v1/bids/${bidId}/response`)
      .then(setBidResponse)
      .catch(() => {});
  }, [bidId, loadRisks]);

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    const q = input.trim();
    if (!q || streaming) return;

    setInput("");
    setError(null);
    setStreaming(true);
    setMessages((prev) => [...prev, { role: "user", content: q }, { role: "assistant", content: "" }]);

    try {
      await streamChat(bidId, q, (ev) => {
        if (ev.type === "risks") {
          setRisks((rPrev) => {
            const seen = new Set(rPrev.map((x) => x.id));
            return [...rPrev, ...ev.items.filter((x) => !seen.has(x.id))];
          });
          return;
        }

        setMessages((prev) => {
          const copy = [...prev];
          const last = { ...copy[copy.length - 1] };
          if (ev.type === "token") {
            last.content += ev.content;
          } else if (ev.type === "sources") {
            last.sources = ev.items;
          } else if (ev.type === "gate_blocked") {
            last.content = ev.message;
            last.blocked = true;
          } else if (ev.type === "canary_leaked") {
            last.content = ev.message;
            last.blocked = true;
          } else if (ev.type === "groundedness") {
            last.groundedness = {
              score: ev.score,
              passed: ev.passed,
              reasoning: ev.reasoning,
            };
          }
          copy[copy.length - 1] = last;
          return copy;
        });
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Chat failed";
      setError(msg);
      setMessages((prev) => prev.slice(0, -1));
    } finally {
      setStreaming(false);
    }
  }

  async function handleScanRisks() {
    setScanningRisks(true);
    setError(null);
    try {
      const data = await apiFetch<RiskItem[]>(`/api/v1/bids/${bidId}/risks/scan`, {
        method: "POST",
      });
      setRisks(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Risk scan failed");
    } finally {
      setScanningRisks(false);
    }
  }

  async function handleResolveRisk(riskId: number, action: "Clarify" | "Accept Risk" | "Out-of-Scope") {
    try {
      const updated = await apiFetch<RiskItem[]>(`/api/v1/bids/${bidId}/clarifications`, {
        method: "POST",
        body: JSON.stringify({
          clarifications: [{ risk_id: riskId, action, answer: answerDrafts[riskId] || null }],
        }),
      });
      setRisks(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save clarification");
    }
  }

  async function handleGenerateResponse() {
    setGeneratingResp(true);
    setError(null);
    try {
      const res = await apiFetch<BidResponseOut>(`/api/v1/bids/${bidId}/response`, {
        method: "POST",
      });
      setBidResponse(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Response generation failed");
    } finally {
      setGeneratingResp(false);
    }
  }

  return (
    <div>
      <PhaseStepper bidId={bidId} activeStep={2} />

      {error && (
        <div className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Hybrid RAG Chat */}
        <div className="flex h-[680px] flex-col rounded-xl border border-slate-200 bg-white shadow-xs lg:col-span-7">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <div>
              <h2 className="font-semibold text-slate-900">Phase 2: Hybrid RAG RFP Chat</h2>
              <p className="text-xs text-slate-500">
                ChromaDB + BM25 RRF + BERT Reranker · 5-Layer Guardrails
              </p>
            </div>
            <a
              href={`${API_BASE}/api/v1/bids/${bidId}/document/preview`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              Preview Redacted RFP
            </a>
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && (
              <div className="py-12 text-center text-sm text-slate-500">
                Ask about encryption, uptime SLAs, integrations, or timelines in your uploaded RFP.
              </div>
            )}

            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[88%] rounded-xl px-4 py-2.5 text-sm ${
                    m.role === "user"
                      ? "bg-indigo-600 text-white"
                      : m.blocked
                        ? "border border-amber-200 bg-amber-50 text-amber-900"
                        : "bg-slate-100 text-slate-900"
                  }`}
                >
                  {m.blocked && (
                    <div className="mb-1 flex items-center gap-1 text-xs font-semibold text-amber-800">
                      <ShieldAlert className="h-3.5 w-3.5" />
                      Guardrail Triggered
                    </div>
                  )}
                  <div className="prose prose-sm max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content || "..."}</ReactMarkdown>
                  </div>
                </div>

                {m.groundedness && (
                  <span
                    title={m.groundedness.reasoning}
                    className={`mt-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      m.groundedness.passed
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-rose-50 text-rose-700"
                    }`}
                  >
                    Groundedness: {Math.round(m.groundedness.score * 100)}%
                  </span>
                )}

                {m.sources && m.sources.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {m.sources.map((s) => (
                      <button
                        key={s.chunk_id}
                        type="button"
                        onClick={() => setActiveSource(activeSource?.chunk_id === s.chunk_id ? null : s)}
                        className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                      >
                        <FileText className="h-3 w-3" />
                        p.{s.page_number ?? "?"} · {s.section_hint || `Chunk ${s.chunk_index}`}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>

          {activeSource && (
            <div className="border-t border-indigo-100 bg-indigo-50/70 px-4 py-2.5 text-xs text-slate-700">
              <div className="flex items-center justify-between font-semibold text-indigo-900">
                <span>
                  Cited Chunk (Page {activeSource.page_number ?? "?"} · {activeSource.section_hint})
                </span>
                <button type="button" onClick={() => setActiveSource(null)} className="underline">
                  Close
                </button>
              </div>
              <p className="mt-1 line-clamp-3 whitespace-pre-wrap">{activeSource.text}</p>
            </div>
          )}

          <form onSubmit={handleSend} className="flex gap-2 border-t border-slate-200 p-3">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about RFP requirements or SLAs..."
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={streaming}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </div>

        {/* Right: Risk Triage & 10-Section Bid Response */}
        <div className="flex flex-col gap-4 lg:col-span-5">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                <h2 className="font-semibold text-slate-900">RFP Risks &amp; Ambiguities ({risks.length})</h2>
              </div>
              <button
                type="button"
                disabled={scanningRisks}
                onClick={handleScanRisks}
                className="rounded-md bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50"
              >
                {scanningRisks ? "Scanning..." : "Scan Full RFP"}
              </button>
            </div>

            <div className="mt-3 max-h-72 space-y-2.5 overflow-y-auto pr-1">
              {risks.length === 0 ? (
                <p className="py-4 text-center text-xs text-slate-500">
                  Click &ldquo;Scan Full RFP&rdquo; to detect TBDs, vague SLAs, and missing sections.
                </p>
              ) : (
                risks.map((r) => (
                  <div key={r.id} className="rounded-lg border border-slate-200 p-3 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">{r.title}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          r.status === "resolved"
                            ? "bg-emerald-100 text-emerald-700"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {r.action || r.level}
                      </span>
                    </div>
                    <p className="mt-1 text-slate-600">{r.description}</p>
                    <div className="mt-2 flex gap-1.5">
                      <input
                        type="text"
                        placeholder="Optional resolution / note..."
                        value={answerDrafts[r.id] ?? r.answer ?? ""}
                        onChange={(e) =>
                          setAnswerDrafts((prev) => ({ ...prev, [r.id]: e.target.value }))
                        }
                        className="flex-1 rounded border border-slate-200 px-2 py-1 text-xs"
                      />
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {(["Clarify", "Accept Risk", "Out-of-Scope"] as const).map((act) => (
                        <button
                          key={act}
                          type="button"
                          onClick={() => handleResolveRisk(r.id, act)}
                          className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                            r.action === act
                              ? "bg-indigo-600 text-white"
                              : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                          }`}
                        >
                          {act}
                        </button>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-slate-900">10-Section Bid Response</h2>
              {bidResponse && (
                <a
                  href={`${API_BASE}${bidResponse.download_url}`}
                  className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-100"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download .DOCX
                </a>
              )}
            </div>

            {bidResponse && (
              <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg bg-slate-50 p-2.5 text-xs text-slate-700">
                {bidResponse.sections.map((s) => (
                  <div key={s.id} className="truncate">
                    <span className="font-semibold text-slate-900">{s.title}:</span>{" "}
                    {s.content.slice(0, 90)}...
                  </div>
                ))}
              </div>
            )}

            <div className="flex flex-col gap-2">
              <button
                type="button"
                disabled={generatingResp}
                onClick={handleGenerateResponse}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Sparkles className="h-4 w-4" />
                {generatingResp
                  ? "Generating 10 Sections in Parallel..."
                  : bidResponse
                    ? "Regenerate Bid Response"
                    : "Generate Bid Response"}
              </button>

              <button
                type="button"
                onClick={() => router.push(`/bids/${bidId}/workflow`)}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                Proceed to Phases 3–7 (LangGraph)
                <ArrowRight className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
