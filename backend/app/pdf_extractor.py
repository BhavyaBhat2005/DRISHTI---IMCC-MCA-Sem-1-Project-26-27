from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import re

ALLOWED_EXTENSIONS = {".pdf", ".txt"}
MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_CHUNK_CHARS = 1000
DEFAULT_OVERLAP_CHARS = 150

HEADING_PATTERNS = [
    re.compile(
        r"^(?P<label>(?:chapter|part|section|clause|rule|article|schedule)\s+[ivxlcdm\d]+(?:\.\d+)*(?:\([a-z\d]+\))?)"
        r"(?:[\s.:–—-]+.*)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?P<label>\d+(?:\.\d+){0,3})[\.)]\s+[A-Z][^\n]{2,100}$"),
]

PAGE_NUMBER_LINE_RE = re.compile(
    r"^\s*(?:page\s+\d+(?:\s+of\s+\d+)?|[-–—]?\s*\d+\s*[-–—]?)\s*$",
    re.IGNORECASE,
)
HYPHEN_WRAP_RE = re.compile(r"([A-Za-z]{2,})-\n([a-z]{2,})")
INVISIBLE_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")

FRAMEWORK_KEYWORDS = {
    "DPDP Act": ["dpdp", "digital personal data protection", "data fiduciary", "data principal", "consent manager"],
    "IT Rules": ["it rules", "information technology act", "it act", "intermediary guidelines", "spdi"],
    "CERT-In": ["cert-in", "cert in", "cyber security incident", "70b", "6 hours", "180 days"],
    "MeitY": ["meity", "ministry of electronics"],
    "Digital India": ["digital india"],
    "GDPR": ["gdpr", "general data protection regulation", "article 46", "data controller", "eea"],
}

CATEGORY_KEYWORDS = {
    "Consent & transparency": [
        "consent", "notice", "purpose", "transparency", "withdraw", "opt-out", "opt out", "cookies",
    ],
    "Data collection": [
        "collect", "information we gather", "personal data", "personal information", "sensitive personal", "children", "minor",
    ],
    "Data sharing": [
        "share", "disclose", "third party", "third-party", "vendor", "processor", "service provider", "cross-border", "international transfer", "globally",
    ],
    "Data subject rights": [
        "access", "correct", "correction", "rectify", "erase", "erasure", "delete", "portability", "grievance", "dpo", "data protection officer", "rights",
    ],
    "Security safeguards": [
        "security", "encrypt", "encryption", "safeguard", "ssl", "tls", "firewall", "access control", "breach", "incident", "unauthorized",
    ],
    "Retention & deletion": [
        "retention", "retain", "store", "storage", "delete", "deletion", "disposal", "archive", "how long", "years", "months", "days",
    ],
}

