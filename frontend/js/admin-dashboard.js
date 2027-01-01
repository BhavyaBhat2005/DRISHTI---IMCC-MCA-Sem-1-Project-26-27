const ADMIN_TOKEN_KEY = "drishti_admin_token";

let CACHED_USERS = [];
let CACHED_AUDIT_LOGS = [];
let CACHED_NORM_DOCS = [];
let CACHED_TICKETS = [];
let ACTIVE_CLAUSE_DOC_ID = null;
let CACHED_CLAUSES = [];

function esc(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getAdminSession() {
  const name =
    localStorage.getItem("drishti_admin_name") ||
    sessionStorage.getItem("drishti_admin_name") ||
    "System Admin";
  const role =
    localStorage.getItem("drishti_admin_role") ||
    sessionStorage.getItem("drishti_admin_role") ||
    "ADMIN";
  const token =
    localStorage.getItem(ADMIN_TOKEN_KEY) ||
    sessionStorage.getItem(ADMIN_TOKEN_KEY) ||
    "";
  return { name, role, token };
}

function showBanner(msg) {
  const banner = document.getElementById("admin-status-banner");
  if (!banner) return;
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function formatGroupTag(categoryType) {
  if (categoryType === "regulatory_framework") return "Regulatory Framework";
  if (categoryType === "regulatory_authority") return "Regulatory Authority";
  if (categoryType === "proposed_legislation") return "Proposed Legislation";
  return categoryType || "";
}

function handleUnauthorized(res) {
  if (res && res._unauthorized) {
    alert("Admin session expired or missing. Please sign in again.");
    window.location.href = "admin-login.html";
    return true;
  }
  return false;
}

async function loadOverview() {
  const data = await getJson("/admin/overview", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  document.getElementById("kpi-users").textContent = data.active_users;
  document.getElementById("kpi-assessments").textContent = data.total_assessments;
  document.getElementById("kpi-reg-docs").textContent = data.active_reg_docs;
  document.getElementById("kpi-clauses-sub").textContent = data.active_clauses + " approved clauses";
  document.getElementById("kpi-reviews").textContent = data.pending_reviews;
  document.getElementById("kpi-source-sub").textContent = data.source_docs + " source PDFs stored";
  loadAiInsights();

  const tbody = document.getElementById("admin-events-tbody");
  if (!tbody) return;
  const events = data.recent_events || [];
  if (!events.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="small muted">No admin events recorded yet.</td></tr>';
    return;
  }
  tbody.innerHTML = events.map(function (ev) {
    const dt = ev.created_at ? new Date(ev.created_at).toLocaleString("en-IN") : "";
    return (
      "<tr>" +
        "<td>" + esc(dt) + "</td>" +
        "<td><strong>" + esc(ev.actor_name || "System") + "</strong></td>" +
        "<td>" + esc(ev.action) + "</td>" +
        "<td>" + esc(ev.entity_type + " #" + (ev.entity_id || "")) + "</td>" +
        "<td>" + esc(ev.reason || "") + "</td>" +
      "</tr>"
    );
  }).join("");
}

function renderUsersTable() {
  const tbody = document.getElementById("workspaces-tbody");
  const search = (document.getElementById("workspace-search")?.value || "").toLowerCase().trim();
  if (!tbody) return;

  const filtered = CACHED_USERS.filter(function (u) {
    return (
      !search ||
      (u.full_name || "").toLowerCase().includes(search) ||
      (u.email || "").toLowerCase().includes(search) ||
      (u.organisation || "").toLowerCase().includes(search)
    );
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="small muted">No users found.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered.map(function (u) {
    const active = u.is_active !== false;
    return (
      "<tr>" +
        "<td><strong>" + esc(u.full_name) + "</strong></td>" +
        "<td>" + esc(u.email) + "</td>" +
        "<td>" + esc(u.organisation || "—") + "</td>" +
        "<td>" + esc(u.industry || "—") + "</td>" +
        '<td><span class="badge">' + esc(u.role) + "</span></td>" +
        "<td>" + u.assessment_count + "</td>" +
        '<td><span class="badge">' + (active ? "Active" : "Disabled") + "</span></td>" +
        '<td><button type="button" class="btn btn-sm" data-toggle-user="' + u.user_id + '" data-active="' + (active ? "1" : "0") + '">' +
          (active ? "Deactivate" : "Activate") +
        "</button></td>" +
      "</tr>"
    );
  }).join("");

  tbody.querySelectorAll("[data-toggle-user]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const uid = this.getAttribute("data-toggle-user");
      const makeActive = this.getAttribute("data-active") !== "1";
      const res = await sendJson("/admin/users/" + uid + "/status", "PATCH", { is_active: makeActive }, ADMIN_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showBanner(res.message);
        loadUsersAndFiles();
        loadOverview();
        loadAuditLogs();
      }
    });
  });
}

async function loadUsersAndFiles() {
  const [usersRes, assRes] = await Promise.all([
    getJson("/admin/users", ADMIN_TOKEN_KEY),
    getJson("/admin/assessments", ADMIN_TOKEN_KEY)
  ]);

  if (usersRes && !handleUnauthorized(usersRes)) {
    CACHED_USERS = usersRes.users || [];
    renderUsersTable();
  }

  const tbody = document.getElementById("admin-assessments-tbody");
  if (!tbody || !assRes || handleUnauthorized(assRes)) return;

  const list = assRes.assessments || [];
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="small muted">No user assessments uploaded yet.</td></tr>';
    return;
  }

  tbody.innerHTML = list.map(function (a) {
    const srcLabel = a.source_type === "url" ? a.source_url : a.filename;
    const dlSource = a.has_source_file
      ? '<button type="button" class="btn btn-sm" data-dl-src="' + a.id + '" data-fname="' + esc(a.filename) + '">Source PDF</button>'
      : (a.source_type === "url" ? '<span class="small muted">URL</span>' : '<span class="small muted">N/A</span>');
    return (
      "<tr>" +
        "<td><strong>#" + a.id + "</strong></td>" +
        "<td><strong>" + esc(a.user_name) + '</strong><br><span class="small muted">' + esc(a.user_email) + (a.organisation ? " · " + esc(a.organisation) : "") + "</span></td>" +
        "<td><strong>" + esc(a.name) + '</strong><br><span class="small muted">' + esc(srcLabel) + "</span></td>" +
        "<td>" + esc((a.frameworks || []).join(", ")) + "</td>" +
        "<td><strong>" + a.coverage_percent + "%</strong><br><span class='small muted'>" + esc(a.overall_status) + "</span></td>" +
        "<td>" + esc(a.email_status) + "</td>" +
        '<td><div class="action-btns">' +
          dlSource +
          '<button type="button" class="btn btn-sm" data-dl-report="' + a.id + '" data-dl-seq="' + (a.assessment_no || a.id) + '">Report PDF</button>' +
        "</div></td>" +
        '<td><button type="button" class="btn btn-sm" data-del-assessment="' + a.id + '" data-del-name="' + esc(a.name) + '">Delete</button></td>' +
      "</tr>"
    );
  }).join("");

  tbody.querySelectorAll("[data-dl-src]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = this.getAttribute("data-dl-src");
      const fname = this.getAttribute("data-fname") || "source.pdf";
      downloadWithAuth("/assessments/" + id + "/source-file", fname, ADMIN_TOKEN_KEY);
    });
  });

  tbody.querySelectorAll("[data-dl-report]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = this.getAttribute("data-dl-report");
      const seq = this.getAttribute("data-dl-seq") || id;
      downloadWithAuth("/assessments/" + id + "/report.pdf", "DRISHTI_Report_" + seq + ".pdf", ADMIN_TOKEN_KEY);
    });
  });

  tbody.querySelectorAll("[data-del-assessment]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const id = this.getAttribute("data-del-assessment");
      const name = this.getAttribute("data-del-name");
      if (!confirm("Permanently delete assessment '" + name + "' and all its findings?")) {
        return;
      }
      const res = await deleteJson("/admin/assessments/" + id, ADMIN_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showBanner(res.message);
        loadUsersAndFiles();
        loadOverview();
        loadAuditLogs();
      }
    });
  });
}

