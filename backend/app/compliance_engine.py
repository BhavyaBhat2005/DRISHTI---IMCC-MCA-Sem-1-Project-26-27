from datetime import datetime, timezone
import re
from typing import Any

from psycopg.rows import dict_row

from app.pdf_extractor import _get_evidence_snippet, _keyword_matches, _score_to_status

# Canonical domain-level check blueprints mapped to live DB regulatory frameworks.
# Each check dynamically binds to real approved clauses stored in Neon PostgreSQL
# (regulatory_requirements JOIN regulation_documents JOIN regulatory_frameworks).
# When an Admin adds or deletes PDFs in Neon, the linked clauses and scores update
# automatically on the next assessment.
FRAMEWORK_CHECK_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "DPDP": [
        {
            "check_id": "DPDP-NOTICE",
            "category": "Consent & transparency",
            "title": "Privacy notice & purpose of processing",
            "clause_match_terms": ["notice", "purpose", "data fiduciary", "specified purpose", "itemised"],
            "strong_keywords": ["notice", "purpose", "why we collect", "privacy notice", "collect your"],
            "detail_keywords": ["specified", "explicit", "inform", "itemised", "plain language", "lawful"],
            "manual_keywords": [],
            "gap": "Purpose of processing or notice wording is unclear or incomplete.",
            "recommendation": "List each purpose and category of personal data in plain, itemised notice language.",
        },
        {
            "check_id": "DPDP-CONSENT",
            "category": "Consent & transparency",
            "title": "Free, specific consent & withdrawal",
            "clause_match_terms": ["withdraw", "consent", "consent manager", "free", "unambiguous"],
            "strong_keywords": ["consent", "withdraw consent", "withdraw your consent"],
            "detail_keywords": ["withdraw", "revoke", "opt-out", "opt out", "unsubscribe", "manage preferences", "ease"],
            "manual_keywords": ["implied consent", "deemed consent"],
            "gap": "Consent capture or withdrawal process is not clearly explained.",
            "recommendation": "Document how users give free, specific consent and withdraw it as easily as giving it.",
        },
        {
            "check_id": "DPDP-SECURITY",
            "category": "Security safeguards",
            "title": "Reasonable security safeguards",
            "clause_match_terms": ["security safeguard", "encryption", "access control", "protect personal data"],
            "strong_keywords": ["security", "safeguard", "encrypt", "encryption", "protect"],
            "detail_keywords": ["tls", "ssl", "aes", "access control", "authentication", "audit", "backup", "masking"],
            "manual_keywords": [],
            "gap": "Technical and organisational security safeguards are insufficiently described.",
            "recommendation": "Specify controls such as encryption, access control, logging, backups, and security audits.",
        },
        {
            "check_id": "DPDP-BREACH",
            "category": "Security safeguards",
            "title": "Personal data breach intimation",
            "clause_match_terms": ["breach", "intimation", "notify", "personal data breach"],
            "strong_keywords": ["breach", "security incident", "unauthorized access", "data leak"],
            "detail_keywords": ["notify", "intimate", "report", "board", "affected", "promptly", "timeline"],
            "manual_keywords": [],
            "gap": "Personal data breach notification process or timelines are missing.",
            "recommendation": "Define how affected users and the Data Protection Board will be notified of a breach.",
        },
        {
            "check_id": "DPDP-RETENTION",
            "category": "Retention & deletion",
            "title": "Data retention & erasure",
            "clause_match_terms": ["erasure", "erase", "no longer", "retention", "time period"],
            "strong_keywords": ["retain", "retention", "erase", "delete", "deletion", "storage period"],
            "detail_keywords": ["months", "years", "days", "schedule", "no longer needed", "purpose fulfilled", "closure"],
            "manual_keywords": ["as long as necessary", "as long as needed", "indefinitely"],
            "gap": "Specific retention periods or erasure triggers are missing.",
            "recommendation": "Define retention durations per data category and state when data is permanently erased.",
        },
        {
            "check_id": "DPDP-CHILDREN",
            "category": "Children's data",
            "title": "Children's & guardian verifiable consent",
            "clause_match_terms": ["child", "verifiable consent", "parent", "guardian", "disability"],
            "strong_keywords": ["child", "children", "minor", "under 18", "parental consent"],
            "detail_keywords": ["verifiable", "guardian", "parent", "do not knowingly collect", "tracking", "behavioural"],
            "manual_keywords": ["under 13", "under 16", "minor"],
            "gap": "Safeguards for children's personal data (under 18) are not stated.",
            "recommendation": "State age restrictions, verifiable parental consent, and prohibition on harmful tracking/ads.",
        },
        {
            "check_id": "DPDP-RIGHTS",
            "category": "Data subject rights",
            "title": "Data Principal rights (access, correction, erasure)",
            "clause_match_terms": ["right to access", "correction", "erasure", "nomination", "data principal"],
            "strong_keywords": ["access", "correct", "correction", "rectify", "erase", "erasure", "delete your data"],
            "detail_keywords": ["request", "update", "modify", "remove", "nominat", "copy of your data"],
            "manual_keywords": [],
            "gap": "User rights to access, correct, erase, or nominate are incomplete.",
            "recommendation": "Explain how Data Principals can submit access, correction, erasure, and nomination requests.",
        },
        {
            "check_id": "DPDP-GRIEVANCE",
            "category": "Data subject rights",
            "title": "Grievance redressal & DPO contact",
            "clause_match_terms": ["grievance", "contact", "data protection officer", "redressal", "answer questions"],
            "strong_keywords": ["grievance", "data protection officer", "dpo", "contact us", "complaint"],
            "detail_keywords": ["email", "response", "timeline", "days", "officer", "address", "business contact"],
            "manual_keywords": [],
            "gap": "Contact details for a DPO/grievance officer or response timelines are missing.",
            "recommendation": "Publish a named contact/DPO email and grievance response timeline.",
        },
        {
            "check_id": "DPDP-XBORDER",
            "category": "Cross-border data",
            "title": "Cross-border transfer disclosures",
            "clause_match_terms": ["outside the territory of india", "outside india", "transfer", "cross-border"],
            "strong_keywords": ["cross-border", "outside india", "international transfer", "transfer data", "globally"],
            "detail_keywords": ["safeguard", "jurisdiction", "restriction", "contract", "standard contractual clauses", "government"],
            "manual_keywords": ["globally", "worldwide", "other countries", "international"],
            "gap": "Cross-border transfer destinations or restrictions require review.",
            "recommendation": "Specify transfer locations and ensure compliance with Central Government transfer restrictions.",
        },
    ],
    "IT_RULES": [
        {
            "check_id": "IT-DISCLOSURE",
            "category": "Intermediary due diligence",
            "title": "Rules, privacy policy & user agreement disclosure",
            "clause_match_terms": ["privacy policy", "due diligence", "intermediary", "user agreement", "rules and regulations"],
            "strong_keywords": ["terms", "privacy policy", "user agreement", "rules", "intermediary", "platform"],
            "detail_keywords": ["publish", "prominently", "update", "changes", "periodic", "inform users", "comply"],
            "manual_keywords": [],
            "gap": "Prominent publication or periodic update notices for policy/terms are unclear.",
            "recommendation": "Publish privacy policy and user terms prominently and state how users are notified of updates.",
        },
        {
            "check_id": "IT-PROHIBITED",
            "category": "Intermediary due diligence",
            "title": "Unlawful content & prohibited activity rules",
            "clause_match_terms": ["unlawful", "infringes", "impersonates", "misleading", "takedown", "remove"],
            "strong_keywords": ["prohibited", "unlawful", "acceptable use", "misuse", "terminate", "suspend"],
            "detail_keywords": ["remove", "disable", "takedown", "infringement", "harassment", "impersonat", "fraud"],
            "manual_keywords": [],
            "gap": "Content restrictions or takedown/enforcement provisions are not clearly disclosed.",
            "recommendation": "State prohibited content/activities and enforcement actions for non-compliance.",
        },
        {
            "check_id": "IT-GRIEVANCE",
            "category": "Grievance redressal",
            "title": "Grievance Officer & statutory timelines",
            "clause_match_terms": ["grievance officer", "24 hours", "fifteen days", "complaint", "appellate"],
            "strong_keywords": ["grievance officer", "grievance", "complaint", "nodal", "contact"],
            "detail_keywords": ["24 hours", "15 days", "fifteen days", "acknowledge", "resolve", "name", "email", "india"],
            "manual_keywords": [],
            "gap": "IT Rules Grievance Officer details or acknowledgement/resolution timelines are missing.",
            "recommendation": "Publish the Grievance Officer's name/contact details and statutory response timelines.",
        },
        {
            "check_id": "IT-SHARING",
            "category": "Data sharing",
            "title": "Law enforcement & third-party disclosures",
            "clause_match_terms": ["law enforcement", "government agency", "disclose", "information", "assistance"],
            "strong_keywords": ["third party", "third-party", "law enforcement", "government", "legal obligation", "disclose"],
            "detail_keywords": ["court order", "lawful", "warrant", "service provider", "processor", "contract"],
            "manual_keywords": ["affiliates", "partners"],
            "gap": "Conditions for disclosures to authorities or third parties are incomplete.",
            "recommendation": "Explain disclosures to processors and lawful requests from government/law enforcement agencies.",
        },
        {
            "check_id": "IT-SECURITY",
            "category": "Security safeguards",
            "title": "Reasonable security practices (IT Act s.43A)",
            "clause_match_terms": ["reasonable security", "sensitive personal", "compensation", "unauthorized", "damage"],
            "strong_keywords": ["security", "protect", "encryption", "unauthorized", "safeguard"],
            "detail_keywords": ["iso", "audit", "access control", "tls", "ssl", "firewall", "secure"],
            "manual_keywords": [],
            "gap": "Reasonable security practices under the IT Act/Rules need stronger documentation.",
            "recommendation": "Document technical/organisational security practices and reference standards (e.g., ISO 27001).",
        },
        {
            "check_id": "IT-RETENTION",
            "category": "Retention & deletion",
            "title": "Preservation of user registration / takedown logs",
            "clause_match_terms": ["retain", "preserve", "one hundred and eighty", "180", "registration", "cancellation"],
            "strong_keywords": ["retain", "retention", "preserve", "log", "archive", "record"],
            "detail_keywords": ["180 days", "days", "months", "years", "cancellation", "withdrawal", "audit"],
            "manual_keywords": ["as long as necessary", "indefinitely"],
            "gap": "Preservation of user registration/log records after account closure is unclear.",
            "recommendation": "Specify record preservation periods (e.g., 180 days post-cancellation where IT Rules apply).",
        },
    ],
    "CERT_IN": [
        {
            "check_id": "CERT-REPORTING",
            "category": "Incident reporting",
            "title": "6-hour cyber incident reporting commitment",
            "clause_match_terms": ["six hours", "6 hours", "report", "cyber incidents", "cert-in"],
            "strong_keywords": ["incident", "breach", "cyber", "cert-in", "cert in", "report"],
            "detail_keywords": ["6 hours", "six hours", "notify", "authority", "mandatory", "response", "escalation"],
            "manual_keywords": ["promptly", "without undue delay"],
            "gap": "CERT-In cyber incident reporting (within 6 hours of noticing) is not stated.",
            "recommendation": "Reference cyber incident escalation and 6-hour CERT-In reporting procedures where applicable.",
        },
        {
            "check_id": "CERT-LOGS",
            "category": "Retention & deletion",
            "title": "180-day ICT system log retention in India",
            "clause_match_terms": ["180 days", "logs", "ict systems", "indian jurisdiction", "rolling period"],
            "strong_keywords": ["log", "logs", "audit log", "logging", "monitoring", "retention"],
            "detail_keywords": ["180 days", "rolling", "india", "indian jurisdiction", "securely", "months"],
            "manual_keywords": [],
            "gap": "180-day rolling log retention within Indian jurisdiction is not documented.",
            "recommendation": "Document secure ICT log retention for a rolling 180-day window within India.",
        },
        {
            "check_id": "CERT-POC",
            "category": "Governance & accountability",
            "title": "Designated cybersecurity Point of Contact",
            "clause_match_terms": ["point of contact", "interface", "cert-in", "contact"],
            "strong_keywords": ["point of contact", "security officer", "ciso", "contact", "security team"],
            "detail_keywords": ["cert-in", "email", "designated", "incident", "response", "escalation"],
            "manual_keywords": [],
            "gap": "No cybersecurity Point of Contact or incident reporting email is specified.",
            "recommendation": "Designate and document a Point of Contact for CERT-In coordination and security incidents.",
        },
        {
            "check_id": "CERT-NTP",
            "category": "Security safeguards",
            "title": "System clock / NTP synchronisation",
            "clause_match_terms": ["ntp", "network time protocol", "synchronise", "nic", "npl"],
            "strong_keywords": ["time", "timestamp", "ntp", "clock", "synchron"],
            "detail_keywords": ["nic", "npl", "utc", "ist", "ntp", "accurate"],
            "manual_keywords": [],
            "gap": "Clock synchronisation / accurate timestamping controls are not mentioned.",
            "recommendation": "Mention accurate time synchronisation (NIC/NPL NTP servers or traceable equivalent) in security docs.",
        },
        {
            "check_id": "CERT-SUBSCRIBER",
            "category": "Data sharing",
            "title": "Subscriber / KYC record retention (if applicable)",
            "clause_match_terms": ["kyc", "five years", "subscriber", "cloud service", "virtual asset", "data centre"],
            "strong_keywords": ["kyc", "subscriber", "identity", "verification", "transaction", "account records"],
            "detail_keywords": ["5 years", "five years", "ip address", "timestamp", "preserve", "indian"],
            "manual_keywords": ["cloud", "vpn", "vps", "crypto", "virtual asset"],
            "gap": "Subscriber/KYC 5-year record obligations may require manual applicability review.",
            "recommendation": "Confirm whether your service is a VPS/VPN/Cloud/VASP provider requiring 5-year record retention.",
        },
    ],
}

