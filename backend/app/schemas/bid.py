from pydantic import BaseModel

_PHASE_ORDER: dict[str, int] = {
    "redaction": 1,
    "chat": 2,
    "deliverables": 3,
    "architecture": 4,
    "staffing": 5,
    "estimation": 6,
    "wbs_sync": 7,
    "complete": 8,
}


def phase_to_int(phase: str) -> int:
    return _PHASE_ORDER.get(str(phase), 1)


class BidCreate(BaseModel):
    name: str
    client_name: str | None = None
    domain: str | None = None


class BidSummary(BaseModel):
    id: int
    name: str
    client_name: str | None
    domain: str | None
    phase: str
    current_phase: int
    status: str
    created_at: str
    updated_at: str
    document_filename: str | None = None
