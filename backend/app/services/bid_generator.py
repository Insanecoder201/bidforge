"""10-section parallel Bid Response generator + styled DOCX exporter."""

import asyncio
import json
import os
from pathlib import Path

from docx import Document as DocxDocument
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.orm import Session

from app.config import settings
from app.models.bid import BidProject, BidResponse, RFPDocument
from app.models.enums import RiskAction, RiskStatus
from app.models.risk import RiskClarification
from app.schemas.bid_response import (
    SECTION_HINTS,
    SECTION_TITLES,
    TEMPLATE_VERSION,
    BidSectionId,
    BidSectionOut,
)
from app.services.llm_factory import get_llm
from app.services.metrics_tracker import extract_token_usage, record_tokens
from app.services.vector_store import vector_store


def _build_open_questions(risks: list[RiskClarification]) -> BidSectionOut:
    """Zero-LLM builder: format unresolved or Clarify-flagged risks for the client."""
    lines: list[str] = []
    for r in risks:
        is_open = r.status == RiskStatus.open
        needs_client = r.action == RiskAction.clarify and not (r.answer or "").strip()
        if is_open or needs_client:
            loc = f" *(Page {r.source_page})*" if r.source_page else ""
            lines.append(f"- **[{r.impact.upper()}] {r.title}:** {r.description}{loc}")

    content = "\n".join(lines) if lines else "No open questions remain—all RFP ambiguities resolved."
    return BidSectionOut(
        id=BidSectionId.open_questions,
        title=SECTION_TITLES[BidSectionId.open_questions],
        content=content,
    )


def _format_clarifications_context(risks: list[RiskClarification]) -> str:
    """Summarize resolved clarifications, accepted risks, and exclusions for LLM sections."""
    if not risks:
        return "None recorded."
    lines: list[str] = []
    for r in risks:
        action_str = r.action.value if r.action else "Unresolved"
        ans = f" -> Answer: {r.answer}" if r.answer else ""
        lines.append(f"- [{action_str}] {r.title}: {r.description}{ans}")
    return "\n".join(lines)


_SECTION_SYSTEM_PROMPT = (
    "You are a senior Bid & Solutions Architect writing a formal RFP Bid Response.\n"
    "Ground every technical, SLA, and scope claim in <rfp_context> and <clarifications>.\n"
    "Respect all Out-of-Scope exclusions and Accepted Risks. Output ONLY the section body "
    "in clean Markdown (do not repeat the section heading)."
)


async def _generate_section(
    section_id: BidSectionId,
    rfp_context: str,
    clarifications_text: str,
    bid_project_id: int,
) -> BidSectionOut:
    """Generate a single Bid Response section and record exact LLM token usage."""
    title = SECTION_TITLES[section_id]
    hint = SECTION_HINTS[section_id]

    user_prompt = (
        f"Write the **{title}** section.\n"
        f"Format requirement: {hint}\n\n"
        f"<clarifications>\n{clarifications_text}\n</clarifications>\n\n"
        f"<rfp_context>\n{rfp_context}\n</rfp_context>"
    )

    llm = get_llm(streaming=False)
    resp = await llm.ainvoke([
        SystemMessage(content=_SECTION_SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ])

    inp, out = extract_token_usage(resp)
    if inp or out:
        record_tokens(bid_project_id, "phase_2_proposal", settings.main_llm_model, inp, out)

    body = resp.content if isinstance(resp.content, str) else str(resp.content)
    return BidSectionOut(id=section_id, title=title, content=body.strip())


def _export_docx_sync(
    bid_name: str,
    client_name: str | None,
    sections: list[BidSectionOut],
    output_path: str,
) -> None:
    """Write the 10-section Bid Response into a formatted .docx file."""
    doc = DocxDocument()
    doc.add_heading(f"Bid Response: {bid_name}", level=0)
    if client_name:
        doc.add_paragraph(f"Prepared for: {client_name}")

    for sec in sections:
        doc.add_heading(sec.title, level=1)
        for line in sec.content.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("### "):
                doc.add_heading(stripped[4:], level=2)
            elif stripped.startswith(("- ", "* ")):
                doc.add_paragraph(stripped[2:], style="List Bullet")
            else:
                doc.add_paragraph(stripped)

    os.makedirs(Path(output_path).parent, exist_ok=True)
    doc.save(output_path)


async def _export_docx(
    bid_name: str,
    client_name: str | None,
    sections: list[BidSectionOut],
    output_path: str,
) -> None:
    await asyncio.to_thread(_export_docx_sync, bid_name, client_name, sections, output_path)


async def generate_bid_response(bid_project_id: int, db: Session) -> BidResponse:
    """Fan out 9 LLM sections in parallel + 1 zero-LLM open_questions, export DOCX, persist."""
    bid = db.query(BidProject).filter(BidProject.id == bid_project_id).first()
    if bid is None:
        raise ValueError(f"BidProject {bid_project_id} not found")

    doc = (
        db.query(RFPDocument)
        .filter(RFPDocument.bid_project_id == bid_project_id)
        .order_by(RFPDocument.upload_ts.desc())
        .first()
    )
    if doc is None:
        raise ValueError(f"No RFPDocument found for BidProject {bid_project_id}")

    raw = await asyncio.to_thread(vector_store.get_all, str(bid_project_id))
    rfp_context = "\n\n---\n\n".join(raw.get("documents") or [])
    if not rfp_context:
        raise ValueError("RFP has no indexed chunks yet. Complete Phase 1 ingestion first.")

    risks = (
        db.query(RiskClarification)
        .filter(RiskClarification.bid_project_id == bid_project_id)
        .order_by(RiskClarification.id.asc())
        .all()
    )
    clarifications_text = _format_clarifications_context(risks)

    llm_section_ids = [s for s in BidSectionId if s != BidSectionId.open_questions]
    generated_sections = await asyncio.gather(
        *[
            _generate_section(sid, rfp_context, clarifications_text, bid_project_id)
            for sid in llm_section_ids
        ]
    )

    all_sections: list[BidSectionOut] = list(generated_sections) + [
        _build_open_questions(risks)
    ]

    output_path = f"documents/bid_response_{bid_project_id}.docx"
    await _export_docx(bid.name, bid.client_name, all_sections, output_path)

    response_row = BidResponse(
        bid_project_id=bid_project_id,
        document_id=doc.id,
        content_path=output_path,
        sections_json=json.dumps([s.model_dump(mode="json") for s in all_sections]),
        template_version=TEMPLATE_VERSION,
    )
    db.add(response_row)
    db.commit()
    db.refresh(response_row)
    return response_row
