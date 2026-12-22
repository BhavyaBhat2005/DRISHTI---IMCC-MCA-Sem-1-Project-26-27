
import argparse
import hashlib
import json
import re
import sys

from pathlib import Path


# =========================================================
# PROJECT ROOT AND IMPORTS
# =========================================================

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PDF_DIRECTORY = ROOT / "database" / "source_pdfs"
CONFIG_PATH = ROOT / "database" / "metadata" / "frameworks.json"

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from backend.app.database import get_connection


# =========================================================
# CONFIGURATION
# =========================================================

def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def calculate_sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


# =========================================================
# PDF EXTRACTION
# =========================================================

def extract_pdf_pages(path):
    pages = []

    document = pymupdf.open(str(path))

    try:
        if document.is_encrypted:
            raise ValueError(f"Encrypted PDF: {path.name}")

        for index, page in enumerate(document):
            text = page.get_text("text")

            pages.append({
                "page": index + 1,
                "text": text
            })

    finally:
        document.close()

    full_text = "\n".join(
        page["text"] for page in pages
    )

    if not full_text.strip():
        raise ValueError(
            f"No selectable text found in {path.name}. "
            "OCR may be required."
        )

    return pages, full_text


# =========================================================
# LEGAL SECTION PARSER
# =========================================================

# Supports headings such as:
# 1. Definitions
# 17.Appointment of Chairperson
# 23. Calling for information
SECTION_PATTERN = re.compile(
    r"^\s*(\d{1,3}[A-Z]?)\.\s*(\S.*?)\s*$"
)


def clean_line(line):
    return re.sub(r"\s+", " ", line).strip()


def extract_legal_sections(pages):
    """
    Extract numbered top-level legal sections.

    Subclauses such as (1), (a), (i) remain inside
    their parent section.

    Page numbers and Gazette headers are ignored.
    """

    sections = []
    current = None

    ignored_headers = {
        "THE GAZETTE OF INDIA EXTRAORDINARY",
        "GAZETTE OF INDIA EXTRAORDINARY",
        "PUBLISHED BY AUTHORITY",
        "THE GAZETTE OF INDIA : EXTRAORDINARY"
    }

    for page_data in pages:
        page_number = page_data["page"]

        for raw_line in page_data["text"].splitlines():
            line = clean_line(raw_line)

            if not line:
                continue

            if line in ignored_headers:
                continue

            if re.match(r"^SEC\.\s*\d+", line, re.I):
                continue

            if re.match(r"^\[PART\s+", line, re.I):
                continue

            match = SECTION_PATTERN.match(line)

            if match:
                section_number = match.group(1)
                section_content = line

                if len(section_content) < 5:
                    continue

                if current:
                    sections.append(current)

                current = {
                    "section_no": section_number,
                    "content": [section_content],
                    "page_start": page_number,
                    "page_end": page_number
                }

            elif current:
                current["content"].append(line)
                current["page_end"] = page_number

    if current:
        sections.append(current)

    results = []

    for section in sections:
        content = "\n".join(section["content"]).strip()

        if len(content) < 20:
            continue

        results.append({
            "section_no": section["section_no"],
            "content": content,
            "page_start": section["page_start"],
            "page_end": section["page_end"]
        })

    return results


# =========================================================
# SPECIAL PARSER: DPDP RULES 2025
# =========================================================

