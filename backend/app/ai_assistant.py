import os
import re
import requests

DOMAIN_KEYWORDS = {
    "drishti", "privacy", "policy", "policies", "compliance", "compliant",
    "assessment", "assessments", "finding", "findings", "gap", "gaps",
    "consent", "notice", "retention", "retain", "delete", "deletion",
    "erasure", "erase", "security", "breach", "incident", "encryption",
    "encrypt", "grievance", "dpo", "rights", "access", "correction",
    "rectification", "transfer", "cross-border", "third-party", "vendor",
    "dpdp", "it rules", "it act", "cert-in", "cert", "meity", "digital india",
    "gdpr", "clause", "clauses", "section", "rule", "rules", "act",
    "regulation", "regulatory", "framework", "recommendation", "improve",
    "improvement", "prioritise", "prioritize", "missing", "addressed",
    "partial", "manual", "review", "audit", "report", "data", "personal",
    "minor", "children", "child", "fiduciary", "principal", "processor",
    "cookie", "cookies", "next step", "next steps", "legal", "advisor",
}

OUT_OF_SCOPE_MESSAGE = (
    "I am restricted to DRISHTI's workspace only. I can help with your uploaded "
    "privacy policy assessments, compliance findings, gaps, and Indian regulatory "
    "requirements (DPDP Act, IT Rules, CERT-In, MeitY, Digital India). "
    "Please ask a question related to your assessment."
)


def _tokenize(text):
    words = re.findall(r"[a-z0-9-]+", (text or "").lower())
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "what", "how",
        "should", "our", "are", "can", "you", "your", "about", "explain",
        "show", "tell", "give", "please", "need", "have", "into",
    }
    return [w for w in words if len(w) > 2 and w not in stop]


def is_in_drishti_scope(question, findings=None, clauses=None):
    q_lower = (question or "").lower()
    for kw in DOMAIN_KEYWORDS:
        if kw in q_lower:
            return True

    q_tokens = set(_tokenize(question))
    if not q_tokens:
        return False

    for f in (findings or []):
        blob = " ".join([
            f.get("title") or "",
            f.get("category") or "",
            f.get("framework_hint") or "",
        ]).lower()
        if any(t in blob for t in q_tokens):
            return True

    for c in (clauses or []):
        blob = " ".join([
            c.get("clause_no") or "",
            c.get("category") or "",
        ]).lower()
        if any(t in blob for t in q_tokens):
            return True

    return False


def rank_relevant_items(question, findings, clauses, limit=4):
    q_tokens = set(_tokenize(question))
    scored_findings = []
    for f in findings:
        blob = " ".join([
            f.get("title") or "",
            f.get("category") or "",
            f.get("framework_hint") or "",
            f.get("evidence_text") or "",
            f.get("gap_description") or "",
            f.get("recommendation") or "",
        ]).lower()
        hits = sum(1 for t in q_tokens if t in blob)
        priority = 2 if f.get("status") in ("Not Identified", "Requires Manual Review") else (1 if f.get("status") == "Partially Addressed" else 0)
        scored_findings.append((hits * 3 + priority, hits, f))

    scored_findings.sort(key=lambda x: (x[0], x[1]), reverse=True)
    matched_findings = [x[2] for x in scored_findings[:limit]]

    scored_clauses = []
    for c in clauses:
        blob = " ".join([
            c.get("clause_no") or "",
            c.get("clause") or "",
            c.get("category") or "",
            c.get("framework_name") or "",
        ]).lower()
        hits = sum(1 for t in q_tokens if t in blob)
        if hits > 0:
            scored_clauses.append((hits, c))

    scored_clauses.sort(key=lambda x: x[0], reverse=True)
    matched_clauses = [x[1] for x in scored_clauses[:limit]]

    return matched_findings, matched_clauses


def _ask_ollama(prompt):
    base_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "llama3.2")
    try:
        res = requests.post(
            f"{base_url}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2},
            },
            timeout=60,
        )
        if res.ok:
            text = (res.json().get("response") or "").strip()
            if text:
                return text, model
    except Exception:
        pass
    return None, None


