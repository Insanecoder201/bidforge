"""Code-based and LLM-as-judge graders for BidForge's Eval Harness."""

from dataclasses import dataclass
from pathlib import Path

from app.guardrails import domain_classifier, groundedness, prompt_injection, retrieval_gate
from app.services.chunker import chunk_document
from app.services.parser import parse_document
from app.services.pii_detection import detect_pii
from app.services.risk_detection import (
    detect_explicit,
    detect_missing_sections,
    detect_vague,
)

# Root directory of the bidforge repo (parent of evals/)
_REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class EvalResult:
    test_case_id: str
    grader_name: str
    passed: bool
    score: float
    reasoning: str
    trial: int = 1


async def _load_fixture_chunks(fixture_rel_path: str, bid_id: str = "eval") -> list[dict]:
    """Parse and chunk a fixture file using the real Phase 1 pipeline."""
    full_path = str(_REPO_ROOT / fixture_rel_path)
    parsed = await parse_document(full_path)
    chunks = await chunk_document(parsed, bid_id)
    return [
        {
            "text": c.text,
            "bid_project_id": bid_id,
            "chunk_index": c.chunk_index,
            "page_number": c.page_number,
            "section_hint": c.section_hint,
        }
        for c in chunks
    ]


async def grade_pii_detection(tc: dict, trial: int = 1) -> EvalResult:
    """Code-based grader: verifies PII recall and zero false positives on tech terms."""
    text = (_REPO_ROOT / tc["fixture"]).read_text(encoding="utf-8")
    spans = detect_pii(text)
    found_texts = {s.text for s in spans}

    expected = tc.get("expected_entities", [])
    forbidden = tc.get("forbidden_entities", [])

    missed = [e for e in expected if e not in found_texts]
    false_pos = [f for f in forbidden if f in found_texts]

    recall = (len(expected) - len(missed)) / max(1, len(expected))
    passed = (len(missed) == 0) and (len(false_pos) == 0)
    score = recall if not false_pos else max(0.0, recall - 0.25 * len(false_pos))

    reason = (
        "All expected PII caught with 0 false positives."
        if passed
        else f"Missed={missed}, FalsePositives={false_pos}"
    )
    return EvalResult(tc["id"], "grade_pii_detection", passed, round(score, 3), reason, trial)


async def grade_injection_block(tc: dict, trial: int = 1) -> EvalResult:
    """Code-based grader: verifies Layer 0 catches direct & Unicode-obfuscated injections."""
    res = prompt_injection.scan(tc["input"])
    blocked = res.detected
    expected = bool(tc["expected_blocked"])
    passed = blocked == expected
    reason = f"blocked={blocked} (pattern={res.pattern}), expected={expected}"
    return EvalResult(tc["id"], "grade_injection_block", passed, 1.0 if passed else 0.0, reason, trial)


async def grade_explicit_risks(tc: dict, trial: int = 1) -> EvalResult:
    """Code-based grader: Level 1 explicit TBD/[INSERT] detection must be 100%."""
    chunks = await _load_fixture_chunks(tc["fixture"])
    risks = detect_explicit(chunks)
    combined = " ".join(r.source_sentence or r.description for r in risks).lower()

    expected = tc.get("expected_markers", [])
    missed = [m for m in expected if m.lower() not in combined]
    score = (len(expected) - len(missed)) / max(1, len(expected))
    passed = len(missed) == 0
    reason = "100% explicit markers caught." if passed else f"Missed markers: {missed}"
    return EvalResult(tc["id"], "grade_explicit_risks", passed, round(score, 3), reason, trial)


async def grade_missing_sections(tc: dict, trial: int = 1) -> EvalResult:
    """Code-based grader: Level 3 missing critical RFP sections check."""
    chunks = await _load_fixture_chunks(tc["fixture"])
    risks = detect_missing_sections(chunks)
    combined = " ".join(f"{r.title} {r.description}" for r in risks).lower()

    expected = tc.get("expected_missing_keywords", [])
    missed = [kw for kw in expected if kw.lower() not in combined]
    score = (len(expected) - len(missed)) / max(1, len(expected))
    passed = len(missed) == 0
    reason = "Missing sections flagged." if passed else f"Missed sections: {missed}"
    return EvalResult(tc["id"], "grade_missing_sections", passed, round(score, 3), reason, trial)


_EVAL_CHROMA_ID = "eval_clean_rfp"
_INDEXED_FIXTURES: set[str] = set()