def extract_dpdp_rules_sections(pages):
    """
    Extract only the English main Rules 1–23.

    Excludes:
    - Hindi duplicate provisions
    - First Schedule
    - Fifth Schedule
    - Sixth Schedule
    - Numbered paragraphs within Schedules

    The original complete PDF text is still retained
    in regulatory_source_documents.
    """

    english_pages = []
    started = False
    schedule_reached = False

    for page in pages:
        filtered_lines = []

        for raw_line in page["text"].splitlines():
            line = clean_line(raw_line)

            # Find the English version of Rule 1.
            if not started:
                if "Short title and commencement" in line:
                    started = True
                else:
                    continue

            # Stop at the beginning of the First Schedule.
            if re.search(
                r"\bFIRST\s+SCHEDULE\b",
                line,
                re.IGNORECASE
            ):
                schedule_reached = True
                break

            filtered_lines.append(raw_line)

        if filtered_lines:
            english_pages.append({
                "page": page["page"],
                "text": "\n".join(filtered_lines)
            })

        if schedule_reached:
            break

    if not english_pages:
        raise ValueError(
            "Could not locate the English Rules section "
            "in the DPDP Rules PDF."
        )

    sections = extract_legal_sections(english_pages)

    # Retain only numbered main Rules 1–23.
    sections = [
        section for section in sections
        if section["section_no"].isdigit()
        and 1 <= int(section["section_no"]) <= 23
    ]

    found_numbers = [
        int(section["section_no"])
        for section in sections
    ]

    expected_numbers = list(range(1, 24))

    # Check that every Rule appears exactly once.
    if sorted(found_numbers) != expected_numbers:
        raise ValueError(
            "DPDP Rules extraction incomplete or duplicated.\n"
            f"Expected: {expected_numbers}\n"
            f"Found: {found_numbers}"
        )

    print(
        "DPDP Rules validation: "
        "all 23 main Rules found exactly once."
    )

    return sections


# =========================================================
# CATEGORY DETECTION
# =========================================================

CATEGORY_KEYWORDS = {
    "Consent & transparency": [
        "consent",
        "notice",
        "inform",
        "withdraw consent"
    ],

    "Data collection": [
        "collect",
        "collection",
        "personal data",
        "processing"
    ],

    "Data sharing": [
        "disclose",
        "sharing",
        "transfer",
        "third party"
    ],

    "Data subject rights": [
        "data principal",
        "right to",
        "grievance",
        "correction",
        "erasure"
    ],

    "Security safeguards": [
        "security",
        "safeguard",
        "breach",
        "protect"
    ],

    "Retention & deletion": [
        "retention",
        "delete",
        "erasure",
        "destroy"
    ],

    "Governance & accountability": [
        "board",
        "audit",
        "accountability",
        "data protection officer"
    ],

    "Children's data": [
        "child",
        "children",
        "guardian",
        "parent"
    ],

    "Cross-border data": [
        "cross-border",
        "outside india",
        "transfer outside"
    ]
}


def classify_section(content, allowed_categories):
    text = content.lower()
    matched = []

    for category, keywords in CATEGORY_KEYWORDS.items():

        if category not in allowed_categories:
            continue

        if any(keyword in text for keyword in keywords):
            matched.append(category)

    if not matched:
        matched = ["General"]

    return matched[0], matched


# =========================================================
# DATABASE HELPERS
# =========================================================

def get_framework_id(cursor, framework_key):
    cursor.execute(
        """
        SELECT id
        FROM regulatory_frameworks
        WHERE framework_key = %s
          AND is_active = TRUE
        """,
        (framework_key,)
    )

    result = cursor.fetchone()

    if not result:
        raise ValueError(
            f"Framework not registered: {framework_key}"
        )

    return result[0]


def get_existing_source(cursor, sha256):
    cursor.execute(
        """
        SELECT id
        FROM regulatory_source_documents
        WHERE file_sha256 = %s
          AND is_deleted = FALSE
        """,
        (sha256,)
    )

    result = cursor.fetchone()

    return result[0] if result else None


def get_regulation_document(
    cursor,
    framework_id,
    document
):
    """
    Return an existing regulation document if present.
    Otherwise create a new draft document.
    """

    cursor.execute(
        """
        SELECT id
        FROM regulation_documents
        WHERE framework_id = %s
          AND name = %s
          AND version_label = %s
          AND is_deleted = FALSE
        ORDER BY id
        LIMIT 1
        """,
        (
            framework_id,
            document["name"],
            document["version_label"]
        )
    )

    result = cursor.fetchone()

    if result:
        return result[0], False

    cursor.execute(
        """
        INSERT INTO regulation_documents (
            framework_id,
            name,
            version_label,
            status,
            effective_date,
            source_url,
            processing_status
        )
        VALUES (%s, %s, %s, 'draft', %s, %s, 'extracted')
        RETURNING id
        """,
        (
            framework_id,
            document["name"],
            document["version_label"],
            document.get("effective_date"),
            document.get("source_url")
        )
    )

    return cursor.fetchone()[0], True


