"""Pydantic schemas and section definitions for the 10-section Bid Response."""

from enum import Enum

from pydantic import BaseModel

TEMPLATE_VERSION = "1.0"


class BidSectionId(str, Enum):
    executive_summary = "executive_summary"
    client_challenge = "client_challenge"
    goals_and_non_goals = "goals_and_non_goals"
    target_users = "target_users"
    scope_and_deliverables = "scope_and_deliverables"
    technical_approach = "technical_approach"
    assumptions_and_risks = "assumptions_and_risks"
    success_metrics = "success_metrics"
    timeline_and_milestones = "timeline_and_milestones"
    open_questions = "open_questions"


SECTION_TITLES: dict[BidSectionId, str] = {
    BidSectionId.executive_summary: "Executive Summary",
    BidSectionId.client_challenge: "Client Challenge & Context",
    BidSectionId.goals_and_non_goals: "Bid Goals & Exclusions (Non-Goals)",
    BidSectionId.target_users: "Target Users & Stakeholders",
    BidSectionId.scope_and_deliverables: "Scope & Key Deliverables",
    BidSectionId.technical_approach: "Technical & Compliance Approach",
    BidSectionId.assumptions_and_risks: "Assumptions, Risks & Mitigations",
    BidSectionId.success_metrics: "Success Metrics & SLAs",
    BidSectionId.timeline_and_milestones: "Proposed Timeline & Milestones",
    BidSectionId.open_questions: "Open Questions for Client",
}

SECTION_HINTS: dict[BidSectionId, str] = {
    BidSectionId.executive_summary: "2-3 concise paragraphs summarizing our proposed solution and business value.",
    BidSectionId.client_challenge: "2 paragraphs describing the client's core pain points and operational bottlenecks.",
    BidSectionId.goals_and_non_goals: "Markdown with '### In-Scope Goals' and '### Out-of-Scope (Exclusions)' bullet lists.",
    BidSectionId.target_users: "Markdown bullet list of user personas, roles, and access needs.",
    BidSectionId.scope_and_deliverables: "Markdown bullet list of concrete software/integration deliverables.",
    BidSectionId.technical_approach: "Markdown bullet list covering architecture, security, encryption, and integrations.",
    BidSectionId.assumptions_and_risks: "Markdown bullet list pairing each identified RFP risk/assumption with a mitigation.",
    BidSectionId.success_metrics: "Markdown bullet list of measurable KPIs, SLAs, and UAT acceptance criteria.",
    BidSectionId.timeline_and_milestones: "Markdown bullet list or table of delivery phases and milestone checkpoints.",
    BidSectionId.open_questions: "Direct list of unresolved client clarifications (populated from DB).",
}


class BidSectionOut(BaseModel):
    id: BidSectionId
    title: str
    content: str


class BidResponseOut(BaseModel):
    id: int
    bid_project_id: int
    document_id: int
    template_version: str
    download_url: str
    created_at: str
    sections: list[BidSectionOut]