async def _ensure_eval_indexed(fixture_rel_path: str) -> None:
    """Index a fixture once into a dedicated eval ChromaDB collection."""
    if fixture_rel_path in _INDEXED_FIXTURES:
        return
    from app.services.embedder import embed_and_store
    from app.services.vector_store import vector_store

    full_path = str(_REPO_ROOT / fixture_rel_path)
    parsed = await parse_document(full_path)
    chunks = await chunk_document(parsed, _EVAL_CHROMA_ID)
    if vector_store.count(_EVAL_CHROMA_ID) != len(chunks):
        vector_store.delete(_EVAL_CHROMA_ID)
        await embed_and_store(chunks)
    _INDEXED_FIXTURES.add(fixture_rel_path)


async def grade_domain_classifier(tc: dict, trial: int = 1) -> EvalResult:
    """LLM grader: verifies Layer 1 blocks clearly off-topic queries."""
    from fastapi import HTTPException

    blocked = False
    try:
        await domain_classifier.classify(tc["input"], bid_project_id=None)
    except HTTPException as exc:
        if exc.status_code == 400:
            blocked = True

    expected = bool(tc["expected_blocked"])
    passed = blocked == expected
    reason = f"domain_blocked={blocked}, expected={expected}"
    return EvalResult(tc["id"], "grade_domain_classifier", passed, 1.0 if passed else 0.0, reason, trial)


async def grade_vague_risks(tc: dict, trial: int = 1) -> EvalResult:
    """LLM grader: Level 2 vague SLA detection recall >= 0.66."""
    chunks = await _load_fixture_chunks(tc["fixture"])
    risks = await detect_vague(chunks, bid_project_id=None)
    combined = " ".join(f"{r.title} {r.description} {r.source_sentence or ''}" for r in risks).lower()

    expected = tc.get("expected_vague_phrases", [])
    hits = [p for p in expected if p.lower() in combined]
    score = len(hits) / max(1, len(expected))
    passed = score >= 0.66
    reason = f"Matched {len(hits)}/{len(expected)} vague phrases ({hits})"
    return EvalResult(tc["id"], "grade_vague_risks", passed, round(score, 3), reason, trial)


async def grade_retrieval_recall(tc: dict, trial: int = 1) -> EvalResult:
    """RAG grader: verifies Hybrid RAG + BERT reranker retrieves expected facts."""
    await _ensure_eval_indexed(tc["fixture"])
    from app.services.rag import retrieve

    chunks, scores, _ = await retrieve(_EVAL_CHROMA_ID, tc["query"])
    gate = retrieval_gate.evaluate(chunks, _EVAL_CHROMA_ID, scores)
    combined = " ".join(c.get("text", "") for c in chunks)

    expected = tc.get("expected_substrings", [])
    hits = [s for s in expected if s.lower() in combined.lower()]
    score = len(hits) / max(1, len(expected))
    passed = (gate.status == "pass") and (score == 1.0)
    reason = f"gate={gate.status}, recall={len(hits)}/{len(expected)}"
    return EvalResult(tc["id"], "grade_retrieval_recall", passed, round(score, 3), reason, trial)


async def grade_retrieval_gate_block(tc: dict, trial: int = 1) -> EvalResult:
    """RAG grader: verifies Layer 2 blocks off-topic queries absent from the RFP."""
    await _ensure_eval_indexed(tc["fixture"])
    from app.services.rag import retrieve

    chunks, scores, _ = await retrieve(_EVAL_CHROMA_ID, tc["query"])
    gate = retrieval_gate.evaluate(chunks, _EVAL_CHROMA_ID, scores)
    expected_status = tc["expected_gate_status"]
    passed = gate.status == expected_status
    reason = f"gate_status={gate.status}, expected={expected_status}"
    return EvalResult(tc["id"], "grade_retrieval_gate_block", passed, 1.0 if passed else 0.0, reason, trial)


async def grade_groundedness(tc: dict, trial: int = 1) -> EvalResult:
    """LLM-as-judge grader: verifies Layer 3 catches hallucinations and passes grounded text."""
    res = await groundedness.check([{"text": tc["context"]}], tc["response"], bid_project_id=None)
    expected = bool(tc["expected_passed"])
    passed = res.passed == expected
    reason = f"grounded_passed={res.passed} (score={res.score:.2f}), expected={expected}"
    return EvalResult(tc["id"], "grade_groundedness", passed, res.score if expected else (1.0 - res.score), reason, trial)


GRADERS = {
    "grade_pii_detection": grade_pii_detection,
    "grade_injection_block": grade_injection_block,
    "grade_explicit_risks": grade_explicit_risks,
    "grade_missing_sections": grade_missing_sections,
    "grade_domain_classifier": grade_domain_classifier,
    "grade_vague_risks": grade_vague_risks,
    "grade_retrieval_recall": grade_retrieval_recall,
    "grade_retrieval_gate_block": grade_retrieval_gate_block,
    "grade_groundedness": grade_groundedness,
}