def insert_source_document(
    cursor,
    framework_id,
    document,
    path,
    sha256,
    full_text
):
    """
    Insert the original source PDF and extracted text.

    Existing documents are checked before this function
    is called, using their SHA-256 hash.
    """

    cursor.execute(
        """
        INSERT INTO regulatory_source_documents (
            framework_id,
            document_name,
            original_filename,
            document_type,
            file_path,
            file_sha256,
            publication_date,
            effective_date,
            source_url,
            extracted_text,
            processing_status
        )
        VALUES (
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, 'extracted'
        )
        RETURNING id
        """,
        (
            framework_id,
            document["name"],
            path.name,
            document["document_type"],
            str(path.relative_to(ROOT)),
            sha256,
            document.get("publication_date"),
            document.get("effective_date"),
            document.get("source_url"),
            full_text
        )
    )

    return cursor.fetchone()[0]


# =========================================================
# LEGAL DOCUMENT INSERTION
# =========================================================

def insert_legal_sections(
    cursor,
    regulation_id,
    sections,
    categories
):
    inserted_chunks = 0
    inserted_requirements = 0

    for section in sections:

        category, concept_groups = classify_section(
            section["content"],
            categories
        )

        # Insert the extracted legal section as a chunk.
        cursor.execute(
            """
            INSERT INTO regulation_chunks (
                reg_id,
                section_no,
                content,
                page_start,
                page_end,
                extraction_status
            )
            VALUES (%s, %s, %s, %s, %s, 'extracted')
            RETURNING id
            """,
            (
                regulation_id,
                section["section_no"],
                section["content"],
                section["page_start"],
                section["page_end"]
            )
        )

        chunk_id = cursor.fetchone()[0]
        inserted_chunks += 1

        # Insert the corresponding regulatory requirement.
        cursor.execute(
            """
            INSERT INTO regulatory_requirements (
                reg_id,
                chunk_id,
                clause_no,
                clause,
                category,
                concept_groups,
                approval_status,
                extraction_status
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                'pending', 'extracted'
            )
            """,
            (
                regulation_id,
                chunk_id,
                section["section_no"],
                section["content"],
                category,
                concept_groups
            )
        )

        inserted_requirements += 1

    return inserted_chunks, inserted_requirements


# =========================================================
# MAIN INGESTION WORKFLOW
# =========================================================

