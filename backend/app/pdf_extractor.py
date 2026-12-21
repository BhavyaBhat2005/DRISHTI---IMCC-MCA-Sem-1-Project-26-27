

from collections import Counter
from pathlib import Path
import re
from typing import Dict, List, Optional

ALLOWED_EXTENSIONS = {".pdf", ".txt"}
MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  
DEFAULT_MAX_CHUNK_CHARS = 1000
DEFAULT_OVERLAP_CHARS = 150


_HEADING_PATTERNS = [
    re.compile(
        r"^(?P<label>(?:chapter|part|section|clause|rule|article|schedule)\s+[ivxlcdm\d]+(?:\.\d+)*(?:\([a-z\d]+\))?)"
        r"(?:[\s.:–—-]+.*)?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?P<label>\d+(?:\.\d+){0,3})[\.)]\s+[A-Z][^\n]{2,100}$"
    ),
]

_PAGE_NUMBER_LINE_RE = re.compile(
    r"^\s*(?:page\s+\d+(?:\s+of\s+\d+)?|[-–—]?\s*\d+\s*[-–—]?)\s*$",
    re.IGNORECASE,
)
_HYPHEN_WRAP_RE = re.compile(r"([A-Za-z]{2,})-\n([a-z]{2,})")
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")


class DocumentExtractionError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _import_pymupdf():
    try:
        import pymupdf

        return pymupdf
    except ImportError:
        try:
            import fitz

            return fitz
        except ImportError as exc:
            raise DocumentExtractionError(
                "PyMuPDF is not installed. Run: pip install pymupdf",
                status_code=500,
            ) from exc


def validate_file(filename: str, file_bytes: bytes) -> str:

    if not filename:
        raise DocumentExtractionError("Filename is missing.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise DocumentExtractionError(
            f"Unsupported file type '{ext or 'unknown'}'. Allowed types: {allowed}."
        )

    if not file_bytes:
        raise DocumentExtractionError("Uploaded file is empty.")

    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise DocumentExtractionError(
            f"File exceeds the maximum allowed size of {max_mb} MB.",
            status_code=413,
        )

    if ext == ".pdf" and not file_bytes.lstrip().startswith(b"%PDF-"):
        raise DocumentExtractionError(
            "Invalid PDF file. The file contents do not match PDF format."
        )

    return ext


def clean_text(text: str) -> str:
    if not text:
        return ""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INVISIBLE_CHARS_RE.sub("", text)
    text = _HYPHEN_WRAP_RE.sub(r"\1\2", text)

    cleaned_lines: List[str] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if _PAGE_NUMBER_LINE_RE.match(line):
            continue
        cleaned_lines.append(line)

    cleaned = "\n".join(cleaned_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _strip_repeated_headers_footers(pages: List[Dict]) -> List[Dict]:
    """Remove top/bottom lines that repeat across most pages (common PDF headers/footers)."""
    if len(pages) < 3:
        return pages

    threshold = max(3, int(len(pages) * 0.6))
    first_lines = Counter()
    last_lines = Counter()

    for page in pages:
        lines = [ln.strip() for ln in page["text"].split("\n") if ln.strip()]
        if lines:
            first_lines[lines[0]] += 1
            if len(lines) > 1:
                last_lines[lines[-1]] += 1

    repeated = {
        line for line, count in first_lines.items()
        if count >= threshold and len(line) <= 120
    } | {
        line for line, count in last_lines.items()
        if count >= threshold and len(line) <= 120
    }

    if not repeated:
        return pages

    result: List[Dict] = []
    for page in pages:
        lines = page["text"].split("\n")
        filtered = [ln for ln in lines if ln.strip() not in repeated]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(filtered)).strip()
        result.append({"page": page["page"], "text": text})

    return result


def extract_pages_from_pdf(file_bytes: bytes) -> List[Dict]:
    """Extract cleaned text page by page from PDF bytes using PyMuPDF."""
    pymupdf = _import_pymupdf()

    try:
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise DocumentExtractionError(
            "Unable to open PDF. The file may be corrupted."
        ) from exc

    try:
        if doc.is_encrypted:
            raise DocumentExtractionError(
                "Password-protected PDFs are not supported. Please upload an unlocked PDF."
            )

        if len(doc) == 0:
            raise DocumentExtractionError("PDF contains no pages.")

        pages: List[Dict] = []
        for idx, page in enumerate(doc, start=1):
            raw_text = page.get_text("text") or ""
            cleaned = clean_text(raw_text)
            pages.append({"page": idx, "text": cleaned})

        pages = _strip_repeated_headers_footers(pages)
        non_empty_pages = [p for p in pages if p["text"]]

        if not non_empty_pages:
            raise DocumentExtractionError(
                "No selectable text was found in this PDF. "
                "It may be a scanned/image-only document."
            )

        return non_empty_pages
    finally:
        doc.close()


