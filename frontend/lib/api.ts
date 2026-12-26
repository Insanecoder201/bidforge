export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface BidSummary {
  id: number;
  name: string;
  client_name: string | null;
  domain: string | null;
  phase: string;
  current_phase: number;
  status: string;
  created_at: string;
  updated_at: string;
  document_filename: string | null;
}

export interface RedactionDecision {
  id: number;
  text_original: string;
  text_replacement: string;
  pii_type: string;
  detection_method: string;
  confidence: number;
  start_offset: number;
  end_offset: number;
  confirmed: boolean;
  overridden: boolean;
}

export interface RiskItem {
  id: number;
  title: string;
  description: string;
  level: string;
  impact: string;
  status: string;
  action: string | null;
  answer: string | null;
  source_sentence: string | null;
  source_section: string | null;
  source_page: number | null;
}

export interface SourceCitation {
  chunk_id: string;
  chunk_index: number;
  section_hint: string;
  page_number: number | null;
  text: string;
}

export interface BidResponseOut {
  id: number;
  bid_project_id: number;
  document_id: number;
  template_version: string;
  download_url: string;
  created_at: string;
  sections: { id: string; title: string; content: string }[];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const err = await res.json();
      detail = err.detail || detail;
    } catch {
      // ignore non-JSON errors
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export type ChatSSEEvent =
  | { type: "sources"; items: SourceCitation[] }
  | { type: "token"; content: string }
  | { type: "gate_blocked"; status: string; message: string }
  | { type: "canary_leaked"; message: string }
  | { type: "groundedness"; score: number; passed: boolean; reasoning: string; unsupported_claims: string[] }
  | { type: "risks"; items: RiskItem[] }
  | { type: "done" };

export async function streamChat(
  bidId: number,
  message: string,
  onEvent: (ev: ChatSSEEvent) => void,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/v1/bids/${bidId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
  });

  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      const err = await res.json();
      detail = err.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(`${res.status}: ${detail}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const lines = buffer.split("\n\n");
    buffer = lines.pop() || "";
    for (const block of lines) {
      const dataLine = block.split("\n").find((l) => l.startsWith("data: "));
      if (!dataLine) continue;
      try {
        const parsed = JSON.parse(dataLine.slice(6)) as ChatSSEEvent;
        onEvent(parsed);
      } catch {
        // ignore malformed chunk
      }
    }
  }
}
