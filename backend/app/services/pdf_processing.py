from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from backend.app.config import Settings
from backend.app.errors import AppError


@dataclass(frozen=True)
class PdfInfo:
    page_count: int


@dataclass(frozen=True)
class TextChunk:
    page_number: int
    chunk_index: int
    text: str


def inspect_pdf(path: Path) -> PdfInfo:
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise AppError(400, "encrypted_pdf", "Password-protected PDFs are not supported")
            if document.page_count < 1:
                raise AppError(400, "empty_pdf", "The PDF does not contain any pages")
            return PdfInfo(page_count=document.page_count)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(400, "invalid_pdf", "The uploaded file is not a readable PDF") from exc


def _normalize_block(text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line)


def _split_page(text: str, settings: Settings) -> list[str]:
    target = settings.chunk_target_chars
    hard_max = settings.chunk_max_chars
    overlap = min(settings.chunk_overlap_chars, target // 2)
    if len(text) <= hard_max:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)
    separators = ("\n\n", ". ", "; ", ": ", " ")
    while start < length:
        if length - start <= hard_max:
            end = length
        else:
            preferred_end = min(start + target, length)
            lower_bound = start + max(target // 2, 1)
            end = -1
            window = text[lower_bound:preferred_end]
            for separator in separators:
                relative = window.rfind(separator)
                if relative >= 0:
                    candidate = lower_bound + relative + len(separator)
                    end = max(end, candidate)
            if end < lower_bound:
                extended_end = min(start + hard_max, length)
                extended = text[preferred_end:extended_end]
                boundary = extended.find(" ")
                end = preferred_end + boundary + 1 if boundary >= 0 else extended_end
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        next_start = max(end - overlap, start + 1)
        while next_start < end and not text[next_start].isspace():
            next_start += 1
        start = min(next_start, end)
    return chunks


def extract_chunks(path: Path, settings: Settings) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise AppError(400, "encrypted_pdf", "Password-protected PDFs are not supported")
            for page_index, page in enumerate(document):
                blocks = page.get_text("blocks", sort=True)
                paragraphs = [
                    normalized
                    for block in blocks
                    if len(block) >= 7 and block[6] == 0
                    if (normalized := _normalize_block(str(block[4])))
                ]
                page_text = "\n\n".join(paragraphs).strip()
                if not page_text:
                    continue
                for chunk_index, chunk in enumerate(_split_page(page_text, settings)):
                    chunks.append(
                        TextChunk(
                            page_number=page_index + 1,
                            chunk_index=chunk_index,
                            text=chunk,
                        )
                    )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(422, "pdf_extraction_failed", "Text extraction failed") from exc
    if not chunks:
        raise AppError(
            422,
            "no_extractable_text",
            "No extractable text was found. Image-only PDFs require OCR, which is outside v1.",
        )
    return chunks

