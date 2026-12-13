"""Multi-level RFP Risk & Ambiguity Detector (Levels 1-4) with fingerprint deduplication."""

import asyncio
from dataclasses import dataclass
import hashlib
import re

from langchain_core.messages import HumanMessage
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.models.enums import RiskLevel, RiskStatus
from app.models.risk import RiskClarification
from app.services.llm_factory import get_fast_llm, invoke_structured
from app.services.metrics_tracker import extract_token_usage, record_tokens

_EXPLICIT_RE = re.compile(
    r"\b(TBD|TODO|TBC|N/A|to\s+be\s+determined|pending\s+client\s+input)\b|\[INSERT[^\]]*\]",
    re.IGNORECASE,
)


@dataclass
class DetectedRisk:
    title: str
    description: str
    level: RiskLevel
    impact: str = "medium"  # "high" | "medium" | "low"
    source_sentence: str | None = None
    source_section: str | None = None
    source_page: int | None = None


def _fingerprint(level: RiskLevel, key_text: str) -> str:
    """Deterministic SHA-256 deduplication key per (bid_project_id, level, text)."""
    normalized = re.sub(r"\s+", " ", key_text.strip().lower())
    raw = f"{level.value}:{normalized}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def detect_explicit(chunks: list[dict]) -> list[DetectedRisk]:
    """Level 1 (zero-LLM): detect literal TBD, TODO, TBC, N/A, or [INSERT] markers."""
    found: list[DetectedRisk] = []
    seen: set[str] = set()

    for chunk in chunks:
        text = chunk.get("text", "")
        section = chunk.get("section_hint") or None
        page = chunk.get("page_number")

        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            s = sentence.strip()
            if not s or not _EXPLICIT_RE.search(s):
                continue
            fp = _fingerprint(RiskLevel.explicit, s)
            if fp in seen:
                continue
            seen.add(fp)
            found.append(
                DetectedRisk(
                    title=f"Explicit placeholder in {section or 'RFP'}",
                    description=f"Unresolved marker found: {s}",
                    level=RiskLevel.explicit,
                    impact="high",
                    source_sentence=s,
                    source_section=section,
                    source_page=page,
                )
            )
    return found


class _VagueItem(BaseModel):
    title: str
    question: str
    impact: str = "medium"  # "high" | "medium" | "low"
    source_sentence: str


class _VagueList(BaseModel):
    items: list[_VagueItem] = []


_VAGUE_PROMPT = (
    "You are a senior Bid & Risk Analyst reviewing a client RFP.\n"
    "Identify statements in <rfp_excerpts> that are VAGUE, UNMEASURABLE, or commercially risky "
    "(e.g., 'fast enough', 'good uptime', 'handled properly', 'regular backups', 'scale as needed').\n"
    "Do NOT flag concrete numbers (like '< 200ms P95', '99.9%', 'AES-256').\n"
    "For each vague statement, quote the exact source_sentence and write a clear clarification question.\n\n"
    "<rfp_excerpts>\n{context}\n</rfp_excerpts>"
)


def _match_chunk_provenance(sentence: str, chunks: list[dict]) -> tuple[str | None, int | None]:
    needle = sentence.strip().lower()[:60]
    if not needle:
        return None, None
    for c in chunks:
        if needle in c.get("text", "").lower():
            return c.get("section_hint") or None, c.get("page_number")
    return None, None


async def detect_vague(
    chunks: list[dict],
    bid_project_id: int | None = None,
) -> list[DetectedRisk]:
    """Level 2: detect unmeasurable SLAs and ambiguous requirements via fast LLM."""
    if not chunks:
        return []

    context = "\n\n---\n\n".join(c.get("text", "") for c in chunks)
    try:
        result = await invoke_structured(
            get_fast_llm(),
            _VagueList,
            [HumanMessage(content=_VAGUE_PROMPT.format(context=context))],
            bid_project_id=bid_project_id,
            phase="phase_2",
            model_name=settings.fast_llm_model,
        )
    except Exception:
        return []

    found: list[DetectedRisk] = []
    for item in result.items:
        section, page = _match_chunk_provenance(item.source_sentence, chunks)
        impact = item.impact if item.impact in {"high", "medium", "low"} else "medium"
        found.append(
            DetectedRisk(
                title=item.title,
                description=item.question,
                level=RiskLevel.vague,
                impact=impact,
                source_sentence=item.source_sentence,
                source_section=section,
                source_page=page,
            )
        )
    return found


_REQUIRED_RFP_SECTIONS: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "Missing Performance & SLA Targets",
        "The RFP does not specify measurable performance or uptime SLAs (e.g., P95 latency, uptime %, concurrent users).",
        ("sla", "uptime", "latency", "response time", "throughput", "concurrent"),
    ),
    (
        "Missing Security & Compliance Requirements",
        "The RFP lacks explicit authentication, encryption, or regulatory compliance requirements (e.g., OAuth, TLS, SOC2, HIPAA, GDPR).",
        ("security", "auth", "oauth", "encryption", "tls", "aes", "gdpr", "hipaa", "soc2", "compliance"),
    ),
    (
        "Missing Backup & Disaster Recovery (RPO/RTO)",
        "No backup frequency, Recovery Point Objective (RPO), or Recovery Time Objective (RTO) is specified.",
        ("backup", "disaster recovery", "rpo", "rto", "failover"),
    ),
    (
        "Missing Acceptance Criteria / UAT Sign-off",
        "The RFP does not define formal User Acceptance Testing (UAT) or deliverable sign-off criteria.",
        ("acceptance criteria", "uat", "sign-off", "signoff", "definition of done"),
    ),
    (
        "Missing Timeline or Delivery Milestones",
        "No target launch date, delivery milestones, or phased rollout schedule is stated.",
        ("timeline", "deadline", "milestone", "schedule", "go-live", "launch date"),
    ),
]


