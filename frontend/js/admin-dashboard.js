const ADMIN_API_URL = "http://127.0.0.1:8000";

const MOCK_EVENTS = [
  { time: "15 Dec 2026, 01:10", actor: "System Admin", action: "Updated retention policy", target: "Northstar Technologies", severity: "info" },
  { time: "14 Dec 2026, 18:42", actor: "Adv. Meera Iyer", action: "Completed legal memo", target: "LC-2026-008", severity: "info" },
  { time: "14 Dec 2026, 14:15", actor: "Priya Nair", action: "High-gap assessment flagged", target: "DR-2026-021", severity: "warning" },
  { time: "13 Dec 2026, 11:05", actor: "Security Monitor", action: "Repeated failed login attempt", target: "admin@drishti.example", severity: "critical" }
];

const MOCK_WORKSPACES = [
  { id: "ws-1", name: "Northstar Technologies", industry: "Technology & SaaS", contact: "Ananya Sharma", assessments: 24, status: "active" },
  { id: "ws-2", name: "Veridian Health Systems", industry: "Healthcare", contact: "Dr. R. Kulkarni", assessments: 15, status: "active" },
  { id: "ws-3", name: "FinBridge Ledger", industry: "FinTech", contact: "Siddharth Verma", assessments: 9, status: "pending" }
];

const MOCK_ADVISORS = [
  { name: "Adv. Meera Iyer", spec: "Privacy & technology law", exp: "12 years", consultations: 34, status: "active" },
  { name: "Adv. Arjun Rao", spec: "Data protection & governance", exp: "9 years", consultations: 21, status: "active" },
  { name: "Adv. Kavya Menon", spec: "Regulatory & commercial law", exp: "11 years", consultations: 18, status: "pending" }
];

const MOCK_AUDIT_LOGS = [
  { id: "AUD-904", time: "15 Dec 2026, 01:10 IST", actor: "System Admin", action: "POLICY_UPDATE", details: "Retention window set to 90 days" },
  { id: "AUD-903", time: "14 Dec 2026, 18:42 IST", actor: "Adv. Meera Iyer", action: "MEMO_PUBLISHED", details: "Published LC-2026-008 for DR-2026-024" },
  { id: "AUD-902", time: "14 Dec 2026, 14:15 IST", actor: "System", action: "COVERAGE_ALERT", details: "DR-2026-021 coverage below 50%" }
];

const MOCK_CMS_ENTRIES = [
  {
    id: "cms-1",
    code: "DPDP-SEC-8-7",
    framework: "DPDP",
    version: "v2026.1",
    status: "published",
    title: "Data erasure when specified purpose is no longer served",
    sectors: "SaaS, FinTech, E-Commerce, EdTech",
    summary: "Verify retention criteria, deletion triggers, and legal retention exceptions."
  },
  {
    id: "cms-2",
    code: "CERT-IN-70B",
    framework: "CERT-In",
    version: "v2025.4",
    status: "published",
    title: "Cyber incident reporting & log retention alignment",
    sectors: "SaaS, FinTech, E-Commerce",
    summary: "Check incident escalation references and required log retention disclosures."
  },
  {
    id: "cms-3",
    code: "IT-RULES-SPDI-4",
    framework: "IT Rules",
    version: "v2026.1-draft",
    status: "draft",
    title: "Privacy policy clarity for sensitive personal data",
    sectors: "EdTech, E-Commerce",
    summary: "Draft check covering collection purpose, consent withdrawal, and grievance officer contact."
  }
];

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
    localStorage.getItem("drishti_admin_token") ||
    sessionStorage.getItem("drishti_admin_token") ||
    "";
  return { name, role, token };
}

