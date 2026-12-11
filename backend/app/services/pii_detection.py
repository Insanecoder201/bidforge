"""100% Local PII & NDA Scrubbing Engine (Zero cloud LLM leakage).

Replaces cloud LLM filter with:
  1. Regex pass (Email, SSN) + Google `phonenumbers` (E.164 international phones)
  2. Deterministic key-value header rules (Name:, Company:, Author:, Contact:)
  3. Local Microsoft Presidio + spaCy NER with technical denylist
  4. Fernet symmetric encryption at rest + offset-exact redaction
"""

import asyncio
from dataclasses import dataclass
from functools import lru_cache
import re

import phonenumbers

from app.config import settings


@dataclass
class PIISpan:
    text: str          # Original detected string (e.g. "+91 7857388483")
    replacement: str   # Placeholder token (e.g. "[PHONE_NUMBER_1]")
    pii_type: str      # e.g. "EMAIL_ADDRESS", "PHONE_NUMBER", "PERSON", "ORG"
    method: str        # "regex" | "phonenumbers" | "header_rule" | "presidio"
    start: int         # Exact start char offset
    end: int           # Exact end char offset
    confidence: float  # Real confidence score [0.0..1.0]


_REGEX_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL_ADDRESS": re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b"),
    "US_SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
}


def _detect_regex(text: str) -> list[PIISpan]:
    """Detect deterministic structured PII (email, SSN) via regex."""
    spans: list[PIISpan] = []
    for pii_type, pattern in _REGEX_PATTERNS.items():
        for match in pattern.finditer(text):
            spans.append(
                PIISpan(
                    text=match.group(),
                    replacement="",
                    pii_type=pii_type,
                    method="regex",
                    start=match.start(),
                    end=match.end(),
                    confidence=1.0,
                )
            )
    return spans


def _detect_phones(text: str) -> list[PIISpan]:
    """Detect international & local phone numbers using Google's phonenumbers library."""
    spans: list[PIISpan] = []
    # region="US" allows local 10-digit US numbers while still matching any +<country_code> E.164 number
    for match in phonenumbers.PhoneNumberMatcher(text, "US"):
        if phonenumbers.is_possible_number(match.number):
            spans.append(
                PIISpan(
                    text=match.raw_string,
                    replacement="",
                    pii_type="PHONE_NUMBER",
                    method="phonenumbers",
                    start=match.start,
                    end=match.end,
                    confidence=0.95,
                )
            )
    return spans


_HEADER_KV_RE = re.compile(
    r"^[ \t]*(Name|Author|Contact|Owner|Prepared\s+By|Company|Client|Vendor|Organization)"
    r"[ \t]*:[ \t]*([^\r\n]+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_PERSON_KEYS = frozenset({"name", "author", "contact", "owner", "prepared by"})


def _detect_header_kv(text: str) -> list[PIISpan]:
    """Catch person/company names in structured RFP metadata headers (e.g. 'Name : Rabi das')."""
    spans: list[PIISpan] = []
    for match in _HEADER_KV_RE.finditer(text):
        raw_key = re.sub(r"\s+", " ", match.group(1).strip().lower())
        val = match.group(2).strip()
        if not val or val.upper() in {"TBD", "N/A", "NONE"}:
            continue
        pii_type = "PERSON" if raw_key in _PERSON_KEYS else "ORGANIZATION"
        spans.append(
            PIISpan(
                text=val,
                replacement="",
                pii_type=pii_type,
                method="header_rule",
                start=match.start(2),
                end=match.end(2),
                confidence=0.92,
            )
        )
    return spans


_NER_DENYLIST: frozenset[str] = frozenset({
    "api", "sms", "pdf", "csv", "xlsx", "json", "xml", "html", "css", "url", "sdk",
    "ui", "ux", "os", "ios", "gdpr", "ccpa", "hipaa", "soc2", "iso", "sla", "rto", "rpo",
    "saas", "paas", "crm", "erp", "kpi", "mvp", "rfp", "rfi", "rfq", "tbd", "tbc", "faq",
    "rest", "grpc", "graphql", "jwt", "oauth", "ssl", "tls", "aes-256", "cdn", "dns",
    "barcode", "controller", "password", "project requirements", "functional requirements",
    "data requirements", "security requirements", "performance requirements",
})
_NAME_PREFIX_RE = re.compile(r"^(mc|mac|o['']|de|la|le|van|von|di|da)", re.IGNORECASE)
_MIDWORD_CAPS_RE = re.compile(r"[a-z][A-Z]")


def _is_ner_noise(text: str) -> bool:
    """Filter out obvious technical acronyms, PDF ligature garbage, and RFP headings locally."""
    t = text.strip()
    if len(t) < 2 or not any(c.isalpha() for c in t):
        return True
    if "\n" in t:
        return True  # Real person/org entities in prose don't span newlines
    if t.lower() in _NER_DENYLIST:
        return True
    if t.isupper() and len(t) <= 5:
        return True
    for word in t.split():
        if _MIDWORD_CAPS_RE.search(word) and not _NAME_PREFIX_RE.match(word):
            return True
    return False


@lru_cache(maxsize=1)
def _get_presidio_analyzer():
    """Load Microsoft Presidio AnalyzerEngine once per process (cached singleton)."""
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        provider = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
            }
        )
        nlp_engine = provider.create_engine()
        return AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])
    except Exception:
        return None