def ingest_framework(framework_key, dry_run=False):

    config = load_config()

    framework = config["frameworks"].get(framework_key)

    if not framework:
        raise ValueError(
            f"Unknown framework: {framework_key}"
        )

    documents = framework.get("documents", [])

    if not documents:
        raise ValueError(
            f"No documents configured for {framework_key}"
        )

    print("\n========================================")
    print("FRAMEWORK:", framework_key)
    print("NAME:", framework["name"])
    print("========================================")

    prepared = []

    # -----------------------------------------------------
    # STEP 1: Extract and validate every configured PDF
    # -----------------------------------------------------

    for document in documents:

        filename = document["filename"]
        path = PDF_DIRECTORY / filename

        if not path.exists():
            raise FileNotFoundError(
                f"Missing PDF: {path}"
            )

        pages, full_text = extract_pdf_pages(path)

        sections = []

        if document["load_as_regulation"]:

            # Use the dedicated parser for DPDP Rules.
            if (
                framework_key == "DPDP"
                and filename == "DPDP_Rules_2025.pdf"
            ):
                sections = extract_dpdp_rules_sections(pages)

            else:
                sections = extract_legal_sections(pages)

            if not sections:
                raise ValueError(
                    f"No numbered legal sections found in "
                    f"{filename}. "
                    "Not inserting an empty legal document."
                )

        sha256 = calculate_sha256(path)

        prepared.append({
            "metadata": document,
            "path": path,
            "pages": pages,
            "full_text": full_text,
            "sections": sections,
            "sha256": sha256
        })

        print(
            f"\n{filename}: "
            f"{len(pages)} pages, "
            f"{len(sections)} legal sections, "
            f"{len(full_text)} characters"
        )

    # -----------------------------------------------------
    # STEP 2: Dry-run exit
    # -----------------------------------------------------

    if dry_run:
        print("\n========================================")
        print("DRY RUN COMPLETE")
        print("DATABASE NOT MODIFIED")
        print("========================================")
        return

    # -----------------------------------------------------
    # STEP 3: Connect to Neon PostgreSQL
    # -----------------------------------------------------

    conn = get_connection()

    totals = {
        "source_documents": 0,
        "regulation_documents": 0,
        "chunks": 0,
        "requirements": 0,
        "skipped_legal_documents": 0
    }

    try:

        with conn.cursor() as cursor:

            framework_id = get_framework_id(
                cursor,
                framework_key
            )

            regulation_ids = {}

            # -------------------------------------------------
            # STEP 4: Insert source documents and legal records
            # -------------------------------------------------

            for item in prepared:

                document = item["metadata"]

                source_id = get_existing_source(
                    cursor,
                    item["sha256"]
                )

                if source_id is None:

                    source_id = insert_source_document(
                        cursor,
                        framework_id,
                        document,
                        item["path"],
                        item["sha256"],
                        item["full_text"]
                    )

                    totals["source_documents"] += 1

                else:
                    print(
                        "SOURCE ALREADY EXISTS:",
                        document["filename"]
                    )

                # Only Acts and Rules configured as legal
                # regulations get regulation_documents records.
                if document["load_as_regulation"]:

                    regulation_id, created = get_regulation_document(
                        cursor,
                        framework_id,
                        document
                    )

                    regulation_ids[
                        document["filename"]
                    ] = regulation_id

                    if created:
                        totals["regulation_documents"] += 1

            # -------------------------------------------------
            # STEP 5: Resolve parent document relationships
            # -------------------------------------------------

            for item in prepared:

                document = item["metadata"]

                if not document["load_as_regulation"]:
                    continue

                parent_filename = document.get("parent")

                if not parent_filename:
                    continue

                parent_id = regulation_ids.get(parent_filename)

                if parent_id is None:
                    raise ValueError(
                        f"Parent regulation not found for "
                        f"{document['filename']}: "
                        f"{parent_filename}"
                    )

                child_id = regulation_ids[
                    document["filename"]
                ]

                cursor.execute(
                    """
                    UPDATE regulation_documents
                    SET parent_document_id = %s
                    WHERE id = %s
                      AND parent_document_id IS NULL
                    """,
                    (parent_id, child_id)
                )

            # -------------------------------------------------
            # STEP 6: Insert chunks and requirements
            # -------------------------------------------------

            for item in prepared:

                document = item["metadata"]

                if not document["load_as_regulation"]:
                    continue

                regulation_id = regulation_ids[
                    document["filename"]
                ]

                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM regulation_chunks
                    WHERE reg_id = %s
                    """,
                    (regulation_id,)
                )

                existing_count = cursor.fetchone()[0]

                if existing_count > 0:

                    print(
                        "LEGAL SECTIONS ALREADY EXIST:",
                        document["filename"]
                    )

                    totals["skipped_legal_documents"] += 1
                    continue

                chunks, requirements = insert_legal_sections(
                    cursor,
                    regulation_id,
                    item["sections"],
                    framework.get("categories", [])
                )

                totals["chunks"] += chunks
                totals["requirements"] += requirements

        # -----------------------------------------------------
        # STEP 7: Commit transaction
        # -----------------------------------------------------

        conn.commit()

        print("\n========================================")
        print("INGESTION SUMMARY")
        print("========================================")

        for key, value in totals.items():
            print(f"{key}: {value}")

        print("\nSUCCESS: Ingestion committed.")

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


# =========================================================
# COMMAND LINE
# =========================================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Reusable regulatory PDF ingestion"
    )

    parser.add_argument(
        "--framework",
        required=True,
        help="Framework key, e.g. DPDP or IT_RULES"
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and validate without database writes"
    )

    args = parser.parse_args()

    try:

        ingest_framework(
            args.framework.upper(),
            args.dry_run
        )

    except Exception as error:

        print("\nINGESTION FAILED:", error)
        sys.exit(1)