def build_restricted_answer(question, assessment, matched_findings, matched_clauses, history=None):
    if not is_in_drishti_scope(question, matched_findings, matched_clauses):
        return {
            "in_scope": False,
            "mode": "out_of_scope",
            "headline": "Question outside DRISHTI workspace scope",
            "answer": OUT_OF_SCOPE_MESSAGE,
            "steps": [],
            "references": [],
        }

    findings_ctx = "\n".join(
        f"- {f.get('title')} [{f.get('status')}] (Page {f.get('page_no') or '-'}, Section {f.get('section_no') or '-'}): "
        f"Evidence: {f.get('evidence_text') or 'None'} | Gap: {f.get('gap_description') or 'None'} | Fix: {f.get('recommendation') or 'None'}"
        for f in matched_findings
    )
    clauses_ctx = "\n".join(
        f"- {c.get('framework_name') or ''} {c.get('clause_no') or ''}: {(c.get('clause') or '')[:280]}"
        for c in matched_clauses
    )
    assess_name = assessment.get("name") if assessment else "Workspace"

    history_ctx = ""
    if history:
        lines = []
        for msg in history[-8:]:
            who = "User" if msg.get("role") == "user" else "DRISHTI AI"
            text = " ".join(str(msg.get("content") or "").split())[:500]
            if text:
                lines.append(f"{who}: {text}")
        if lines:
            history_ctx = (
                "Conversation so far (use it for context; stay on the same assessment topic):\n"
                + "\n".join(lines)
                + "\n\n"
            )

    strict_prompt = (
        "You are DRISHTI AI, strictly limited to the user's DRISHTI privacy policy assessment and Indian regulatory compliance "
        "(DPDP Act, IT Rules, CERT-In, MeitY, Digital India). "
        "NEVER answer questions outside this website/domain. If asked anything unrelated, refuse politely.\n\n"
        f"Assessment: {assess_name}\n"
        f"{history_ctx}"
        f"User Question: {question}\n\n"
        f"Module-1 Regulation Check Findings:\n{findings_ctx or 'No findings yet.'}\n\n"
        f"Applicable Regulatory Clauses:\n{clauses_ctx or 'None matched.'}\n\n"
        "Provide a concise, evidence-linked, non-binding answer referencing only the findings and clauses above."
    )

    ollama_text, ollama_model = _ask_ollama(strict_prompt)
    if ollama_text:
        return {
            "in_scope": True,
            "mode": f"ollama:{ollama_model}",
            "headline": f"Evidence-linked guidance for {assess_name}",
            "answer": ollama_text,
            "steps": [f.get("recommendation") for f in matched_findings if f.get("recommendation")][:3],
            "references": [
                f"{c.get('framework_name') or ''} · {c.get('clause_no') or 'Clause'}"
                for c in matched_clauses
            ],
        }

    if not matched_findings and not matched_clauses:
        return {
            "in_scope": True,
            "mode": "no_assessment",
            "headline": "No assessment findings available yet",
            "answer": "Upload a privacy policy or website URL in New Assessment first so I can link my suggestions to your regulation check results.",
            "steps": ["Go to New Assessment and upload a PDF/TXT policy or enter a website URL."],
            "references": [],
        }

    assess_name = assessment.get("name") if assessment else "your assessment"
    coverage = assessment.get("coverage_percent") if assessment else None
    intro = (
        f"Based on your regulation check for {assess_name}"
        + (f" ({coverage}% coverage)" if coverage is not None else "")
        + ", here is what needs attention:"
    )

    steps = []
    for f in matched_findings:
        rec = f.get("recommendation") or f.get("gap_description") or f.get("evidence_text") or ""
        loc = f"Page {f.get('page_no')}" if f.get("page_no") else "Full document"
        steps.append(f"{f.get('title')} [{f.get('status')} · {loc}]: {rec}")

    refs = []
    for c in matched_clauses:
        fw = c.get("framework_name") or "Regulation"
        cno = c.get("clause_no") or "Clause"
        refs.append(f"{fw} · {cno}")
    if not refs:
        for f in matched_findings:
            if f.get("framework_hint"):
                refs.append(f.get("framework_hint"))

    return {
        "in_scope": True,
        "mode": "regulation_check_rag",
        "headline": f"Evidence-linked suggestions for {assess_name}",
        "answer": intro,
        "steps": steps,
        "references": list(dict.fromkeys(refs)),
    }
