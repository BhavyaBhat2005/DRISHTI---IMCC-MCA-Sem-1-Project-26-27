const ADMIN_TOKEN_KEY = "drishti_admin_token";

let CACHED_USERS = [];
let CACHED_AUDIT_LOGS = [];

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
            '<td><button type="button" class="btn btn-sm" data-del-doc="' + d.id + '" data-del-kind="regulation" data-del-name="' + esc(d.name) + '">Delete</button></td>' +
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
loadAuditLogs();
