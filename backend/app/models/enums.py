from enum import Enum


class BidPhase(str, Enum):
    redaction = "redaction"
    chat = "chat"
    deliverables = "deliverables"
    architecture = "architecture"
    staffing = "staffing"
    estimation = "estimation"
    wbs_sync = "wbs_sync"
    complete = "complete"


class BidStatus(str, Enum):
    draft = "draft"
    active = "active"
    archived = "archived"


class DocumentStatus(str, Enum):
    uploaded = "uploaded"
    anonymising = "anonymising"
    ready = "ready"


class RiskLevel(str, Enum):
    explicit = "explicit"
    vague = "vague"
    missing_section = "missing_section"
    contradiction = "contradiction"


class RiskStatus(str, Enum):
    open = "open"
    resolved = "resolved"


class RiskAction(str, Enum):
    clarify = "Clarify"
    accept_risk = "Accept Risk"
    out_of_scope = "Out-of-Scope"


class SyncStatus(str, Enum):
    pending = "pending"
    synced = "synced"
    skipped = "skipped"
    failed = "failed"