async function loadRegulatoryDocs() {
  const fw = document.getElementById("cms-filter-fw")?.value || "all";
  const data = await getJson("/admin/regulatory-documents?framework_key=" + encodeURIComponent(fw), ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  const normBody = document.getElementById("cms-normative-tbody");
  const srcBody = document.getElementById("cms-source-tbody");

  const normDocs = data.regulation_documents || [];
  CACHED_NORM_DOCS = normDocs;
  if (normBody) {
    if (!normDocs.length) {
      normBody.innerHTML = '<tr><td colspan="6" class="small muted">No active normative documents for this filter.</td></tr>';
    } else {
      normBody.innerHTML = normDocs.map(function (d) {
        return (
          "<tr>" +
            "<td><strong>" + esc(d.name) + "</strong></td>" +
            "<td>" + esc(d.framework_name || d.framework_key) + '<br><span class="small muted">' + esc(formatGroupTag(d.category_type)) + "</span></td>" +
            "<td>" + esc(d.version_label) + "</td>" +
            "<td>" + d.clause_count + "</td>" +
            '<td><span class="badge">' + esc(d.status).toUpperCase() + "</span></td>" +
            '<td><div class="action-btns">' +
              '<button type="button" class="btn btn-sm" data-edit-doc="' + d.id + '">Edit</button>' +
              '<button type="button" class="btn btn-sm" data-clauses-doc="' + d.id + '">Clauses</button>' +
              '<button type="button" class="btn btn-sm" data-del-doc="' + d.id + '" data-del-kind="regulation" data-del-name="' + esc(d.name) + '">Delete</button>' +
            "</div></td>" +
          "</tr>"
        );
      }).join("");
    }
  }

  const srcDocs = data.source_documents || [];
  if (srcBody) {
    if (!srcDocs.length) {
      srcBody.innerHTML = '<tr><td colspan="5" class="small muted">No source/reference documents for this filter.</td></tr>';
    } else {
      srcBody.innerHTML = srcDocs.map(function (d) {
        return (
          "<tr>" +
            "<td><strong>" + esc(d.name) + "</strong></td>" +
            "<td>" + esc(d.framework_name || d.framework_key) + '<br><span class="small muted">' + esc(formatGroupTag(d.category_type)) + "</span></td>" +
            "<td>" + esc(d.document_type) + "</td>" +
            '<td class="small muted">' + esc(d.original_filename) + "</td>" +
            '<td><button type="button" class="btn btn-sm" data-del-doc="' + d.id + '" data-del-kind="source" data-del-name="' + esc(d.name) + '">Delete</button></td>' +
          "</tr>"
        );
      }).join("");
    }
  }

  document.querySelectorAll("[data-edit-doc]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = Number(this.getAttribute("data-edit-doc"));
      const doc = CACHED_NORM_DOCS.find(function (item) { return Number(item.id) === id; });
      if (!doc) return;
      openEditDocCard(doc);
    });
  });

  document.querySelectorAll("[data-clauses-doc]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = Number(this.getAttribute("data-clauses-doc"));
      loadDocumentClauses(id);
    });
  });

  document.querySelectorAll("[data-del-doc]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const id = this.getAttribute("data-del-doc");
      const kind = this.getAttribute("data-del-kind");
      const name = this.getAttribute("data-del-name");
      if (!confirm("Remove '" + name + "' from the active DRISHTI database? Future assessments will no longer include it.")) {
        return;
      }
      const res = await deleteJson("/admin/regulatory-documents/" + id + "?kind=" + kind, ADMIN_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showBanner(res.message);
        loadRegulatoryDocs();
        loadOverview();
        loadAuditLogs();
      }
    });
  });
}

