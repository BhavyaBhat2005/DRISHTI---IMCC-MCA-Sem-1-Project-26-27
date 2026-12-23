from html import escape
import pymupdf


def _badge_color(status: str) -> str:
    if status == "Addressed":
        return "#1f6f4a"
    if status == "Partially Addressed":
        return "#a06600"
    if status == "Requires Manual Review":
        return "#2f5a8a"
    return "#a63a3a"


def generate_assessment_pdf_bytes(
    assessment: dict,
    framework_results: list[dict],
    findings: list[dict],
    authority_notes: list[dict] | None = None,
    proposed_notes: list[dict] | None = None,
    user_info: dict | None = None,
) -> bytes:
    """
    Generate a clean multi-page PDF compliance report using PyMuPDF Story
    (zero extra dependencies beyond pymupdf).
    """
    user_name = escape((user_info or {}).get("full_name") or "Workspace User")
    org_name = escape((user_info or {}).get("organisation") or "DRISHTI Workspace")

    a_name = escape(str(assessment.get("name") or "Privacy Policy Assessment"))
    a_id = escape(str(assessment.get("assessment_no") or assessment.get("id") or ""))
    date_str = escape(str(assessment.get("display_date") or ""))
    source_label = escape(str(assessment.get("source_url") or assessment.get("filename") or ""))
    overall_status = escape(str(assessment.get("overall_status") or ""))
    coverage = int(assessment.get("coverage_percent") or 0)
    total_checks = int(assessment.get("total_checks") or len(findings))
    addressed = int(assessment.get("addressed_count") or 0)
    partial = int(assessment.get("partial_count") or 0)
    not_id = int(assessment.get("not_identified_count") or 0)
    manual = int(assessment.get("manual_review_count") or 0)

    fw_rows_html = ""
    for fw in framework_results:
        color = _badge_color(fw.get("overall_status", ""))
        fw_rows_html += (
            "<tr>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;'><b>{escape(str(fw.get('framework_name') or fw.get('framework_key')))}</b></td>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;color:{color};'><b>{escape(str(fw.get('overall_status')))}</b></td>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;text-align:right;'>{int(fw.get('coverage_percent') or 0)}%</td>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;text-align:right;'>{int(fw.get('addressed_count') or 0)}/{int(fw.get('total_checks') or 0)}</td>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;text-align:right;'>{int(fw.get('partial_count') or 0)}</td>"
            f"<td style='padding:6px;border-bottom:1px solid #d9e0ea;text-align:right;'>{int(fw.get('manual_review_count') or 0)}</td>"
            "</tr>"
        )

    findings_html = ""
    for f in findings:
        color = _badge_color(f.get("status", ""))
        loc = f"Page {f['page_no']}" if f.get("page_no") else "Full document"
        if f.get("section_no"):
            loc += f" | {escape(str(f['section_no']))}"
        gap_html = (
            f"<p style='margin:2px 0;color:#8a3333;'><b>Gap:</b> {escape(str(f['gap_description']))}</p>"
            if f.get("gap_description")
            else ""
        )
        rec_html = (
            f"<p style='margin:2px 0;'><b>Recommendation:</b> {escape(str(f['recommendation']))}</p>"
            if f.get("recommendation")
            else ""
        )
        findings_html += (
            "<div style='border:1px solid #dde3ec;padding:8px 10px;margin-bottom:8px;'>"
            f"<p style='margin:0 0 3px 0;'><b>{escape(str(f.get('title') or f.get('category')))}</b> "
            f"&mdash; <span style='color:{color};'><b>{escape(str(f.get('status')))}</b></span></p>"
            f"<p style='margin:0 0 3px 0;font-size:9px;color:#5b6b82;'>{escape(str(f.get('framework_hint') or ''))} &nbsp;|&nbsp; {loc}</p>"
            f"<p style='margin:2px 0;font-size:9.5px;'><i>Evidence:</i> {escape(str(f.get('evidence_text') or ''))}</p>"
            f"{gap_html}{rec_html}"
            "</div>"
        )

    def _ref_section(title: str, items: list[dict] | None) -> str:
        if not items:
            return ""
        body = ""
        for item in items:
            docs_list = ", ".join(escape(str(d.get("name"))) for d in (item.get("documents") or [])) or "No documents loaded"
            body += (
                f"<p style='margin:3px 0;font-size:9.5px;'><b>{escape(str(item.get('framework_name')))}:</b> "
                f"{escape(str(item.get('note') or ''))}<br/><i>Reference sources:</i> {docs_list}</p>"
            )
        return f"<h2 style='color:#162d4c;border-bottom:1px solid #c7d2e2;padding-bottom:3px;margin-top:14px;'>{escape(title)}</h2>{body}"

    html = f"""
    <div style="font-family:sans-serif;font-size:10px;color:#1b2636;line-height:1.4;">
      <p style="font-size:9px;color:#2f5a8a;margin:0;letter-spacing:1px;"><b>DRISHTI &mdash; REGULATORY COMPLIANCE ASSESSMENT REPORT</b></p>
      <h1 style="font-size:18px;color:#162d4c;margin:4px 0 2px 0;">{a_name}</h1>
      <p style="font-size:9.5px;color:#5b6b82;margin:0 0 12px 0;">
        Assessment #{a_id} &nbsp;|&nbsp; {org_name} &nbsp;|&nbsp; Prepared for {user_name} &nbsp;|&nbsp; {date_str}<br/>
        Source: {source_label}
      </p>

      <h2 style="color:#162d4c;border-bottom:1px solid #c7d2e2;padding-bottom:3px;">01 Executive Summary</h2>
      <table style="width:100%;border-collapse:collapse;background:#f4f7fb;margin:6px 0 10px 0;">
        <tr>
          <td style="padding:10px;">
            <span style="font-size:22px;color:#162d4c;"><b>{coverage}%</b></span><br/>
            <span style="font-size:9px;color:#5b6b82;">Overall Evidence Coverage</span>
          </td>
          <td style="padding:10px;font-size:9.5px;">
            <b>Overall Status:</b> <span style="color:{_badge_color(assessment.get('overall_status', ''))};"><b>{overall_status}</b></span><br/>
            <b>Checks Evaluated:</b> {total_checks} &nbsp;|&nbsp;
            Addressed: {addressed} &nbsp;|&nbsp;
            Partial: {partial} &nbsp;|&nbsp;
            Not Identified: {not_id} &nbsp;|&nbsp;
            Manual Review: {manual}
          </td>
        </tr>
      </table>

      <h2 style="color:#162d4c;border-bottom:1px solid #c7d2e2;padding-bottom:3px;">02 Coverage by Regulatory Framework</h2>
      <table style="width:100%;border-collapse:collapse;font-size:9.5px;margin:6px 0 12px 0;">
        <tr style="background:#edf2f8;">
          <th style="text-align:left;padding:6px;">Framework</th>
          <th style="text-align:left;padding:6px;">Status</th>
          <th style="text-align:right;padding:6px;">Coverage</th>
          <th style="text-align:right;padding:6px;">Addressed</th>
          <th style="text-align:right;padding:6px;">Partial</th>
          <th style="text-align:right;padding:6px;">Manual</th>
        </tr>
        {fw_rows_html or "<tr><td colspan='6' style='padding:6px;'>No active regulatory frameworks evaluated.</td></tr>"}
      </table>

      <h2 style="color:#162d4c;border-bottom:1px solid #c7d2e2;padding-bottom:3px;">03 Detailed Findings &amp; Supporting Evidence</h2>
      {findings_html or "<p>No findings generated.</p>"}

      {_ref_section("04 Regulatory Authority Notes (MeitY)", authority_notes)}
      {_ref_section("05 Proposed Legislation & Watch-List (Digital India)", proposed_notes)}

      <h2 style="color:#162d4c;border-bottom:1px solid #c7d2e2;padding-bottom:3px;margin-top:14px;">Scope &amp; Disclaimer</h2>
      <p style="font-size:8.5px;color:#5b6b82;">
        This report reflects documentary evidence identified in the submitted policy text against active normative
        clauses stored in the DRISHTI database (DPDP Act &amp; Rules, IT Act &amp; Rules, CERT-In Directions).
        Regulatory Authorities (MeitY) and Proposed Legislation (Digital India) are shown for informational context only
        and are excluded from compliance scoring. This report is an automated aid and does not constitute legal advice.
      </p>
    </div>
    """

    story = pymupdf.Story(html=html)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (36, 40, -36, -42)

    writer_buf = pymupdf.open()
    try:
        # Render Story across pages into an in-memory PDF document
        more = 1
        out_doc = pymupdf.DocumentWriter
        import io
        buf = io.BytesIO()
        writer = out_doc(buf)
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
        writer.close()
        writer_buf = pymupdf.open(stream=buf.getvalue(), filetype="pdf")

        # Stamp page numbers footer
        total_pages = len(writer_buf)
        for idx, page in enumerate(writer_buf, start=1):
            footer_rect = pymupdf.Rect(36, mediabox.height - 28, mediabox.width - 36, mediabox.height - 10)
            page.insert_textbox(
                footer_rect,
                f"DRISHTI Compliance Report  |  Assessment #{assessment.get('assessment_no') or assessment.get('id')}  |  Page {idx} of {total_pages}",
                fontsize=8,
                color=(0.36, 0.42, 0.51),
                align=pymupdf.TEXT_ALIGN_CENTER,
            )

        return writer_buf.tobytes(deflate=True)
    finally:
        writer_buf.close()