function showBanner(msg) {
  const banner = document.getElementById("admin-status-banner");
  if (!banner) return;
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function appendAuditEntry(action, details) {
  MOCK_AUDIT_LOGS.unshift({
    id: "AUD-" + Math.floor(910 + Math.random() * 89),
    time: new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST",
    actor: getAdminSession().name,
    action: action,
    details: details
  });
  renderAuditLogs();
}

function renderEvents() {
  const tbody = document.getElementById("admin-events-tbody");
  const search = (document.getElementById("event-search")?.value || "").toLowerCase().trim();
  const severity = document.getElementById("event-severity")?.value || "all";
  if (!tbody) return;

  const filtered = MOCK_EVENTS.filter(function (ev) {
    const matchesSeverity = severity === "all" || ev.severity === severity;
    const matchesText =
      !search ||
      ev.actor.toLowerCase().includes(search) ||
      ev.action.toLowerCase().includes(search) ||
      ev.target.toLowerCase().includes(search);
    return matchesSeverity && matchesText;
  });

  tbody.innerHTML = filtered
    .map(function (ev) {
      return (
        "<tr>" +
          "<td>" + ev.time + "</td>" +
          "<td><strong>" + ev.actor + "</strong></td>" +
          "<td>" + ev.action + "</td>" +
          "<td>" + ev.target + "</td>" +
          '<td><span class="badge badge-' + ev.severity + '">' + ev.severity.toUpperCase() + "</span></td>" +
        "</tr>"
      );
    })
    .join("");
}

function renderWorkspaces() {
  const tbody = document.getElementById("workspaces-tbody");
  const search = (document.getElementById("workspace-search")?.value || "").toLowerCase().trim();
  if (!tbody) return;

  const filtered = MOCK_WORKSPACES.filter(function (ws) {
    return (
      !search ||
      ws.name.toLowerCase().includes(search) ||
      ws.contact.toLowerCase().includes(search) ||
      ws.industry.toLowerCase().includes(search)
    );
  });

  tbody.innerHTML = filtered
    .map(function (ws) {
      const nextLabel = ws.status === "active" ? "Suspend" : "Activate";
      return (
        "<tr>" +
          "<td><strong>" + ws.name + "</strong></td>" +
          "<td>" + ws.industry + "</td>" +
          "<td>" + ws.contact + "</td>" +
          "<td>" + ws.assessments + "</td>" +
          '<td><span class="badge badge-' + ws.status + '">' + ws.status.toUpperCase() + "</span></td>" +
          '<td><button type="button" class="btn btn-sm" data-toggle-ws="' + ws.id + '">' + nextLabel + "</button></td>" +
        "</tr>"
      );
    })
    .join("");

  tbody.querySelectorAll("[data-toggle-ws]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = this.getAttribute("data-toggle-ws");
      const target = MOCK_WORKSPACES.find(function (w) { return w.id === id; });
      if (target) {
        target.status = target.status === "active" ? "suspended" : "active";
        renderWorkspaces();
        appendAuditEntry("WORKSPACE_STATUS", "Set " + target.name + " to " + target.status);
        showBanner("Updated status for " + target.name + " to " + target.status + ".");
      }
    });
  });
}