async function loadAuditLogs() {
  const data = await getJson("/admin/audit-logs", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  CACHED_AUDIT_LOGS = data.logs || [];
  const tbody = document.getElementById("audit-tbody");
  if (!tbody) return;

  if (!CACHED_AUDIT_LOGS.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="small muted">No audit logs recorded yet.</td></tr>';
    return;
  }

  tbody.innerHTML = CACHED_AUDIT_LOGS.map(function (l) {
    const dt = l.created_at ? new Date(l.created_at).toLocaleString("en-IN") : "";
    return (
      "<tr>" +
        "<td><strong>#" + l.id + "</strong></td>" +
        "<td>" + esc(dt) + "</td>" +
        "<td>" + esc(l.actor_name || "System") + "</td>" +
        "<td>" + esc(l.action) + "</td>" +
        "<td>" + esc(l.entity_type + " #" + (l.entity_id || "")) + "</td>" +
        "<td>" + esc(l.reason || "") + "</td>" +
      "</tr>"
    );
  }).join("");
}

function switchSection(sectionName) {
  const titles = {
    overview: ["Admin Dashboard", "Monitor live users, uploaded policy files, and update the regulatory PDF database."],
    workspaces: ["Users & Uploaded Files", "View all registered accounts, user-uploaded PDFs/URLs, and generated compliance reports."],
    cms: ["Regulatory Database", "Add new regulatory PDFs or delete existing documents — updates Neon DB and reports immediately."],
    support: ["Support Queries", "View submitted support enquiries, update status, and email replies directly to users."],
    "audit-logs": ["Audit Logs", "Chronological trail of regulatory PDF ingestions, deletions, and admin actions."]
  };

  document.querySelectorAll(".nav-link").forEach(function (btn) {
    btn.classList.toggle("active", btn.getAttribute("data-section") === sectionName);
  });
  document.querySelectorAll(".panel-section").forEach(function (sec) {
    sec.classList.toggle("hidden", sec.id !== "section-" + sectionName);
  });

  const crumb = document.getElementById("active-crumb");
  const titleEl = document.getElementById("section-title");
  const subEl = document.getElementById("section-subtitle");
  if (crumb) crumb.textContent = titles[sectionName]?.[0] || "Admin";
  if (titleEl && titles[sectionName]) titleEl.textContent = titles[sectionName][0];
  if (subEl && titles[sectionName]) subEl.textContent = titles[sectionName][1];
  if (sectionName === "support") loadSupportTickets();
}

function exportAuditCsv() {
  const rows = [
    ["ID", "Timestamp", "Actor", "Action", "Entity Type", "Entity ID", "Reason"],
    ...CACHED_AUDIT_LOGS.map(function (l) {
      return [l.id, l.created_at || "", l.actor_name || "System", l.action, l.entity_type, l.entity_id || "", l.reason || ""];
    })
  ];
  const csv = rows.map(function (r) {
    return r.map(function (cell) { return '"' + String(cell).replace(/"/g, '""') + '"'; }).join(",");
  }).join("\n");

  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "drishti-audit-logs.csv";
  a.click();
  URL.revokeObjectURL(url);
  showBanner("Exported drishti-audit-logs.csv.");
}

// Init
const session = getAdminSession();
if (!session.token) {
  window.location.href = "admin-login.html";
}

const nameEl = document.getElementById("admin-display-name");
const badgeEl = document.getElementById("admin-role-badge");
if (nameEl) nameEl.textContent = session.name;
if (badgeEl) badgeEl.textContent = String(session.role).toUpperCase();

document.querySelectorAll(".nav-link").forEach(function (btn) {
  btn.addEventListener("click", function () {
    switchSection(this.getAttribute("data-section"));
  });
});

document.getElementById("workspace-search")?.addEventListener("input", renderUsersTable);
document.getElementById("cms-filter-fw")?.addEventListener("change", loadRegulatoryDocs);

const uploadForm = document.getElementById("admin-pdf-upload-form");
if (uploadForm) {
  uploadForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const fileInput = document.getElementById("reg-pdf-file");
    if (!fileInput || !fileInput.files[0]) {
      alert("Please choose a PDF file.");
      return;
    }

    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    fd.append("framework_key", document.getElementById("reg-framework-key").value);
    fd.append("document_name", document.getElementById("reg-doc-name").value.trim());
    fd.append("version_label", document.getElementById("reg-version-label").value.trim());
    fd.append("document_type", document.getElementById("reg-doc-type").value);
    const effDate = (document.getElementById("reg-effective-date")?.value || "").trim();
    if (effDate) fd.append("effective_date", effDate);
    fd.append("load_as_regulation", document.getElementById("reg-load-normative").checked ? "true" : "false");
    fd.append("activate", document.getElementById("reg-activate-now").checked ? "true" : "false");

    const btn = document.getElementById("reg-upload-btn");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Ingesting into Neon...";
    try {
      const res = await sendFormData("/admin/regulatory-documents/upload", fd, ADMIN_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showBanner(res.message + " (Chunks: " + res.result.chunks_added + ", Requirements: " + res.result.requirements_added + ")");
        uploadForm.reset();
        document.getElementById("reg-load-normative").checked = true;
        document.getElementById("reg-activate-now").checked = true;
        loadRegulatoryDocs();
        loadOverview();
        loadAuditLogs();
      }
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });
}

document.getElementById("refresh-admin-btn")?.addEventListener("click", function () {
  loadOverview();
  loadUsersAndFiles();
  loadRegulatoryDocs();
  loadBillingOverview();
  loadSupportTickets();
  loadAuditLogs();
  showBanner("Live data refreshed from Neon PostgreSQL.");
});

document.getElementById("export-audit-btn")?.addEventListener("click", exportAuditCsv);

document.getElementById("admin-logout-btn")?.addEventListener("click", function () {
  ["drishti_admin_token", "drishti_admin_role", "drishti_admin_name"].forEach(function (k) {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  window.location.href = "admin-login.html";
});

loadOverview();
loadUsersAndFiles();
loadRegulatoryDocs();
loadBillingOverview();
loadSupportTickets();
loadAuditLogs();

async function loadBillingOverview() {
  const data = await getJson("/admin/billing", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  const s = data.summary || {};
  const revEl = document.getElementById("bill-revenue");
  const paidEl = document.getElementById("bill-paid-count");
  const totalSubEl = document.getElementById("bill-total-sub");
  const activeEl = document.getElementById("bill-active-subs");
  const cancelEl = document.getElementById("bill-cancelled-subs");
  const lossEl = document.getElementById("bill-cancelled-loss");

  if (revEl) revEl.textContent = "₹" + Number(s.total_revenue || 0).toLocaleString("en-IN");
  if (paidEl) paidEl.textContent = s.paid_count || 0;
  if (totalSubEl) totalSubEl.textContent = (s.total_payments || 0) + " total orders";
  if (activeEl) activeEl.textContent = s.active_subscriptions || 0;
  if (cancelEl) cancelEl.textContent = s.cancelled_subscriptions || 0;
  if (lossEl) lossEl.textContent = "Loss: ₹" + Number(s.cancelled_loss || 0).toLocaleString("en-IN");

  const subsTbody = document.getElementById("admin-subs-tbody");
  const subs = data.subscriptions || [];
  if (subsTbody) {
    if (!subs.length) {
      subsTbody.innerHTML = '<tr><td colspan="6" class="small muted">No subscriptions recorded yet.</td></tr>';
    } else {
      subsTbody.innerHTML = subs.map(function (sub) {
        const exp = sub.expires_at ? new Date(sub.expires_at).toLocaleDateString("en-IN") : "-";
        return (
          "<tr>" +
            "<td><strong>" + esc(sub.full_name) + '</strong><br><span class="small muted">' + esc(sub.email) + (sub.organisation ? " · " + esc(sub.organisation) : "") + "</span></td>" +
            "<td><strong>" + esc(String(sub.plan).toUpperCase()) + "</strong></td>" +
            "<td>" + esc(sub.credits_granted) + "</td>" +
            "<td>" + esc(sub.consultations_used + " / " + sub.consultations_allowance) + "</td>" +
            '<td><span class="badge">' + esc(String(sub.status).toUpperCase()) + "</span></td>" +
            "<td>" + esc(exp) + "</td>" +
          "</tr>"
        );
      }).join("");
    }
  }

  const payTbody = document.getElementById("admin-payments-tbody");
  const pays = data.payments || [];
  if (payTbody) {
    if (!pays.length) {
      payTbody.innerHTML = '<tr><td colspan="7" class="small muted">No payment transactions recorded yet.</td></tr>';
    } else {
      payTbody.innerHTML = pays.map(function (p) {
        const dt = p.created_at ? new Date(p.created_at).toLocaleString("en-IN") : "-";
        return (
          "<tr>" +
            "<td><strong>" + esc(p.receipt_number !== "-" ? p.receipt_number : ("#" + p.id)) + "</strong></td>" +
            "<td><strong>" + esc(p.full_name) + '</strong><br><span class="small muted">' + esc(p.email) + "</span></td>" +
            "<td>" + esc(p.kind + " / " + p.plan) + "</td>" +
            "<td>₹" + Number(p.amount || 0).toLocaleString("en-IN") + "</td>" +
            "<td>" + esc(p.payment_method) + "</td>" +
            '<td><span class="badge">' + esc(String(p.status).toUpperCase()) + "</span></td>" +
            "<td>" + esc(dt) + "</td>" +
          "</tr>"
        );
      }).join("");
    }
  }
}

document.getElementById("support-filter-status")?.addEventListener("change", renderSupportTickets);

async function loadSupportTickets() {
  const data = await getJson("/admin/support-tickets", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;
  CACHED_TICKETS = data.tickets || [];
  renderSupportTickets();
}

function renderSupportTickets() {
  const tbody = document.getElementById("admin-support-tbody");
  if (!tbody) return;
  const filter = document.getElementById("support-filter-status")?.value || "all";
  const rows = CACHED_TICKETS.filter(function (t) {
    return filter === "all" || t.status === filter;
  });
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="small muted">No support queries found.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(function (t) {
    const dt = t.created_at ? new Date(t.created_at).toLocaleString("en-IN") : "";
    const msgPreview = String(t.description || "").slice(0, 120);
    return (
      "<tr>" +
        "<td><strong>#" + t.id + "</strong><br><span class='small muted'>" + esc(dt) + "</span></td>" +
        "<td><strong>" + esc(t.name) + "</strong>" +
          (t.email ? '<br><span class="small muted">' + esc(t.email) + "</span>" : "") +
          (t.organisation ? '<br><span class="small muted">' + esc(t.organisation) + "</span>" : "") +
        "</td>" +
        '<td><span class="badge">' + esc((t.enquiry_type || "support").replace(/_/g, " ")) + "</span></td>" +
        "<td><strong>" + esc(t.subject) + '</strong><br><span class="small muted">' + esc(msgPreview) + (String(t.description || "").length > 120 ? "…" : "") + "</span>" +
          (t.admin_reply ? '<br><span class="small" style="color:#1e7a4f;">Replied' + (t.replied_at ? " (" + esc(new Date(t.replied_at).toLocaleDateString("en-IN")) + ")" : "") + "</span>" : "") +
        "</td>" +
        '<td><span class="badge">' + esc(String(t.status || "open").replace(/_/g, " ").toUpperCase()) + "</span></td>" +
        '<td><button type="button" class="btn btn-sm" data-reply-ticket="' + t.id + '">View / Reply</button></td>' +
      "</tr>"
    );
  }).join("");

  tbody.querySelectorAll("[data-reply-ticket]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = Number(this.getAttribute("data-reply-ticket"));
      const t = CACHED_TICKETS.find(function (item) { return Number(item.id) === id; });
      if (!t) return;
      openSupportReplyCard(t);
    });
  });
}

function openSupportReplyCard(t) {
  const card = document.getElementById("admin-support-reply-card");
  if (!card) return;
  document.getElementById("support-ticket-id").value = t.id;
  document.getElementById("support-reply-heading").textContent = "Query #" + t.id + ": " + (t.subject || "");
  document.getElementById("support-reply-meta").textContent =
    (t.name || "") +
    (t.email ? " (" + t.email + ")" : "") +
    (t.organisation ? " · " + t.organisation : "") +
    " · " + (t.enquiry_type || "support");
  document.getElementById("support-reply-message-box").textContent = t.description || "(No message body)";
  document.getElementById("support-ticket-status").value = t.status || "open";
  document.getElementById("support-previous-reply").value = t.admin_reply || "";
  document.getElementById("support-admin-reply").value = "";
  card.classList.remove("hidden");
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

document.getElementById("support-reply-close-btn")?.addEventListener("click", function () {
  document.getElementById("admin-support-reply-card")?.classList.add("hidden");
});

document.getElementById("admin-support-reply-form")?.addEventListener("submit", async function (event) {
  event.preventDefault();
  const id = document.getElementById("support-ticket-id").value;
  if (!id) return;
  const status = document.getElementById("support-ticket-status").value;
  const replyText = document.getElementById("support-admin-reply").value.trim();

  const btn = document.getElementById("support-reply-submit-btn");
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Saving...";
  try {
    const res = await sendJson(
      "/admin/support-tickets/" + id,
      "PATCH",
      { status: status, admin_reply: replyText || null },
      ADMIN_TOKEN_KEY
    );
    if (res && !handleUnauthorized(res)) {
      const msg = res.message || "Support query updated!";
      showBanner(msg);
      showAdminPopup(msg);
      document.getElementById("admin-support-reply-card").classList.add("hidden");
      await loadSupportTickets();
    }
  } catch (err) {
    showBanner("Failed to update support query: " + (err.message || err), true);
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
});

function showAdminPopup(message) {
  let toast = document.getElementById("admin-toast-popup");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "admin-toast-popup";
    toast.style.cssText =
      "position:fixed;bottom:24px;right:24px;z-index:9999;display:flex;align-items:center;gap:10px;" +
      "background:#0f172a;color:#fff;padding:12px 18px;border-radius:10px;" +
      "box-shadow:0 10px 25px rgba(15,23,42,0.22);font-size:0.9rem;font-weight:500;";
    document.body.appendChild(toast);
  }
  toast.innerHTML = '<span style="width:22px;height:22px;border-radius:50%;background:#16a34a;color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:0.78rem;font-weight:700;">✓</span><span>' + esc(message) + '</span>';
  toast.style.display = "flex";
  clearTimeout(toast._timer);
  toast._timer = setTimeout(function () {
    toast.style.display = "none";
  }, 3500);
}

async function loadAiInsights() {
  const data = await getJson("/admin/ai-insights", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  const badge = document.getElementById("admin-pending-clauses-badge");
  if (badge) badge.textContent = data.pending_clauses + " pending clauses";

  const tbody = document.getElementById("admin-ai-hotspots-tbody");
  if (!tbody) return;

  const rows = data.gap_hotspots || [];
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="small muted">No unmatched or manual-review hotspots recorded yet.</td></tr>';
    return;
  }

  tbody.innerHTML = rows.map(function (r) {
    return (
      "<tr>" +
        "<td><strong>" + esc(r.check_title) + "</strong></td>" +
        "<td>" + esc(r.category) + "</td>" +
        "<td>" + esc(r.framework_hint || "-") + "</td>" +
        "<td>" + r.not_identified_count + "</td>" +
        "<td>" + r.manual_review_count + "</td>" +
      "</tr>"
    );
  }).join("");
}

function openEditDocCard(doc) {
  const card = document.getElementById("admin-edit-doc-card");
  if (!card) return;
  document.getElementById("edit-doc-id").value = doc.id;
  document.getElementById("edit-doc-heading").textContent = "Edit: " + doc.name;
  document.getElementById("edit-doc-name").value = doc.name || "";
  document.getElementById("edit-doc-version").value = doc.version_label || "";
  document.getElementById("edit-doc-framework").value = doc.framework_key || "DPDP";
  document.getElementById("edit-doc-status").value = doc.status || "active";
  document.getElementById("edit-doc-effective").value = doc.effective_date ? String(doc.effective_date).slice(0, 10) : "";
  document.getElementById("edit-doc-reason").value = "";
  card.classList.remove("hidden");
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

document.getElementById("edit-doc-cancel-btn")?.addEventListener("click", function () {
  document.getElementById("admin-edit-doc-card")?.classList.add("hidden");
});

document.getElementById("admin-edit-doc-form")?.addEventListener("submit", async function (event) {
  event.preventDefault();
  const docId = document.getElementById("edit-doc-id").value;
  const payload = {
    name: document.getElementById("edit-doc-name").value.trim(),
    version_label: document.getElementById("edit-doc-version").value.trim(),
    framework_key: document.getElementById("edit-doc-framework").value,
    status: document.getElementById("edit-doc-status").value,
    effective_date: document.getElementById("edit-doc-effective").value || null,
    reason: document.getElementById("edit-doc-reason").value.trim() || "Updated by administrator"
  };

  const res = await sendJson("/admin/regulatory-documents/" + docId, "PATCH", payload, ADMIN_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    showBanner(res.message);
    document.getElementById("admin-edit-doc-card").classList.add("hidden");
    loadRegulatoryDocs();
    loadOverview();
    loadAuditLogs();
  }
});

function resetClauseForm() {
  document.getElementById("clause-edit-id").value = "";
  document.getElementById("clause-no-input").value = "";
  document.getElementById("clause-category-input").value = "";
  document.getElementById("clause-approval-input").value = "approved";
  document.getElementById("clause-text-input").value = "";
  document.getElementById("clause-save-btn").textContent = "Add Clause";
  document.getElementById("clause-reset-btn").classList.add("hidden");
}

async function loadDocumentClauses(docId) {
  const data = await getJson("/admin/regulatory-documents/" + docId + "/clauses", ADMIN_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  ACTIVE_CLAUSE_DOC_ID = docId;
  CACHED_CLAUSES = data.clauses || [];

  const card = document.getElementById("admin-clauses-card");
  const heading = document.getElementById("clauses-doc-heading");
  const sub = document.getElementById("clauses-doc-sub");
  const tbody = document.getElementById("admin-clauses-tbody");

  if (heading) heading.textContent = "Clauses: " + data.document.name;
  if (sub) sub.textContent = (data.document.framework_name || "") + " · " + (data.document.version_label || "") + " (" + CACHED_CLAUSES.length + " clauses)";
  resetClauseForm();
  card.classList.remove("hidden");
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });

  if (!tbody) return;
  if (!CACHED_CLAUSES.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="small muted">No clauses found for this Act/Rule yet. Use the form above to add one.</td></tr>';
    return;
  }

  tbody.innerHTML = CACHED_CLAUSES.map(function (c) {
    return (
      "<tr>" +
        "<td><strong>" + esc(c.clause_no || "-") + "</strong></td>" +
        "<td>" + esc(c.category || "General") + "</td>" +
        '<td class="small">' + esc(c.clause) + "</td>" +
        '<td><span class="badge">' + esc(c.approval_status || "approved").toUpperCase() + "</span></td>" +
        '<td><div class="action-btns">' +
          '<button type="button" class="btn btn-sm" data-edit-clause="' + c.id + '">Edit</button>' +
          '<button type="button" class="btn btn-sm" data-del-clause="' + c.id + '" data-del-no="' + esc(c.clause_no || c.id) + '">Delete</button>' +
        "</div></td>" +
      "</tr>"
    );
  }).join("");

  tbody.querySelectorAll("[data-edit-clause]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = Number(this.getAttribute("data-edit-clause"));
      const item = CACHED_CLAUSES.find(function (c) { return Number(c.id) === id; });
      if (!item) return;
      document.getElementById("clause-edit-id").value = item.id;
      document.getElementById("clause-no-input").value = item.clause_no || "";
      document.getElementById("clause-category-input").value = item.category || "";
      document.getElementById("clause-approval-input").value = item.approval_status || "approved";
      document.getElementById("clause-text-input").value = item.clause || "";
      document.getElementById("clause-save-btn").textContent = "Save Clause Changes";
      document.getElementById("clause-reset-btn").classList.remove("hidden");
    });
  });

  tbody.querySelectorAll("[data-del-clause]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const id = this.getAttribute("data-del-clause");
      const label = this.getAttribute("data-del-no");
      if (!confirm("Delete clause '" + label + "'?")) return;
      const res = await deleteJson("/admin/regulatory-clauses/" + id, ADMIN_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showBanner(res.message);
        loadDocumentClauses(ACTIVE_CLAUSE_DOC_ID);
        loadRegulatoryDocs();
        loadOverview();
        loadAuditLogs();
      }
    });
  });
}

