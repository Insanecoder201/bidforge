from pydantic import BaseModel


class RFPDocumentResponse(BaseModel):
    id: int
    bid_project_id: int
    filename: str
    status: str
    upload_ts: str


class RedactionDecisionItem(BaseModel):
    detection_id: int
    confirmed: bool  # True = redact; False = override (keep original)


class RedactionDecisionsUpdate(BaseModel):
    decisions: list[RedactionDecisionItem]


class RedactionDecisionResponse(BaseModel):
    id: int
    text_original: str
    text_replacement: str
    pii_type: str
    detection_method: str
    confidence: float
    start_offset: int
    end_offset: int
    confirmed: bool
    overridden: bool


class RedactionSummaryResponse(BaseModel):
    applied: int
    skipped: int
    status: str  # "ingestion_complete" | "no_pending_document"