# Map frontend / legacy framework labels to canonical DB framework_key values
FRAMEWORK_ALIASES = {
    "DPDP": "DPDP",
    "DPDP ACT": "DPDP",
    "DPDP ACT & RULES": "DPDP",
    "IT RULES": "IT_RULES",
    "IT_RULES": "IT_RULES",
    "IT ACT": "IT_RULES",
    "IT ACT & IT RULES": "IT_RULES",
    "CERT-IN": "CERT_IN",
    "CERT_IN": "CERT_IN",
    "CERT IN": "CERT_IN",
    "CERT-IN DIRECTIONS": "CERT_IN",
    "MEITY": "MEITY",
    "DIGITAL INDIA": "DIGITAL_INDIA",
    "DIGITAL_INDIA": "DIGITAL_INDIA",
}


def normalize_framework_keys(raw_items: list[str]) -> list[str]:
    keys = []
    for item in raw_items or []:
        for part in str(item).split(","):
            cleaned = part.strip().upper()
            mapped = FRAMEWORK_ALIASES.get(cleaned) or FRAMEWORK_ALIASES.get(cleaned.replace("_", " "))
            if mapped and mapped not in keys:
                keys.append(mapped)
    return keys


def fetch_framework_catalog(cursor) -> dict[str, list[dict[str, Any]]]:
    """Return all active frameworks grouped into the 3 DRISHTI taxonomy categories."""
    cursor.execute(
        """
        SELECT
            rf.id,
            rf.framework_key,
            rf.framework_name,
            rf.description,
            rf.category_type,
            rf.display_order,
            COUNT(DISTINCT rd.id) FILTER (
                WHERE rd.status = 'active' AND rd.is_deleted = FALSE
            ) AS active_regulation_docs,
            COUNT(DISTINCT rr.id) FILTER (
                WHERE rr.approval_status = 'approved'
                  AND rr.is_deleted = FALSE
                  AND rd.status = 'active'
                  AND rd.is_deleted = FALSE
            ) AS approved_requirements,
            COUNT(DISTINCT rsd.id) FILTER (
                WHERE rsd.is_deleted = FALSE
            ) AS source_documents
        FROM regulatory_frameworks rf
        LEFT JOIN regulation_documents rd ON rd.framework_id = rf.id
        LEFT JOIN regulatory_requirements rr ON rr.reg_id = rd.id
        LEFT JOIN regulatory_source_documents rsd ON rsd.framework_id = rf.id
        WHERE rf.is_active = TRUE
        GROUP BY rf.id
        ORDER BY rf.display_order ASC, rf.id ASC
        """
    )
    rows = cursor.fetchall()
    grouped = {
        "regulatory_frameworks": [],
        "regulatory_authorities": [],
        "proposed_legislation": [],
    }
    for row in rows:
        item = {
            "id": row["id"],
            "framework_key": row["framework_key"],
            "framework_name": row["framework_name"],
            "description": row["description"],
            "category_type": row["category_type"],
            "active_regulation_docs": int(row["active_regulation_docs"] or 0),
            "approved_requirements": int(row["approved_requirements"] or 0),
            "source_documents": int(row["source_documents"] or 0),
        }
        if row["category_type"] == "regulatory_framework":
            grouped["regulatory_frameworks"].append(item)
        elif row["category_type"] == "regulatory_authority":
            grouped["regulatory_authorities"].append(item)
        else:
            grouped["proposed_legislation"].append(item)
    return grouped


