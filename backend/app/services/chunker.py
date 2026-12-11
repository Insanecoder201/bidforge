"""Structure-aware chunker for parsed & anonymized RFP documents.

Rules:
  - Target chunk size: 50-800 tokens (cl100k_base via tiktoken)
  - Tables are kept atomic (never split mid-row)
  - Tracks section_hint from detected headers for citation provenance
"""

import asyncio
from dataclasses import dataclass
import re

import tiktoken

from app.services.parser import ParsedDocument

_ENCODER = tiktoken.get_encoding("cl100k_base")

_HEADER_RE = re.compile(
    r"^(\d+(\.\d+)+\s+\w)"   # multi-level numbered: "2.3.1 Scope"
    r"|^(\d+\.\s+[A-Z])"     # single-level numbered: "2. Security"
    r"|^(#{1,6}\s)"           # markdown: "## Overview"
    r"|^[A-Z][A-Z\s]{4,}$"   # ALL CAPS heading
)
_LIST_RE = re.compile(r"^(\s*[-*•]|\s*\d+[.)]\s)")


@dataclass
class Chunk:
    text: str
    chunk_index: int
    bid_project_id: str
    detected_type: str   # "paragraph" | "header" | "table" | "list_item"
    page_number: int
    section_hint: str
    token_count: int


def _count_tokens(text: str) -> int:
    return len(_ENCODER.encode(text))


def _classify_line(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return "empty"
    if _HEADER_RE.match(stripped):
        return "header"
    if _LIST_RE.match(stripped):
        return "list_item"
    return "paragraph"


def _table_to_text(table: list[list[str]]) -> str:
    return "\n".join(" | ".join(cell.strip() for cell in row) for row in table)


def _split_to_max(text: str, max_tokens: int) -> list[str]:
    """Split an oversized block at sentence boundaries, falling back to word boundaries."""
    if _count_tokens(text) <= max_tokens:
        return [text]

    sentences = re.split(r"(?<=[.!?])\s+", text)
    parts: list[str] = []
    current = ""
    for sentence in sentences:
        candidate = f"{current} {sentence}".strip()
        if _count_tokens(candidate) <= max_tokens:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = sentence
    if current:
        parts.append(current)

    final: list[str] = []
    for part in parts:
        if _count_tokens(part) <= max_tokens:
            final.append(part)
            continue
        # Fallback for run-on sentences exceeding max_tokens
        chunk = ""
        for word in part.split():
            candidate = f"{chunk} {word}".strip()
            if _count_tokens(candidate) <= max_tokens:
                chunk = candidate
            else:
                if chunk:
                    final.append(chunk)
                chunk = word
        if chunk:
            final.append(chunk)

    return final or [text[: max_tokens * 4]]


def _chunk_document_sync(
    parsed: ParsedDocument,
    bid_project_id: str,
    min_tokens: int = 50,
    max_tokens: int = 800,
) -> list[Chunk]:
    """Group lines by structure, keep tables atomic, and normalize chunk sizes."""
    raw: list[Chunk] = []
    section_hint = ""

    for page in parsed.pages:
        # 1. Tables first — always atomic (never split mid-row)
        for table in page.tables:
            table_text = _table_to_text(table)
            if table_text.strip():
                raw.append(
                    Chunk(
                        text=table_text,
                        chunk_index=0,
                        bid_project_id=bid_project_id,
                        detected_type="table",
                        page_number=page.page_number,
                        section_hint=section_hint,
                        token_count=_count_tokens(table_text),
                    )
                )

        # 2. Text — group consecutive same-type lines
        buf_lines: list[str] = []
        buf_type: str | None = None

        def _flush_buf() -> None:
            if not buf_lines or buf_type is None:
                return
            combined = "\n".join(buf_lines)
            for part in _split_to_max(combined, max_tokens):
                raw.append(
                    Chunk(
                        text=part,
                        chunk_index=0,
                        bid_project_id=bid_project_id,
                        detected_type=buf_type,
                        page_number=page.page_number,
                        section_hint=section_hint,
                        token_count=_count_tokens(part),
                    )
                )

        for line in page.text.splitlines():
            ltype = _classify_line(line)
            if ltype == "empty":
                _flush_buf()
                buf_lines.clear()
                buf_type = None
                continue

            if ltype == "header":
                _flush_buf()
                buf_lines.clear()
                buf_type = None
                section_hint = line.strip().lstrip("#").strip()
                raw.append(
                    Chunk(
                        text=line.strip(),
                        chunk_index=0,
                        bid_project_id=bid_project_id,
                        detected_type="header",
                        page_number=page.page_number,
                        section_hint=section_hint,
                        token_count=_count_tokens(line.strip()),
                    )
                )
                continue

            if buf_type is not None and ltype != buf_type:
                _flush_buf()
                buf_lines.clear()
            buf_type = ltype
            buf_lines.append(line.strip())

        _flush_buf()

    # 3. Merge tiny (< min_tokens) non-table chunks forward into their neighbor
    merged: list[Chunk] = []
    i = 0
    while i < len(raw):
        curr = raw[i]
        if (
            curr.detected_type != "table"
            and curr.token_count < min_tokens
            and i + 1 < len(raw)
            and raw[i + 1].detected_type != "table"
            and curr.token_count + raw[i + 1].token_count <= max_tokens
        ):
            nxt = raw[i + 1]
            combined_text = f"{curr.text}\n{nxt.text}"
            merged.append(
                Chunk(
                    text=combined_text,
                    chunk_index=0,
                    bid_project_id=bid_project_id,
                    detected_type=nxt.detected_type,
                    page_number=curr.page_number,
                    section_hint=nxt.section_hint or curr.section_hint,
                    token_count=_count_tokens(combined_text),
                )
            )
            i += 2
        else:
            merged.append(curr)
            i += 1

    # Assign final sequential chunk indices
    for idx, chunk in enumerate(merged):
        chunk.chunk_index = idx

    return merged


async def chunk_document(
    parsed: ParsedDocument,
    bid_project_id: str,
    min_tokens: int = 50,
    max_tokens: int = 800,
) -> list[Chunk]:
    """Chunk a ParsedDocument off the async event loop."""
    return await asyncio.to_thread(
        _chunk_document_sync, parsed, bid_project_id, min_tokens, max_tokens
    )
