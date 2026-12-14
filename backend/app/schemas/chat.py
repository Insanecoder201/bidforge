from pydantic import BaseModel

from app.models.enums import RiskAction


class ChatRequest(BaseModel):
    message: str


class RiskOut(BaseModel):
    id: int
    title: str
    description: str
    level: str
    impact: str
    status: str
    action: str | None = None
    answer: str | None = None
    source_sentence: str | None = None
    source_section: str | None = None
    source_page: int | None = None


class ClarificationItem(BaseModel):
    risk_id: int
    action: RiskAction
    answer: str | None = None


class ClarificationSubmitRequest(BaseModel):
    clarifications: list[ClarificationItem]