def _load_active_requirements(cursor, framework_keys: list[str]) -> dict[str, dict[str, Any]]:
    """Load approved, non-deleted requirements from active regulation_documents in Neon."""
    if not framework_keys:
        return {}

    cursor.execute(
        """
        SELECT
            rf.id AS framework_id,
            rf.framework_key,
            rf.framework_name,
            rf.category_type,
            rd.id AS reg_doc_id,
            rd.name AS reg_doc_name,
            rd.version_label,
            rr.id AS requirement_id,
            rr.clause_no,
            rr.clause,
            rr.category
        FROM regulatory_requirements rr
        JOIN regulation_documents rd ON rd.id = rr.reg_id
        JOIN regulatory_frameworks rf ON rf.id = rd.framework_id
        WHERE rf.framework_key = ANY(%s)
          AND rf.category_type = 'regulatory_framework'
          AND rf.is_active = TRUE
          AND rd.status = 'active'
          AND rd.is_deleted = FALSE
          AND rr.approval_status = 'approved'
          AND rr.is_deleted = FALSE
        ORDER BY rf.display_order, rd.id, rr.id
        """,
        (framework_keys,),
    )
    grouped: dict[str, dict[str, Any]] = {}
    for row in cursor.fetchall():
        key = row["framework_key"]
        if key not in grouped:
            grouped[key] = {
                "framework_id": row["framework_id"],
                "framework_key": key,
                "framework_name": row["framework_name"],
                "category_type": row["category_type"],
                "requirements": [],
            }
        grouped[key]["requirements"].append(row)
    return grouped


