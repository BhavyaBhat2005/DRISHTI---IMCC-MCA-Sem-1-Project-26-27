// Legal report page — renders a completed consultation memo from the API.
// Usage: legal-report.html?id=<consultation_id>

function esc(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtDate(iso, withTime) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return "";
  const opts = { day: "2-digit", month: "short", year: "numeric" };
  if (withTime) {
    opts.hour = "2-digit";
    opts.minute = "2-digit";
  }
  return d.toLocaleDateString("en-IN", opts);
}

// advisor_response may end with "\n\nCitations: ..." (appended by the advisor UI).
function splitMemo(raw) {
  const text = String(raw || "");
  const idx = text.search(/\n\s*Citations\s*:/i);
  if (idx === -1) return { body: text.trim(), citations: "" };
  return {
    body: text.slice(0, idx).trim(),
    citations: text.slice(idx).replace(/^\s*Citations\s*:\s*/i, "").trim()
  };
}

function memoParagraphs(body) {
  return body
    .split(/\n{2,}/)
    .map(function (p) { return p.trim(); })
    .filter(Boolean)
    .map(function (p) {
      return '<p style="margin:0 0 12px 0;font-size:13.5px;color:#1b2636;line-height:1.7;white-space:pre-line;">' + esc(p) + "</p>";
    })
    .join("");
}