COMPLIANCE_CHECKS = [
    {
        "check_id": "CON-01",
        "category": "Consent & transparency",
        "title": "Notice and purpose of processing",
        "framework": "DPDP Act, Section 5",
        "strong_keywords": ["notice", "purpose", "lawful basis", "why we collect"],
        "detail_keywords": ["specified", "explicit", "inform", "privacy notice", "use your"],
        "manual_keywords": [],
        "gap": "Purpose of processing or notice wording is unclear or incomplete.",
        "recommendation": "Clearly list each purpose for collecting personal data in plain language.",
    },
    {
        "check_id": "CON-02",
        "category": "Consent & transparency",
        "title": "Consent and withdrawal process",
        "framework": "DPDP Act, Section 6",
        "strong_keywords": ["consent", "withdraw consent", "withdraw your consent"],
        "detail_keywords": ["withdraw", "revoke", "opt-out", "opt out", "unsubscribe", "manage preferences"],
        "manual_keywords": ["implied consent", "deemed consent"],
        "gap": "Consent withdrawal steps are not clearly explained.",
        "recommendation": "Add simple instructions showing how users can withdraw consent at any time.",
    },
    {
        "check_id": "COL-01",
        "category": "Data collection",
        "title": "Categories of personal data collected",
        "framework": "IT Rules, Rule 4",
        "strong_keywords": ["personal data", "personal information", "data we collect", "information we collect"],
        "detail_keywords": ["name", "email", "phone", "address", "ip address", "device", "payment", "location"],
        "manual_keywords": [],
        "gap": "Specific categories of personal data collected are not clearly listed.",
        "recommendation": "List the exact types of personal and technical data collected from users.",
    },
    {
        "check_id": "COL-02",
        "category": "Data collection",
        "title": "Children's data safeguards",
        "framework": "DPDP Act, Section 9",
        "strong_keywords": ["child", "children", "minor", "under 18", "parental consent"],
        "detail_keywords": ["verifiable", "guardian", "parent", "do not knowingly collect"],
        "manual_keywords": ["under 13", "under 16", "minor"],
        "gap": "Handling of children's or minors' personal data is not stated.",
        "recommendation": "Specify age limits and verifiable parental consent rules if minors can use the service.",
    },
    {
        "check_id": "SHR-01",
        "category": "Data sharing",
        "title": "Third-party sharing and processors",
        "framework": "DPDP Act, Section 8",
        "strong_keywords": ["third party", "third-party", "service provider", "vendor", "processor", "partners"],
        "detail_keywords": ["contract", "confidential", "share", "disclose", "only for", "do not sell"],
        "manual_keywords": ["affiliates", "business partners"],
        "gap": "Third-party disclosure terms or processor obligations are missing.",
        "recommendation": "Identify categories of recipients and confirm contractual privacy obligations.",
    },
    {
        "check_id": "SHR-02",
        "category": "Data sharing",
        "title": "Confirm cross-border transfer safeguards",
        "framework": "DPDP Act, Section 16 / GDPR Article 46",
        "strong_keywords": ["cross-border", "international transfer", "outside india", "outside your country", "transfer data", "globally"],
        "detail_keywords": ["standard contractual clauses", "scc", "adequacy", "safeguard", "jurisdiction", "data localization"],
        "manual_keywords": ["globally", "worldwide", "other countries", "international"],
        "gap": "Transfer mechanisms and destination jurisdictions require validation.",
        "recommendation": "Document transfer safeguards and ask legal counsel to review applicable restrictions.",
    },
    {
        "check_id": "DSR-01",
        "category": "Data subject rights",
        "title": "Access, correction, and erasure rights",
        "framework": "DPDP Act, Sections 11-12",
        "strong_keywords": ["access", "correct", "correction", "rectification", "erase", "erasure", "right to delete"],
        "detail_keywords": ["request", "update", "modify", "remove", "copy of your data"],
        "manual_keywords": [],
        "gap": "User rights to access, correct, or erase data are not fully stated.",
        "recommendation": "Explain how users can request access, updates, or deletion of their personal data.",
    },
    {
        "check_id": "DSR-02",
        "category": "Data subject rights",
        "title": "Grievance redressal and contact channel",
        "framework": "DPDP Act, Section 13 / IT Rules",
        "strong_keywords": ["grievance", "data protection officer", "dpo", "contact us", "complaint"],
        "detail_keywords": ["email", "response", "timeline", "days", "officer", "address"],
        "manual_keywords": [],
        "gap": "Grievance officer details or response timelines are missing.",
        "recommendation": "Add a named contact or email address and expected response timeline for requests.",
    },
    {
        "check_id": "SEC-01",
        "category": "Security safeguards",
        "title": "Technical and organizational security controls",
        "framework": "DPDP Act, Section 8(5) / IT Rules",
        "strong_keywords": ["security", "safeguard", "encrypt", "encryption", "protect"],
        "detail_keywords": ["tls", "ssl", "aes", "access control", "authentication", "audit", "iso 27001"],
        "manual_keywords": [],
        "gap": "Concrete security safeguards are not described in sufficient detail.",
        "recommendation": "State key protections such as encryption in transit/at rest and access controls.",
    },
    {
        "check_id": "SEC-02",
        "category": "Security safeguards",
        "title": "Personal data breach reporting",
        "framework": "DPDP Act, Section 8(6) / CERT-In",
        "strong_keywords": ["breach", "security incident", "cyber incident", "unauthorized access"],
        "detail_keywords": ["notify", "report", "cert-in", "board", "6 hours", "promptly"],
        "manual_keywords": [],
        "gap": "Data breach notification process or timelines are not mentioned.",
        "recommendation": "Document how affected users and authorities will be notified after an incident.",
    },
    {
        "check_id": "RET-01",
        "category": "Retention & deletion",
        "title": "Verify retention schedule ownership",
        "framework": "DPDP Act, Section 8(7)",
        "strong_keywords": ["retain", "retention", "keep your data", "storage period", "how long"],
        "detail_keywords": ["months", "years", "days", "schedule", "after closure", "no longer needed"],
        "manual_keywords": ["as long as necessary", "as long as needed", "indefinitely"],
        "gap": "No category-specific retention period or clear criteria was found.",
        "recommendation": "Define retention timelines for each data category and assign policy ownership.",
    },
    {
        "check_id": "RET-02",
        "category": "Retention & deletion",
        "title": "Deletion and erasure triggers",
        "framework": "DPDP Act, Section 8(7)",
        "strong_keywords": ["erase", "delete", "deletion", "disposal", "destroy"],
        "detail_keywords": ["account deletion", "withdraw", "purpose fulfilled", "anonymize", "securely"],
        "manual_keywords": [],
        "gap": "Triggers for permanent data deletion or anonymization are unclear.",
        "recommendation": "Specify when data is deleted or anonymized (e.g., account closure or purpose completion).",
    },
]