def _load_reference_notes(cursor, category_type: str, requested_keys: list[str]) -> list[dict[str, Any]]:
    """Load MeitY (regulatory_authority) or Digital India (proposed_legislation) reference documents."""
    cursor.execute(
        """
        SELECT
            rf.framework_key,
            rf.framework_name,
            rf.category_type,
            rsd.id AS source_id,
            rsd.document_name,
            rsd.document_type,
            rsd.publication_date,
            re.status AS event_status
        FROM regulatory_frameworks rf
        LEFT JOIN regulatory_source_documents rsd
            ON rsd.framework_id = rf.id AND rsd.is_deleted = FALSE
        LEFT JOIN regulatory_events re
            ON re.source_document_id = rsd.id AND re.is_deleted = FALSE
        WHERE rf.category_type = %s
          AND rf.is_active = TRUE
        ORDER BY rf.display_order, rsd.id
        """,
        (category_type,),
    )
    rows = cursor.fetchall()
    by_key: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["framework_key"]
        if requested_keys and key not in requested_keys:
            continue
        if key not in by_key:
            note_text = (
                "Reference guidance from a regulatory authority (not scored as a mandatory law)."
                if category_type == "regulatory_authority"
                else "Proposed / upcoming legislation & programme watch-list (informational only; not scored)."
            )
            by_key[key] = {
                "framework_key": key,
                "framework_name": row["framework_name"],
                "category_type": category_type,
                "status": "Reference Only" if category_type == "regulatory_authority" else "Proposed / Informational",
                "note": note_text,
                "documents": [],
            }
        if row["source_id"] is not None:
            by_key[key]["documents"].append({
                "id": row["source_id"],
                "name": row["document_name"],
                "type": row["document_type"],
                "publication_date": str(row["publication_date"]) if row["publication_date"] else None,
            })
    return list(by_key.values())


