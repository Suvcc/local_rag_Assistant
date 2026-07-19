from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from backend.app.errors import AppError
from backend.app.services.pdf_processing import extract_chunks, inspect_pdf


def test_extraction_preserves_physical_pages(settings, tmp_path: Path, pdf_bytes: bytes) -> None:
    path = tmp_path / "manual.pdf"
    path.write_bytes(pdf_bytes)
    assert inspect_pdf(path).page_count == 2
    chunks = extract_chunks(path, settings)
    assert {chunk.page_number for chunk in chunks} == {1, 2}
    assert all(chunk.text for chunk in chunks)


def test_image_only_pdf_is_rejected(settings, tmp_path: Path) -> None:
    document = pymupdf.open()
    document.new_page()
    path = tmp_path / "scan.pdf"
    document.save(path)
    document.close()
    with pytest.raises(AppError) as error:
        extract_chunks(path, settings)
    assert error.value.code == "no_extractable_text"