DASHBOARD_CATEGORIES = [
    "Consent & transparency",
    "Data collection",
    "Data sharing",
    "Data subject rights",
    "Security safeguards",
    "Retention & deletion",
]


class DocumentExtractionError(Exception):
    def __init__(self, message, status_code=400):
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


def validate_file(filename, file_bytes):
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


def clean_text(text):
    if not text:
        return ""

    text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = INVISIBLE_CHARS_RE.sub("", text)
    text = HYPHEN_WRAP_RE.sub(r"\1\2", text)

    cleaned_lines = []
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if PAGE_NUMBER_LINE_RE.match(line):
            continue
        cleaned_lines.append(line)

    cleaned = "\n".join(cleaned_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _strip_repeated_headers_footers(pages):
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

    result = []
    for page in pages:
        lines = page["text"].split("\n")
        filtered = [ln for ln in lines if ln.strip() not in repeated]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(filtered)).strip()
        result.append({"page": page["page"], "text": text})

    return result


def extract_pages_from_pdf(file_bytes):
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

        pages = []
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


def extract_pages_from_txt(file_bytes):
    decoded = None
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


def _detect_section_label(line):
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return None

    for pattern in HEADING_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return re.sub(r"\s+", " ", match.group("label")).strip()

    words = stripped.split()
    if 1 <= len(words) <= 8 and stripped.isupper() and any(ch.isalpha() for ch in stripped):
        return stripped

    return None


def _split_long_text(text, max_chars, overlap_chars):
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []

    if overlap_chars >= max_chars:
        overlap_chars = max_chars // 4

    chunks = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + max_chars, length)

        if end < length:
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
        if next_start > 0 and next_start < length and not text[next_start - 1].isspace():
            ws = text.find(" ", next_start, end)
            if ws != -1:
                next_start = ws + 1

        start = next_start

    return chunks


_NEGATION_PREFIX_RE = re.compile(
    r"(?:\b(?:not|never|without|neither|nor|cannot|can't|don't|doesn't|do\s+not|does\s+not|no)\b)\s+(?:\w+\s+){0,2}$",
    re.IGNORECASE,
)


def _keyword_matches(text_lower, keywords):
    """Match keywords on word boundaries and ignore directly negated mentions
    (e.g. 'we do not encrypt' should not count as matching 'encrypt')."""
    found = []
    for kw in keywords:
        kw_l = kw.strip().lower()
        if not kw_l:
            continue
        pattern = re.compile(r"(?<!\w)" + re.escape(kw_l) + r"(?!\w)")
        skip_neg = kw_l.startswith(("no ", "not ", "do not ", "does not ", "never ", "without "))
        for match in pattern.finditer(text_lower):
            if not skip_neg:
                prefix = text_lower[max(0, match.start() - 32):match.start()]
                if _NEGATION_PREFIX_RE.search(prefix):
                    continue
            found.append(kw)
            break
    return found


def _detect_categories(text):
    text_lower = text.lower()
    scores = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        hits = _keyword_matches(text_lower, keywords)
        if hits:
            scores[category] = len(hits)

    ordered = sorted(scores.keys(), key=lambda c: scores[c], reverse=True)
    primary = ordered[0] if ordered else "General"
    return ordered, primary


def _detect_frameworks(text):
    text_lower = text.lower()
    found = []
    for name, keywords in FRAMEWORK_KEYWORDS.items():
        if _keyword_matches(text_lower, keywords):
            found.append(name)
    return found