def _match_best_db_requirement(template: dict[str, Any], requirements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Bind a check blueprint to the highest-relevance real DB clause."""
    best = None
    best_score = -1
    terms = [t.lower() for t in template.get("clause_match_terms", [])]

    for req in requirements:
        text_lower = (req["clause"] or "").lower()
        cat_lower = (req["category"] or "").lower()
        score = 0
        for term in terms:
            if term in text_lower:
                score += 2
        if template["category"].lower() == cat_lower:
            score += 3
        if score > best_score:
            best_score = score
            best = req

    return best if best_score > 0 else (requirements[0] if requirements else None)


def _format_clause_hint(fw_name: str, req: dict[str, Any] | None) -> str:
    if not req:
        return fw_name
    doc_name = req["reg_doc_name"]
    short_doc = doc_name.replace("Digital Personal Data Protection", "DPDP").replace(
        "Information Technology", "IT"
    )
    if req.get("clause_no"):
        label = "Rule" if "rule" in doc_name.lower() else ("Direction" if "direction" in doc_name.lower() else "Section")
        return f"{short_doc}, {label} {req['clause_no']}"
    return short_doc


def _evaluate_template_on_chunks(
    template: dict[str, Any],
    chunks: list[dict[str, Any]],
    page_count: int,
    framework_meta: dict[str, Any],
    matched_req: dict[str, Any] | None,
) -> dict[str, Any]:
    best_chunk = None
    best_strong: list[str] = []
    best_detail: list[str] = []
    best_manual: list[str] = []
    best_score = -1

    for chunk in chunks:
        text_lower = chunk["content"].lower()
        strong_hits = _keyword_matches(text_lower, template["strong_keywords"])
        if not strong_hits:
            continue
        detail_hits = _keyword_matches(text_lower, template["detail_keywords"])
        manual_hits = _keyword_matches(text_lower, template["manual_keywords"])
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
        gap = template["gap"]
        recommendation = template["recommendation"]
        sim_score = 0.0
    elif best_manual and not best_detail:
        status = "Requires Manual Review"
        manual_review = True
        evidence_text = _get_evidence_snippet(best_chunk["content"], best_manual + best_strong)
        page = best_chunk["page"]
        section_no = best_chunk["section_no"]
        gap = template["gap"]
        recommendation = template["recommendation"]
        sim_score = 0.55
    elif best_detail:
        status = "Addressed"
        manual_review = False
        evidence_text = _get_evidence_snippet(best_chunk["content"], best_detail + best_strong)
        page = best_chunk["page"]
        section_no = best_chunk["section_no"]
        gap = ""
        recommendation = ""
        sim_score = min(0.95, 0.70 + 0.05 * len(best_detail))
    else:
        status = "Partially Addressed"
        manual_review = False
        evidence_text = _get_evidence_snippet(best_chunk["content"], best_strong)
        page = best_chunk["page"]
        section_no = best_chunk["section_no"]
        gap = template["gap"]
        recommendation = template["recommendation"]
        sim_score = 0.50

    fw_hint = _format_clause_hint(framework_meta["framework_name"], matched_req)
    explanation = ""
    if matched_req and matched_req.get("clause"):
        excerpt = re.sub(r"\s+", " ", matched_req["clause"]).strip()
        explanation = f"Mapped to live DB clause ({fw_hint}): {excerpt[:240]}{'...' if len(excerpt) > 240 else ''}"

    return {
        "check_id": template["check_id"],
        "framework_id": framework_meta["framework_id"],
        "framework_key": framework_meta["framework_key"],
        "framework_name": framework_meta["framework_name"],
        "matched_clause_id": matched_req["requirement_id"] if matched_req else None,
        "category": template["category"],
        "title": template["title"],
        "framework_hint": fw_hint,
        "status": status,
        "manual_review": manual_review,
        "page": page,
        "section_no": section_no,
        "evidence_text": evidence_text,
        "explanation": explanation,
        "gap_description": gap,
        "recommendation": recommendation,
        "match_method": "db_clause_keyword_match",
        "similarity_score": round(sim_score, 2),
    }


def run_db_compliance_audit(
    conn,
    chunks: list[dict[str, Any]],
    page_count: int,
    selected_frameworks: list[str] | None = None,
) -> dict[str, Any]:
    """
    Evaluate policy chunks against active, approved normative regulatory_requirements
    in Neon PostgreSQL. Produces:
      - overall dashboard_summary
      - separate per-framework results (DPDP, IT_RULES, CERT_IN)
      - category_coverage across evaluated frameworks
      - findings linked to exact DB requirement IDs & framework IDs
      - separate authority_notes (MeitY) and proposed_notes (Digital India)
    """
    requested_keys = normalize_framework_keys(selected_frameworks or [])

    with conn.cursor(row_factory=dict_row) as cursor:
        catalog = fetch_framework_catalog(cursor)

        active_fw_keys = [f["framework_key"] for f in catalog["regulatory_frameworks"]]
        authority_keys = [f["framework_key"] for f in catalog["regulatory_authorities"]]
        proposed_keys = [f["framework_key"] for f in catalog["proposed_legislation"]]

        if requested_keys:
            scoring_keys = [k for k in requested_keys if k in active_fw_keys]
            req_authorities = [k for k in requested_keys if k in authority_keys]
            req_proposed = [k for k in requested_keys if k in proposed_keys]
        else:
            scoring_keys = active_fw_keys
            req_authorities = authority_keys
            req_proposed = proposed_keys

        # Default to all active scoring frameworks if user only ticked reference groups
        if not scoring_keys:
            scoring_keys = active_fw_keys

        loaded_reqs = _load_active_requirements(cursor, scoring_keys)
        authority_notes = _load_reference_notes(cursor, "regulatory_authority", req_authorities or authority_keys)
        proposed_notes = _load_reference_notes(cursor, "proposed_legislation", req_proposed or proposed_keys)

    findings: list[dict[str, Any]] = []
    framework_results: list[dict[str, Any]] = []

    for fw_key in scoring_keys:
        fw_data = loaded_reqs.get(fw_key)
        if not fw_data or not fw_data["requirements"]:
            # Framework currently has no active approved requirements (e.g., deleted by Admin)
            fw_meta = next((f for f in catalog["regulatory_frameworks"] if f["framework_key"] == fw_key), None)
            if fw_meta:
                framework_results.append({
                    "framework_id": fw_meta["id"],
                    "framework_key": fw_key,
                    "framework_name": fw_meta["framework_name"],
                    "category_type": "regulatory_framework",
                    "overall_status": "Not Applicable",
                    "coverage_percent": 0,
                    "total_checks": 0,
                    "addressed_count": 0,
                    "partial_count": 0,
                    "not_identified_count": 0,
                    "manual_review_count": 0,
                    "summary_note": "No active approved documents currently loaded in database for this framework.",
                })
            continue

        templates = FRAMEWORK_CHECK_TEMPLATES.get(fw_key, [])
        fw_findings = []
        for tpl in templates:
            matched_req = _match_best_db_requirement(tpl, fw_data["requirements"])
            finding = _evaluate_template_on_chunks(tpl, chunks, page_count, fw_data, matched_req)
            fw_findings.append(finding)
            findings.append(finding)

        total = len(fw_findings)
        addressed = sum(1 for f in fw_findings if f["status"] == "Addressed")
        partial = sum(1 for f in fw_findings if f["status"] == "Partially Addressed")
        not_id = sum(1 for f in fw_findings if f["status"] == "Not Identified")
        manual = sum(1 for f in fw_findings if f["status"] == "Requires Manual Review")
        pct = round(((addressed + 0.5 * partial) / total) * 100) if total else 0

        framework_results.append({
            "framework_id": fw_data["framework_id"],
            "framework_key": fw_key,
            "framework_name": fw_data["framework_name"],
            "category_type": "regulatory_framework",
            "overall_status": _score_to_status(pct, manual),
            "coverage_percent": pct,
            "total_checks": total,
            "addressed_count": addressed,
            "partial_count": partial,
            "not_identified_count": not_id,
            "manual_review_count": manual,
            "summary_note": f"Evaluated against {len(fw_data['requirements'])} active approved clause(s) from Neon DB.",
        })

    # Overall aggregates across all evaluated regulatory frameworks
    total_checks = len(findings)
    addressed_count = sum(1 for f in findings if f["status"] == "Addressed")
    partial_count = sum(1 for f in findings if f["status"] == "Partially Addressed")
    not_identified_count = sum(1 for f in findings if f["status"] == "Not Identified")
    manual_review_count = sum(1 for f in findings if f["status"] == "Requires Manual Review")
    coverage_percent = (
        round(((addressed_count + 0.5 * partial_count) / total_checks) * 100)
        if total_checks
        else 0
    )

    # Category breakdown across evaluated checks
    cat_order: list[str] = []
    for f in findings:
        if f["category"] not in cat_order:
            cat_order.append(f["category"])

    category_coverage = []
    for cat in cat_order:
        cat_findings = [f for f in findings if f["category"] == cat]
        ca = sum(1 for f in cat_findings if f["status"] == "Addressed")
        cp = sum(1 for f in cat_findings if f["status"] == "Partially Addressed")
        cm = sum(1 for f in cat_findings if f["status"] == "Requires Manual Review")
        ct = len(cat_findings)
        cpct = round(((ca + 0.5 * cp) / ct) * 100) if ct else 0
        category_coverage.append({
            "category": cat,
            "coverage_percent": cpct,
            "status": _score_to_status(cpct, cm),
            "addressed_count": ca,
            "partial_count": cp,
            "manual_review_count": cm,
            "total_checks": ct,
        })

    needs_review = [
        {
            "check_id": f["check_id"],
            "title": f["title"],
            "category": f["category"],
            "framework_key": f["framework_key"],
            "framework_hint": f["framework_hint"],
            "page": f["page"],
            "section_no": f["section_no"],
            "status": f["status"],
            "evidence_text": f["evidence_text"],
        }
        for f in findings
        if f["manual_review"] or f["status"] == "Not Identified"
    ]

    now = datetime.now(timezone.utc)
    dashboard_summary = {
        "overall_status": _score_to_status(coverage_percent, manual_review_count) if total_checks else "Not Applicable",
        "coverage_percent": coverage_percent,
        "total_checks": total_checks,
        "addressed_count": addressed_count,
        "partial_count": partial_count,
        "not_identified_count": not_identified_count,
        "manual_review_count": manual_review_count,
        "open_checks_count": len(needs_review),
        "frameworks_detected": scoring_keys,
        "extracted_at": now.isoformat(),
        "display_date": now.strftime("%d %b %Y"),
    }

    return {
        "dashboard_summary": dashboard_summary,
        "framework_results": framework_results,
        "category_coverage": category_coverage,
        "needs_review": needs_review,
        "findings": findings,
        "authority_notes": authority_notes,
        "proposed_notes": proposed_notes,
        "evaluated_frameworks": scoring_keys,
    }
