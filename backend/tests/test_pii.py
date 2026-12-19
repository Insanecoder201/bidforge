"""Unit tests for BidForge's 100% local PII/NDA detection & encryption engine."""

from cryptography.fernet import Fernet

from app.config import settings
from app.services.pii_detection import (
    apply_redactions,
    decrypt_original,
    detect_pii,
    encrypt_original,
)


def test_detects_international_phone_and_header_kv() -> None:
    """Fixes Acuity's blind spots: lowercase header names, company headers, and +91 phones."""
    text = (
        "Name : Rabi das\n"
        "Company : Noida CA\n"
        "Phone : +91 7857388483\n"
        "Email : rabi.das@example.com\n"
    )
    spans = detect_pii(text)
    detected = {(s.pii_type, s.text) for s in spans}

    assert ("PERSON", "Rabi das") in detected
    assert ("ORGANIZATION", "Noida CA") in detected
    assert ("PHONE_NUMBER", "+91 7857388483") in detected
    assert ("EMAIL_ADDRESS", "rabi.das@example.com") in detected


def test_denylist_ignores_technical_terms() -> None:
    """Technical terms like AES-256, OAuth, and REST must never trigger false positives."""
    text = (
        "All data encrypted at rest with AES-256.\n"
        "Authentication uses OAuth and JWT over REST API."
    )
    spans = detect_pii(text)
    flagged_texts = {s.text for s in spans}

    assert "AES-256" not in flagged_texts
    assert "OAuth" not in flagged_texts
    assert "JWT" not in flagged_texts
    assert "REST" not in flagged_texts


def test_offset_exact_redaction_preserves_labels() -> None:
    """apply_redactions replaces values in reverse offset order without shifting indices."""
    text = "Name : Rabi das\nCompany : Noida CA\nPhone : +91 7857388483"
    spans = detect_pii(text)
    redacted = apply_redactions(text, spans)

    assert "Rabi das" not in redacted
    assert "Noida CA" not in redacted
    assert "+91 7857388483" not in redacted
    assert "Name : [PERSON_1]" in redacted
    assert "Company : [ORGANIZATION_1]" in redacted
    assert "Phone : [PHONE_NUMBER_1]" in redacted


def test_fernet_encryption_round_trip(monkeypatch) -> None:
    """Original PII must be encrypted at rest and cleanly decryptable with the key."""
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "pii_encryption_key", key)

    secret = "Rabi das"
    ciphertext = encrypt_original(secret)

    assert ciphertext != secret
    assert ciphertext.startswith("gAAAA")
    assert decrypt_original(ciphertext) == secret