def _smart_truncate(text, max_len):
    """Truncate at a sentence/word boundary instead of mid-word. Returns (text, was_truncated)."""
    if len(text) <= max_len:
        return text, False
    window = text[:max_len]
    idx = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if idx >= max_len // 2:
        return window[: idx + 1].rstrip(), True
    sp = window.rfind(" ")
    if sp >= max_len // 2:
        return window[:sp].rstrip(" ,;:") + "…", True
    return window.rstrip() + "…", True


def _get_evidence_snippet(text, keywords, max_len=400):
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    for sentence in sentences:
        s_clean = " ".join(sentence.split())
        if not s_clean:
            continue
        s_lower = s_clean.lower()
        if any(kw in s_lower for kw in keywords):
            return _smart_truncate(s_clean, max_len)[0]

    fallback = " ".join(text.split())
    return _smart_truncate(fallback, max_len)[0]


def chunk_pages(pages, max_chars=DEFAULT_MAX_CHUNK_CHARS, overlap_chars=DEFAULT_OVERLAP_CHARS):
    sections = []
    current_section = None
    current_page = pages[0]["page"] if pages else 1
    buffer = []

    def flush():
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            sections.append({
                "page": current_page,
                "section_no": current_section,
                "content": body,
            })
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

    chunks = []
    chunk_index = 0
    for sec in sections:
        parts = _split_long_text(sec["content"], max_chars, overlap_chars)
        for part in parts:
            categories, primary_category = _detect_categories(part)
            chunks.append({
                "chunk_index": chunk_index,
                "page": sec["page"],
                "section_no": sec["section_no"],
                "primary_category": primary_category,
                "categories": categories,
                "frameworks_mentioned": _detect_frameworks(part),
                "content": part,
            })
            chunk_index += 1

    return chunks


def _score_to_status(coverage_percent, manual_review_count):
    if manual_review_count > 0 and coverage_percent < 85:
        return "Requires Manual Review"
    if coverage_percent >= 80:
        return "Addressed"
    if coverage_percent >= 35:
        return "Partially Addressed"
    return "Not Identified"


