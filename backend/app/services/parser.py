"""Structure-aware document parser for PDF, DOCX, and plain-text RFPs."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
import re

import pdfplumber
from docx import Document as DocxDocument

from app.config import settings

# Internal lowercase->uppercase transition signals broken ligature/CID
# extraction (e.g. "aWendance", "OperaJons").
_MIDWORD_CAPS_RE = re.compile(r"[a-z][A-Z]")
_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@dataclass
class PageContent:
    page_number: int
    text: str
    tables: list[list[list[str]]] = field(default_factory=list)


@dataclass
class ParsedDocument:
    filename: str
    pages: list[PageContent]


def _extraction_quality(text: str) -> float:
    """Heuristic [0..1]: fraction of word tokens free of mid-word-caps garbage."""
    words = _WORD_RE.findall(text)
    if not words:
        return 1.0
    garbled = sum(1 for w in words if _MIDWORD_CAPS_RE.search(w))
    return 1.0 - (garbled / len(words))


def _extract_pymupdf(path: str) -> list[str]:
    """Extract per-page text via PyMuPDF (honors font ToUnicode tables)."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []
    try:
        out: list[str] = []
        with fitz.open(path) as doc:
            for page in doc:
                out.append(page.get_text("text") or "")
        return out
    except Exception:
        return []


def _ocr_page(path: str, page_index: int) -> str | None:
    """Last-resort OCR via pytesseract if the tesseract binary is installed."""
    try:
        import io

        import fitz
        import pytesseract  # type: ignore[import-untyped]
        from PIL import Image  # type: ignore[import-untyped]
    except ImportError:
        return None
    try:
        with fitz.open(path) as doc:
            pix = doc[page_index].get_pixmap(dpi=200)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
        return pytesseract.image_to_string(img) or None
    except Exception:
        return None


def _parse_pdf_sync(path: str) -> ParsedDocument:
    pages: list[PageContent] = []
    fitz_pages = _extract_pymupdf(path)

    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            pp_text = page.extract_text() or ""
            candidates = [pp_text]
            if i < len(fitz_pages):
                candidates.append(fitz_pages[i])

            text = max(candidates, key=_extraction_quality)

            if _extraction_quality(text) < settings.extraction_quality_threshold:
                ocr = _ocr_page(path, i)
                if ocr and _extraction_quality(ocr) > _extraction_quality(text):
                    text = ocr

            raw_tables = page.extract_tables() or []
            tables = [
                [[cell or "" for cell in row] for row in table]
                for table in raw_tables
            ]
            pages.append(PageContent(page_number=i + 1, text=text, tables=tables))

    return ParsedDocument(filename=Path(path).name, pages=pages)


def _parse_docx_sync(path: str) -> ParsedDocument:
    doc = DocxDocument(path)
    text_lines: list[str] = []
    tables: list[list[list[str]]] = []

    for block in doc.element.body:
        tag = block.tag.split("}")[-1]
        if tag == "p":
            # Read w:t leaf nodes directly to avoid python-docx nested text duplication.
            text = "".join(n.text or "" for n in block.iter(f"{{{_WNS}}}t"))
            if text.strip():
                text_lines.append(text.strip())
        elif tag == "tbl":
            rows = []
            for row in block.iter(f"{{{_WNS}}}tr"):
                cells = [
                    "".join(n.text or "" for n in cell.iter(f"{{{_WNS}}}t"))
                    for cell in row.iter(f"{{{_WNS}}}tc")
                ]
                rows.append(cells)
            if rows:
                tables.append(rows)

    page = PageContent(page_number=1, text="\n".join(text_lines), tables=tables)
    return ParsedDocument(filename=Path(path).name, pages=[page])


def _parse_text_sync(path: str) -> ParsedDocument:
    content = Path(path).read_text(encoding="utf-8", errors="replace")
    page = PageContent(page_number=1, text=content, tables=[])
    return ParsedDocument(filename=Path(path).name, pages=[page])


async def parse_document(path: str) -> ParsedDocument:
    """Dispatch document parsing off the async event loop by file extension."""
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return await asyncio.to_thread(_parse_pdf_sync, path)
    if ext in (".docx", ".doc"):
        return await asyncio.to_thread(_parse_docx_sync, path)
    if ext in (".txt", ".md"):
        return await asyncio.to_thread(_parse_text_sync, path)
    raise ValueError(f"Unsupported file type: {ext}")