function renderReport(c) {
  const root = document.getElementById("legal-report-root");
  if (!root) return;

  const memo = splitMemo(c.advisor_response);
  const hasMemo = memo.body.length > 0;
  const statusLabel = String(c.status || "").replace(/_/g, " ");
  const meetingWhen = [fmtDate(c.scheduled_at, true), c.time_slot].filter(Boolean).join(" · ");

  const detailsRows = [
    ["Client", c.client_org || c.client_name || "Client workspace"],
    ["Advisor", c.advisor_name + (c.advisor_bar_id ? " · Bar ID " + c.advisor_bar_id : "")],
    c.advisor_specialization ? ["Specialisation", c.advisor_specialization] : null,
    ["Consultation date", fmtDate(c.created_at) || "-"],
    c.scheduled_at ? ["Meeting", meetingWhen + (c.timezone ? " (" + c.timezone + ")" : "")] : null,
    ["Related assessment", c.assessment_name || "General query"],
    c.coverage_percent !== null && c.coverage_percent !== undefined
      ? ["Assessment coverage", c.coverage_percent + "%" + (c.overall_status ? " · " + c.overall_status : "")]
      : null,
    c.paid_amount > 0 ? ["Consultation fee", "₹" + Number(c.paid_amount).toLocaleString("en-IN")] : ["Consultation fee", "Included in plan"]
  ].filter(Boolean);

  const detailsTable = detailsRows.map(function (r) {
    return '<tr>' +
      '<td style="padding:8px 12px;font-size:12.5px;color:#5b6b82;border-top:1px solid #e6ebf2;vertical-align:top;">' + esc(r[0]) + "</td>" +
      '<td style="padding:8px 12px;font-size:12.5px;color:#162d4c;border-top:1px solid #e6ebf2;text-align:right;">' + esc(r[1]) + "</td>" +
      "</tr>";
  }).join("");

  const guidanceHtml = hasMemo
    ? '<h3>03 &nbsp;Advisor guidance</h3>' + memoParagraphs(memo.body)
    : '<h3>03 &nbsp;Advisor guidance</h3><p class="small muted">The advisor has not published guidance for this consultation yet.</p>';

  const citationsHtml = memo.citations
    ? '<h3>04 &nbsp;Regulatory citations</h3><p>' + esc(memo.citations) + "</p>"
    : "";

  const signoffDate = fmtDate(c.completed_at || c.created_at);

  root.innerHTML =
    '<div class="page-header">' +
      '<div>' +
        '<div class="eyebrow">Consultation #' + c.id + ' &middot; Professional legal report</div>' +
        '<h1>' + esc(c.assessment_name || "Legal consultation") + "</h1>" +
        '<p>Consultation with ' + esc(c.advisor_name) +
          (c.created_at ? " &nbsp;&middot;&nbsp; " + esc(fmtDate(c.created_at)) : "") +
          " &nbsp;&middot;&nbsp; " + esc(statusLabel.charAt(0).toUpperCase() + statusLabel.slice(1)) + "</p>" +
      "</div>" +
      '<div class="header-actions">' +
        '<a href="legal-consultation.html" class="btn">Back to consultations</a>' +
        '<a href="#" class="btn btn-primary" onclick="window.print(); return false;">Download PDF &darr;</a>' +
      "</div>" +
    "</div>" +

    '<div class="notice mb-lg">' +
      "<strong>Advisor-authored guidance. Not an AI-generated legal opinion.</strong> " +
      "Prepared within the agreed consultation scope. Read alongside the advisor's engagement terms." +
    "</div>" +

    '<div class="grid-2">' +
      '<article class="card memo">' +
        '<div class="eyebrow eyebrow-muted">Confidential &middot; For the named client only</div>' +
        "<h1>Consultation memorandum</h1>" +

        "<h3>01 &nbsp;Consultation details</h3>" +
        '<table style="width:100%;border-collapse:collapse;margin:0 0 8px 0;">' + detailsTable + "</table>" +

        "<h3>02 &nbsp;Client query</h3>" +
        '<p style="font-size:13.5px;color:#1b2636;line-height:1.7;white-space:pre-line;">' + esc(c.query || "No query recorded.") + "</p>" +

        guidanceHtml +
        citationsHtml +

        '<div class="callout">' +
          "<strong>A policy gap is not, by itself, a legal conclusion.</strong>" +
          "<p>The absence of a clause in the reviewed document does not establish the absence of an operational control. Internal procedures and legal obligations must be considered.</p>" +
        "</div>" +

        "<h3>05 &nbsp;Scope &amp; qualifications</h3>" +
        "<p>Guidance reflects the information provided at the time of consultation and the agreed scope. " +
        "It is not a guarantee of compliance. Changes in facts or law may require further advice. " +
        "No advice is provided to third parties.</p>" +

        '<p class="memo-signoff">Prepared by ' + esc(c.advisor_name) +
          (c.advisor_specialization ? "<br>" + esc(c.advisor_specialization) : "") +
          (signoffDate ? " &middot; " + esc(signoffDate) : "") + "</p>" +
      "</article>" +

      '<div class="stack">' +
        '<section class="card advisor">' +
          "<h3>Your legal advisor</h3>" +
          '<h3 class="mt-sm">' + esc(c.advisor_name) + "</h3>" +
          '<div class="meta">' + esc(c.advisor_specialization || "Legal advisory") +
            (c.advisor_bar_id ? "<br>Bar ID: " + esc(c.advisor_bar_id) : "") + "</div>" +
          '<p class="small text-green fw-600 mt-sm mb-md">' + esc(statusLabel.charAt(0).toUpperCase() + statusLabel.slice(1)) + "</p>" +
          (c.meeting_link && c.status === "scheduled"
            ? '<a href="' + esc(c.meeting_link) + '" target="_blank" rel="noopener" class="btn btn-primary mt-0">Join meeting</a>'
            : '<a href="legal-consultation.html" class="btn btn-primary mt-0">Request a follow-up</a>') +
        "</section>" +

        (c.assessment_id
          ? '<section class="card">' +
              '<h2 class="mb-md">Related assessment</h2>' +
              "<p>" + esc(c.assessment_name || "Assessment") +
                (c.coverage_percent !== null && c.coverage_percent !== undefined
                  ? " — " + c.coverage_percent + "% coverage" : "") + "</p>" +
              '<a href="assessment-report.html?id=' + encodeURIComponent(c.assessment_id) + '" class="btn">View assessment report</a>' +
            "</section>"
          : "") +

        '<section class="card side-card">' +
          "<h2 class=\"mb-xs\">Confidentiality &amp; access</h2>" +
          "<p>Share only with authorised team members. Privilege and confidentiality depend on the engagement and applicable law; do not assume privilege automatically applies.</p>" +
        "</section>" +
      "</div>" +
    "</div>";
}

(async function () {
  const params = new URLSearchParams(window.location.search);
  const id = params.get("id");
  const root = document.getElementById("legal-report-root");
  if (!id) {
    if (root) root.innerHTML = '<p class="small muted">No consultation specified. Open a report from your consultation history.</p>';
    return;
  }
  if (!sessionStorage.getItem("access_token") && !localStorage.getItem("access_token")) {
    window.location.href = "index.html";
    return;
  }

  const data = await getJson("/consultations/" + encodeURIComponent(id));
  if (!data || data._unauthorized) {
    if (root && !data) root.innerHTML = '<p class="small muted">Could not load this consultation report.</p>';
    return;
  }
  renderReport(data);
})();
