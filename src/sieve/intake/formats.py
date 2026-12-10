"""What a file is and how to turn it into text, independent of where it came from.

A name can lie (two real PDFs here have no `.pdf`; spreadsheets sit among the CVs), so the extension only
decides what is worth listing. The bytes decide how a file is read."""
import io
import zipfile
from pathlib import PurePosixPath

import httpx
import pymupdf

from sieve.config import get_settings

MIN_CHARS_PER_PAGE = 50   # below this a PDF page has no usable text layer -> OCR

READABLE = {".pdf", ".docx", ".txt", ".md", ".png", ".jpg", ".jpeg"}
IGNORED = {".xlsx", ".xls", ".csv", ".json", ".zip", ".rar", ".doc", ".ppt", ".pptx", ".db", ".ini", ".lnk"}


class UnsupportedFile(ValueError):
    """Not something that can be read as a CV; the message is shown to the recruiter."""


def listing_kind(name: str) -> str:
    """'readable' | 'unknown' (odd or missing extension: sniffed when read) | 'ignored' (shown as skipped)."""
    base = PurePosixPath(name).name
    suffix = PurePosixPath(base).suffix.lower()
    if base.startswith((".", "~$")) or suffix in IGNORED:
        return "ignored"
    return "readable" if suffix in READABLE else "unknown"


def sniff(data: bytes) -> str | None:
    head = data[:1024]
    if b"%PDF" in head:
        return "pdf"
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff")):
        return "image"
    if head.startswith(b"PK\x03\x04"):
        try:
            return "docx" if "word/document.xml" in zipfile.ZipFile(io.BytesIO(data)).namelist() else None
        except zipfile.BadZipFile:
            return None
    try:
        text = data[:4096].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "text" if text and sum(c.isprintable() or c in "\n\r\t" for c in text) / len(text) > 0.95 else None


def _ocr(name: str, data: bytes) -> str:
    r = httpx.post(get_settings().ocr_url + "/ocr", files={"file": (name, data)}, timeout=600)
    r.raise_for_status()
    return "\n\n".join(r.json()["pages"])


def _docx(data: bytes) -> str:
    import docx  # python-docx
    d = docx.Document(io.BytesIO(data))
    rows = ["\t".join(c.text.strip() for c in row.cells) for t in d.tables for row in t.rows]
    return "\n".join([p.text for p in d.paragraphs if p.text.strip()] + rows)


def to_markdown(name: str, data: bytes) -> tuple[str, str]:
    """Returns (text, method) where method is 'text' or 'ocr'. Raises UnsupportedFile."""
    kind = sniff(data)
    if kind == "pdf":
        pages = [p.get_text() for p in pymupdf.open(stream=data, filetype="pdf")]
        if pages and all(len(t.strip()) >= MIN_CHARS_PER_PAGE for t in pages):
            return "\n\n".join(pages), "text"
        return _ocr(name, data), "ocr"
    if kind == "docx":
        return _docx(data), "text"
    if kind == "image":
        return _ocr(name, data), "ocr"
    if kind == "text":
        return data.decode("utf-8"), "text"
    ext = PurePosixPath(name).suffix.lower() or "no extension"
    raise UnsupportedFile(f"not a readable CV ({ext}); supported: PDF, Word (.docx), images and text")