def detect_missing_sections(chunks: list[dict]) -> list[DetectedRisk]:
    """Level 3 (zero-LLM): check the full RFP corpus for absent critical sections."""
    if not chunks:
        return []

    corpus = " ".join(
        f"{c.get('section_hint', '')} {c.get('text', '')}" for c in chunks
    ).lower()

    missing: list[DetectedRisk] = []
    for title, question, keywords in _REQUIRED_RFP_SECTIONS:
        if not any(kw in corpus for kw in keywords):
            missing.append(
                DetectedRisk(
                    title=title,
                    description=question,
                    level=RiskLevel.missing_section,
                    impact="high",
                )
            )
    return missing


class _ContradictionItem(BaseModel):
    title: str
    description: str
    conflicting_excerpt: str


class _ContradictionList(BaseModel):
    items: list[_ContradictionItem] = []


_CONTRADICTION_PROMPT = (
    "You are a senior Bid & Risk Analyst reviewing a client RFP.\n"
    "Find any DIRECT CONTRADICTIONS across <rfp_document> (for example: conflicting launch "
    "dates, incompatible compliance claims, or contradicting user/SKU counts).\n"
    "Only report genuine contradictions—do not invent minor wording differences.\n\n"
    "<rfp_document>\n{corpus}\n</rfp_document>"
)


async def detect_contradictions(
    chunks: list[dict],
    bid_project_id: int | None = None,
) -> list[DetectedRisk]:
    """Level 4: detect cross-section contradictions across the full RFP corpus."""
    if len(chunks) < 2:
        return []

    corpus = "\n\n".join(
        f"[Page {c.get('page_number', '?')} | {c.get('section_hint', '')}]\n{c.get('text', '')}"
        for c in chunks
    )
    try:
        result = await invoke_structured(
            get_fast_llm(),
            _ContradictionList,
            [HumanMessage(content=_CONTRADICTION_PROMPT.format(corpus=corpus))],
            bid_project_id=bid_project_id,
            phase="phase_2",
            model_name=settings.fast_llm_model,
        )
    except Exception:
        return []

    found: list[DetectedRisk] = []
    for item in result.items:
        section, page = _match_chunk_provenance(item.conflicting_excerpt, chunks)
        found.append(
            DetectedRisk(
                title=item.title,
                description=item.description,
                level=RiskLevel.contradiction,
                impact="high",
                source_sentence=item.conflicting_excerpt,
                source_section=section,
                source_page=page,
            )
        )
    return found


def persist_risks(
    bid_project_id: int,
    risks: list[DetectedRisk],
    db: Session,
) -> list[RiskClarification]:
    """Insert newly detected risks, deduplicating via SHA-256 fingerprint."""
    if not risks:
        return []

    existing_fps = {
        row[0]
        for row in db.query(RiskClarification.fingerprint)
        .filter(RiskClarification.bid_project_id == bid_project_id)
        .all()
    }

    inserted: list[RiskClarification] = []
    for r in risks:
        fp = _fingerprint(r.level, r.source_sentence or r.title)
        if fp in existing_fps:
            continue
        existing_fps.add(fp)
        row = RiskClarification(
            bid_project_id=bid_project_id,
            fingerprint=fp,
            title=r.title,
            description=r.description,
            level=r.level,
            impact=r.impact,
            status=RiskStatus.open,
            source_sentence=r.source_sentence,
            source_section=r.source_section,
            source_page=r.source_page,
        )
        db.add(row)
        inserted.append(row)

    if inserted:
        db.commit()
        for row in inserted:
            db.refresh(row)

    return inserted


async def scan_full_rfp(bid_project_id: int, db: Session) -> list[RiskClarification]:
    """Run all 4 risk levels across the entire anonymized RFP corpus in parallel."""
    from app.services.vector_store import vector_store

    raw = await asyncio.to_thread(vector_store.get_all, str(bid_project_id))
    docs = raw.get("documents") or []
    metas = raw.get("metadatas") or []
    chunks = [{"text": d, **(m or {})} for d, m in zip(docs, metas)]
    if not chunks:
        return []

    explicit_risks = detect_explicit(chunks)
    missing_risks = detect_missing_sections(chunks)
    vague_risks, contradiction_risks = await asyncio.gather(
        detect_vague(chunks, bid_project_id=bid_project_id),
        detect_contradictions(chunks, bid_project_id=bid_project_id),
    )

    all_risks = explicit_risks + vague_risks + missing_risks + contradiction_risks
    return persist_risks(bid_project_id, all_risks, db)