def build_findings_and_summaries(chunks, page_count):
    findings = []

    for check in COMPLIANCE_CHECKS:
        best_chunk = None
        best_strong = []
        best_detail = []
        best_manual = []
        best_score = -1

        for chunk in chunks:
            text_lower = chunk["content"].lower()
            strong_hits = _keyword_matches(text_lower, check["strong_keywords"])
            if not strong_hits:
                continue

            detail_hits = _keyword_matches(text_lower, check["detail_keywords"])
            manual_hits = _keyword_matches(text_lower, check["manual_keywords"])
            score = len(strong_hits) * 2 + len(detail_hits)

            if score > best_score:
                best_score = score
                best_chunk = chunk
                best_strong = strong_hits
                best_detail = detail_hits
                best_manual = manual_hits

        if best_chunk is None:
            status = "Not Identified"
            manual_review = False
            evidence_text = f"No matching evidence identified across {page_count} page(s)."
            page = None
            section_no = None
            gap_description = check["gap"]
            recommendation = check["recommendation"]
            similarity_score = 0.0
        elif best_manual and not best_detail:
            status = "Requires Manual Review"
            manual_review = True
            evidence_text = _get_evidence_snippet(best_chunk["content"], best_manual + best_strong)
            page = best_chunk["page"]
            section_no = best_chunk["section_no"]
            gap_description = check["gap"]
            recommendation = check["recommendation"]
            similarity_score = 0.55
        elif best_detail:
            status = "Addressed"
            manual_review = False
            evidence_text = _get_evidence_snippet(best_chunk["content"], best_detail + best_strong)
            page = best_chunk["page"]
            section_no = best_chunk["section_no"]
            gap_description = ""
            recommendation = ""
            similarity_score = min(0.95, 0.70 + 0.05 * len(best_detail))
        else:
            status = "Partially Addressed"
            manual_review = False
            evidence_text = _get_evidence_snippet(best_chunk["content"], best_strong)
            page = best_chunk["page"]
            section_no = best_chunk["section_no"]
            gap_description = check["gap"]
            recommendation = check["recommendation"]
            similarity_score = 0.5

        findings.append({
            "check_id": check["check_id"],
            "category": check["category"],
            "title": check["title"],
            "framework_hint": check["framework"],
            "status": status,
            "manual_review": manual_review,
            "page": page,
            "section_no": section_no,
            "evidence_text": evidence_text,
            "gap_description": gap_description,
            "recommendation": recommendation,
            "match_method": "keyword_extraction",
            "similarity_score": round(similarity_score, 2),
        })

    addressed_count = sum(1 for f in findings if f["status"] == "Addressed")
    partial_count = sum(1 for f in findings if f["status"] == "Partially Addressed")
    not_identified_count = sum(1 for f in findings if f["status"] == "Not Identified")
    manual_review_count = sum(1 for f in findings if f["status"] == "Requires Manual Review")
    total_checks = len(findings)

    coverage_percent = (
        round(((addressed_count + 0.5 * partial_count) / total_checks) * 100)
        if total_checks
        else 0
    )

    category_coverage = []
    for category in DASHBOARD_CATEGORIES:
        cat_findings = [f for f in findings if f["category"] == category]
        cat_addressed = sum(1 for f in cat_findings if f["status"] == "Addressed")
        cat_partial = sum(1 for f in cat_findings if f["status"] == "Partially Addressed")
        cat_manual = sum(1 for f in cat_findings if f["status"] == "Requires Manual Review")
        cat_total = len(cat_findings)
        cat_pct = (
            round(((cat_addressed + 0.5 * cat_partial) / cat_total) * 100)
            if cat_total
            else 0
        )
        matched_chunks = sum(1 for c in chunks if category in c["categories"])
        category_coverage.append({
            "category": category,
            "coverage_percent": cat_pct,
            "status": _score_to_status(cat_pct, cat_manual),
            "addressed_count": cat_addressed,
            "partial_count": cat_partial,
            "manual_review_count": cat_manual,
            "total_checks": cat_total,
            "matched_chunks": matched_chunks,
        })

    needs_review = [
        {
            "check_id": f["check_id"],
            "title": f["title"],
            "category": f["category"],
            "framework_hint": f["framework_hint"],
            "page": f["page"],
            "section_no": f["section_no"],
            "status": f["status"],
            "evidence_text": f["evidence_text"],
        }
        for f in findings
        if f["manual_review"] or f["status"] == "Not Identified"
    ]

    frameworks_detected = []
    for chunk in chunks:
        for fw in chunk["frameworks_mentioned"]:
            if fw not in frameworks_detected:
                frameworks_detected.append(fw)

    now = datetime.now(timezone.utc)
    dashboard_summary = {
        "overall_status": _score_to_status(coverage_percent, manual_review_count),
        "coverage_percent": coverage_percent,
        "total_checks": total_checks,
        "addressed_count": addressed_count,
        "partial_count": partial_count,
        "not_identified_count": not_identified_count,
        "manual_review_count": manual_review_count,
        "open_checks_count": len(needs_review),
        "frameworks_detected": frameworks_detected,
        "extracted_at": now.isoformat(),
        "display_date": now.strftime("%d %b %Y"),
    }

    return findings, category_coverage, needs_review, dashboard_summary


def extract_document(
    filename,
    file_bytes,
    max_chars=DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars=DEFAULT_OVERLAP_CHARS,
):
    ext = validate_file(filename, file_bytes)

    if ext == ".pdf":
        pages = extract_pages_from_pdf(file_bytes)
    else:
        pages = extract_pages_from_txt(file_bytes)

    full_text = "\n\n".join(p["text"] for p in pages)
    chunks = chunk_pages(pages, max_chars=max_chars, overlap_chars=overlap_chars)
    findings, category_coverage, needs_review, dashboard_summary = build_findings_and_summaries(
        chunks,
        page_count=len(pages),
    )

    return {
        "filename": Path(filename).name,
        "file_type": ext.lstrip("."),
        "size_bytes": len(file_bytes),
        "page_count": len(pages),
        "word_count": len(full_text.split()),
        "char_count": len(full_text),
        "chunk_count": len(chunks),
        "preview": full_text[:1000],
        "dashboard_summary": dashboard_summary,
        "category_coverage": category_coverage,
        "needs_review": needs_review,
        "findings": findings,
        "chunks": chunks,
    }


def extract_document_from_path(
    file_path,
    max_chars=DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars=DEFAULT_OVERLAP_CHARS,
):
    path = Path(file_path)
    if not path.is_file():
        raise DocumentExtractionError(f"File not found: {file_path}", status_code=404)

    return extract_document(
        filename=path.name,
        file_bytes=path.read_bytes(),
        max_chars=max_chars,
        overlap_chars=overlap_chars,
    )