_PRESIDIO_ENTITIES: list[str] = [
    "PERSON",
    "ORGANIZATION",
    "LOCATION",
    "CREDIT_CARD",
    "IBAN_CODE",
    "IP_ADDRESS",
    "US_BANK_NUMBER",
]


def _detect_presidio(text: str) -> list[PIISpan]:
    """Run local Microsoft Presidio over prose and filter false positives."""
    analyzer = _get_presidio_analyzer()
    if analyzer is None:
        return []

    results = analyzer.analyze(
        text=text,
        language="en",
        entities=_PRESIDIO_ENTITIES,
        score_threshold=settings.pii_min_confidence,
    )

    spans: list[PIISpan] = []
    for res in results:
        span_text = text[res.start : res.end]
        if res.entity_type in {"PERSON", "ORGANIZATION", "LOCATION"} and _is_ner_noise(span_text):
            continue
        spans.append(
            PIISpan(
                text=span_text,
                replacement="",
                pii_type=res.entity_type,
                method="presidio",
                start=res.start,
                end=res.end,
                confidence=round(float(res.score), 2),
            )
        )
    return spans


_METHOD_PRIORITY: dict[str, int] = {
    "regex": 0,
    "phonenumbers": 1,
    "header_rule": 2,
    "presidio": 3,
}


def _remove_overlaps(spans: list[PIISpan]) -> list[PIISpan]:
    """Resolve overlapping spans by priority/confidence, then number left-to-right."""
    by_priority = sorted(
        spans,
        key=lambda s: (
            _METHOD_PRIORITY.get(s.method, 99),
            -s.confidence,
            -(s.end - s.start),
            s.start,
        ),
    )

    kept: list[PIISpan] = []
    for span in by_priority:
        if any(span.start < k.end and span.end > k.start for k in kept):
            continue
        kept.append(span)

    # Sort winning spans in reading order before assigning [TYPE_1], [TYPE_2]...
    kept.sort(key=lambda s: s.start)
    counters: dict[str, int] = {}
    for span in kept:
        counters[span.pii_type] = counters.get(span.pii_type, 0) + 1
        span.replacement = f"[{span.pii_type}_{counters[span.pii_type]}]"

    return kept


def detect_pii(text: str) -> list[PIISpan]:
    """Run all 4 local PII/NDA recognizers and return deduplicated, ordered spans."""
    if not settings.pii_detection_enabled or not text:
        return []

    spans: list[PIISpan] = []
    spans.extend(_detect_regex(text))
    spans.extend(_detect_phones(text))
    spans.extend(_detect_header_kv(text))
    spans.extend(_detect_presidio(text))
    return _remove_overlaps(spans)


async def detect_pii_async(text: str) -> list[PIISpan]:
    """Run CPU-bound Presidio/spaCy PII detection off FastAPI's async event loop."""
    return await asyncio.to_thread(detect_pii, text)


def _get_fernet():
    """Return a Fernet instance if PII_ENCRYPTION_KEY is configured, else None."""
    key = settings.pii_encryption_key
    if not key:
        return None
    from cryptography.fernet import Fernet

    return Fernet(key.encode())


def encrypt_original(text: str) -> str:
    """Fernet-encrypt raw PII text before persisting to SQLite."""
    f = _get_fernet()
    if f is None:
        return text
    return f.encrypt(text.encode("utf-8")).decode("utf-8")


def decrypt_original(ciphertext: str) -> str:
    """Decrypt Fernet ciphertext back to plaintext for authorized PM review."""
    f = _get_fernet()
    if f is None:
        return ciphertext
    return f.decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def apply_redactions(text: str, spans: list[PIISpan]) -> str:
    """Replace confirmed PII spans in reverse offset order so earlier indices never shift."""
    if not spans:
        return text
    result = text
    for span in sorted(spans, key=lambda s: s.start, reverse=True):
        result = result[: span.start] + span.replacement + result[span.end :]
    return result