document.getElementById("clauses-close-btn")?.addEventListener("click", function () {
  document.getElementById("admin-clauses-card")?.classList.add("hidden");
  ACTIVE_CLAUSE_DOC_ID = null;
});

document.getElementById("clause-reset-btn")?.addEventListener("click", resetClauseForm);

document.getElementById("admin-clause-form")?.addEventListener("submit", async function (event) {
  event.preventDefault();
  if (!ACTIVE_CLAUSE_DOC_ID) return;

  const editId = document.getElementById("clause-edit-id").value;
  const payload = {
    clause_no: document.getElementById("clause-no-input").value.trim(),
    category: document.getElementById("clause-category-input").value.trim(),
    approval_status: document.getElementById("clause-approval-input").value,
    clause: document.getElementById("clause-text-input").value.trim()
  };

  let res;
  if (editId) {
    res = await sendJson("/admin/regulatory-clauses/" + editId, "PATCH", payload, ADMIN_TOKEN_KEY);
  } else {
    res = await sendJson("/admin/regulatory-documents/" + ACTIVE_CLAUSE_DOC_ID + "/clauses", "POST", payload, ADMIN_TOKEN_KEY);
  }

  if (res && !handleUnauthorized(res)) {
    showBanner(res.message);
    loadDocumentClauses(ACTIVE_CLAUSE_DOC_ID);
    loadRegulatoryDocs();
    loadOverview();
    loadAuditLogs();
  }
});