def extract_pages_from_txt(file_bytes: bytes) -> List[Dict]:
    """Decode and clean plain-text bytes."""
    decoded: Optional[str] = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            decoded = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if decoded is None:
        raise DocumentExtractionError("Unable to decode text file encoding.")

    cleaned = clean_text(decoded)
    if not cleaned:
        raise DocumentExtractionError("Text file contains no readable content.")

    return [{"page": 1, "text": cleaned}]


def _detect_section_label(line: str) -> Optional[str]:
    """Return a normalized section label if `line` looks like a heading, else None."""
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return None

    for pattern in _HEADING_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return re.sub(r"\s+", " ", match.group("label")).strip()

    # Short standalone ALL-CAPS headings (e.g., "DATA RETENTION")
    words = stripped.split()
    if 1 <= len(words) <= 8 and stripped.isupper() and any(ch.isalpha() for ch in stripped):
        return stripped

    return None


def _split_long_text(text: str, max_chars: int, overlap_chars: int) -> List[str]:
    """Split text exceeding `max_chars` at natural boundaries with overlap."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []

    if overlap_chars >= max_chars:
        overlap_chars = max_chars // 4

    chunks: List[str] = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + max_chars, length)

        if end < length:
            # Prefer breaking at a paragraph, sentence, or word boundary
            split_at = -1
            for sep in ("\n\n", "\n", ". ", "; ", " "):
                candidate = text.rfind(sep, start + max_chars // 2, end)
                if candidate != -1:
                    split_at = candidate + len(sep)
                    break
            if split_at != -1:
                end = split_at

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= length:
            break

        next_start = max(end - overlap_chars, start + 1)
        # Snap overlap start forward to the next word boundary if mid-word
        if next_start > 0 and next_start < length and not text[next_start - 1].isspace():
            ws = text.find(" ", next_start, end)
            if ws != -1:
                next_start = ws + 1

        start = next_start

    return chunks


def chunk_pages(
    pages: List[Dict],
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> List[Dict]:
    """Split extracted pages into section-aware chunks ready for RAG / matching.

    Output items contain: chunk_index, page, section_no, content
    (`section_no` and `content` match the `regulation_chunks` table columns).
    """
    sections: List[Dict] = []
    current_section: Optional[str] = None
    current_page: int = pages[0]["page"] if pages else 1
    buffer: List[str] = []

    def flush():
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            sections.append(
                {
                    "page": current_page,
                    "section_no": current_section,
                    "content": body,
                }
            )
        buffer = []

    for page in pages:
        page_num = page["page"]
        for line in page["text"].split("\n"):
            label = _detect_section_label(line)
            if label:
                flush()
                current_section = label
                current_page = page_num
                buffer.append(line.strip())
            else:
                if not buffer:
                    current_page = page_num
                buffer.append(line)

    flush()

    chunks: List[Dict] = []
    chunk_index = 0
    for sec in sections:
        parts = _split_long_text(sec["content"], max_chars, overlap_chars)
        for part in parts:
            chunks.append(
                {
                    "chunk_index": chunk_index,
                    "page": sec["page"],
                    "section_no": sec["section_no"],
                    "content": part,
                }
            )
            chunk_index += 1

    return chunks


def extract_document(
    filename: str,
    file_bytes: bytes,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> Dict:
    """Validate, extract, clean, and chunk a PDF or TXT document from bytes."""
    ext = validate_file(filename, file_bytes)

    if ext == ".pdf":
        pages = extract_pages_from_pdf(file_bytes)
    else:
        pages = extract_pages_from_txt(file_bytes)

    full_text = "\n\n".join(p["text"] for p in pages)
    chunks = chunk_pages(pages, max_chars=max_chars, overlap_chars=overlap_chars)
    words = full_text.split()

    return {
        "filename": Path(filename).name,
        "file_type": ext.lstrip("."),
        "size_bytes": len(file_bytes),
        "page_count": len(pages),
        "word_count": len(words),
        "char_count": len(full_text),
        "chunk_count": len(chunks),
        "preview": full_text[:1000],
        "chunks": chunks,
    }


def extract_document_from_path(
    file_path: str,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> Dict:
    """Helper for CLI/ingestion scripts (e.g., parsing Indian Act/Rule PDFs)."""
    path = Path(file_path)
    if not path.is_file():
        raise DocumentExtractionError(f"File not found: {file_path}", status_code=404)

    return extract_document(
        filename=path.name,
        file_bytes=path.read_bytes(),
        max_chars=max_chars,
        overlap_chars=overlap_chars,
    )