function renderAdvisors() {
  const tbody = document.getElementById("advisors-tbody");
  if (!tbody) return;

  tbody.innerHTML = MOCK_ADVISORS.map(function (adv, index) {
    let actionButtons = "";

    if (adv.status === "pending") {
      actionButtons = `
        <button class="btn btn-sm" data-approve="${index}">Approve</button>
        <button class="btn btn-sm" data-reject="${index}">Reject</button>
      `;
    } else {
      actionButtons = `<span class="small muted">No action required</span>`;
    }

    return `
      <tr>
        <td><strong>${adv.name}</strong></td>
        <td>${adv.spec}</td>
        <td>${adv.exp}</td>
        <td>${adv.consultations}</td>
        <td><span class="badge badge-${adv.status}">${adv.status.toUpperCase()}</span></td>
        <td>${actionButtons}</td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll("[data-approve]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const index = Number(this.dataset.approve);
      MOCK_ADVISORS[index].status = "active";
      renderAdvisors();
      showBanner("Consultant approved successfully.");
    });
  });

  tbody.querySelectorAll("[data-reject]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const index = Number(this.dataset.reject);
      MOCK_ADVISORS[index].status = "rejected";
      renderAdvisors();
      showBanner("Consultant application rejected.");
    });
  });
}


function renderAuditLogs() {
  const tbody = document.getElementById("audit-tbody");
  if (!tbody) return;

  tbody.innerHTML = MOCK_AUDIT_LOGS.map(function (log) {
    return (
      "<tr>" +
        "<td><strong>" + log.id + "</strong></td>" +
        "<td>" + log.time + "</td>" +
        "<td>" + log.actor + "</td>" +
        "<td>" + log.action + "</td>" +
        "<td>" + log.details + "</td>" +
      "</tr>"
    );
  }).join("");
}

function resetCmsForm() {
  const form = document.getElementById("cms-entry-form");
  if (!form) return;
  form.reset();
  document.getElementById("cms-edit-id").value = "";
  document.getElementById("cms-status").value = "published";
  document.getElementById("cms-form-title").textContent = "Add Clause / Regulation Entry";
  document.getElementById("cms-submit-btn").textContent = "Save CMS Entry";
}

function populateCmsForm(entry) {
  document.getElementById("cms-edit-id").value = entry.id;
  document.getElementById("cms-code").value = entry.code;
  document.getElementById("cms-framework").value = entry.framework;
  document.getElementById("cms-version").value = entry.version;
  document.getElementById("cms-status").value = entry.status;
  document.getElementById("cms-title").value = entry.title;
  document.getElementById("cms-sectors").value = entry.sectors;
  document.getElementById("cms-summary").value = entry.summary;
  document.getElementById("cms-form-title").textContent = "Edit Clause: " + entry.code;
  document.getElementById("cms-submit-btn").textContent = "Update CMS Entry";
}

function renderCmsEntries() {
  const tbody = document.getElementById("cms-tbody");
  const search = (document.getElementById("cms-search")?.value || "").toLowerCase().trim();
  const fw = document.getElementById("cms-filter-fw")?.value || "all";
  if (!tbody) return;

  const filtered = MOCK_CMS_ENTRIES.filter(function (item) {
    const matchesFw = fw === "all" || item.framework === fw;
    const matchesText =
      !search ||
      item.code.toLowerCase().includes(search) ||
      item.title.toLowerCase().includes(search) ||
      item.version.toLowerCase().includes(search);
    return matchesFw && matchesText;
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="small muted">No CMS entries match the filter.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map(function (item) {
      return (
        "<tr>" +
          "<td><strong>" + item.code + '</strong><br><span class="small muted">' + item.title + "</span></td>" +
          "<td>" + item.framework + "</td>" +
          "<td>" + item.version + "</td>" +
          '<td><span class="badge badge-' + item.status + '">' + item.status.toUpperCase() + "</span></td>" +
          '<td><div class="action-btns">' +
            '<button type="button" class="btn btn-sm" data-cms-edit="' + item.id + '">Edit</button>' +
            '<button type="button" class="btn btn-sm" data-cms-delete="' + item.id + '">Delete</button>' +
          "</div></td>" +
        "</tr>"
      );
    })
    .join("");

  tbody.querySelectorAll("[data-cms-edit]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = this.getAttribute("data-cms-edit");
      const found = MOCK_CMS_ENTRIES.find(function (x) { return x.id === id; });
      if (found) {
        populateCmsForm(found);
        switchSection("cms");
      }
    });
  });

  tbody.querySelectorAll("[data-cms-delete]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const id = this.getAttribute("data-cms-delete");
      const idx = MOCK_CMS_ENTRIES.findIndex(function (x) { return x.id === id; });
      if (idx !== -1) {
        const removed = MOCK_CMS_ENTRIES.splice(idx, 1)[0];
        if (document.getElementById("cms-edit-id").value === id) {
          resetCmsForm();
        }
        renderCmsEntries();
        appendAuditEntry("CMS_DELETE", "Removed " + removed.code + " (" + removed.framework + ")");
        showBanner("Deleted CMS entry " + removed.code + ".");
      }
    });
  });
}

function switchSection(sectionName) {
  const titles = {
    overview: ["Admin Dashboard", "Monitor platform activity, manage workspaces, and review audit records."],
    cms: ["Regulatory CMS", "Create, update, and publish regulatory clauses and RAG guidance entries."],
    workspaces: ["Workspaces & Users", "Inspect client organisations, assessment counts, and workspace access status."],
    advisors: ["Legal Advisors", "Review independent privacy and regulatory advisors on the platform."],
    "audit-logs": ["Audit Logs", "Chronological trail of administrative actions and system events."]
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
    ["Event ID", "Timestamp", "Actor", "Action", "Details"],
    ...MOCK_AUDIT_LOGS.map(function (l) { return [l.id, l.time, l.actor, l.action, l.details]; })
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
const nameEl = document.getElementById("admin-display-name");
const badgeEl = document.getElementById("admin-role-badge");
if (nameEl) nameEl.textContent = session.name;
if (badgeEl) badgeEl.textContent = String(session.role).toUpperCase();

document.querySelectorAll(".nav-link").forEach(function (btn) {
  btn.addEventListener("click", function () {
    switchSection(this.getAttribute("data-section"));
  });
});

document.getElementById("event-search")?.addEventListener("input", renderEvents);
document.getElementById("event-severity")?.addEventListener("change", renderEvents);
document.getElementById("workspace-search")?.addEventListener("input", renderWorkspaces);

const cmsForm = document.getElementById("cms-entry-form");
if (cmsForm) {
  cmsForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const editId = document.getElementById("cms-edit-id").value.trim();
    const payload = {
      id: editId || "cms-" + Date.now(),
      code: document.getElementById("cms-code").value.trim(),
      framework: document.getElementById("cms-framework").value,
      version: document.getElementById("cms-version").value.trim(),
      status: document.getElementById("cms-status").value,
      title: document.getElementById("cms-title").value.trim(),
      sectors: document.getElementById("cms-sectors").value.trim() || "SaaS",
      summary: document.getElementById("cms-summary").value.trim()
    };

    if (editId) {
      const idx = MOCK_CMS_ENTRIES.findIndex(function (x) { return x.id === editId; });
      if (idx !== -1) {
        MOCK_CMS_ENTRIES[idx] = payload;
      }
      appendAuditEntry("CMS_UPDATE", "Updated " + payload.code + " (" + payload.version + ", " + payload.status + ")");
      showBanner("Updated CMS entry " + payload.code + ".");
    } else {
      MOCK_CMS_ENTRIES.unshift(payload);
      appendAuditEntry("CMS_CREATE", "Created " + payload.code + " (" + payload.framework + " " + payload.version + ")");
      showBanner("Created CMS entry " + payload.code + ".");
    }

    renderCmsEntries();
    resetCmsForm();
  });
}

document.getElementById("cms-reset-btn")?.addEventListener("click", resetCmsForm);
document.getElementById("cms-search")?.addEventListener("input", renderCmsEntries);
document.getElementById("cms-filter-fw")?.addEventListener("change", renderCmsEntries);

document.getElementById("refresh-admin-btn")?.addEventListener("click", function () {
  renderEvents();
  renderCmsEntries();
  renderWorkspaces();
  renderAdvisors();
  renderAuditLogs();
  showBanner("Admin data refreshed.");
});

document.getElementById("export-audit-btn")?.addEventListener("click", exportAuditCsv);

document.getElementById("admin-logout-btn")?.addEventListener("click", function () {
  ["drishti_admin_token", "drishti_admin_role", "drishti_admin_name"].forEach(function (k) {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  window.location.href = "admin-login.html";
});

renderEvents();
renderCmsEntries();
renderWorkspaces();
renderAdvisors();
renderAuditLogs();