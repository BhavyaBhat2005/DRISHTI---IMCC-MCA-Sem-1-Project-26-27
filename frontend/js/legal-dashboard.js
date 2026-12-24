const LEGAL_TOKEN_KEY = "drishti_legal_token";
const ALL_FRAMEWORKS = ["DPDP", "IT Rules", "CERT-In", "MeitY", "Digital India"];

let CACHED_CONSULTATIONS = [];
let CURRENT_PROFILE = {
  full_name: "Legal Advisor",
  bar_id: "",
  specialization: "Data Privacy & Technology Law",
  consultation_fee: 2500,
  chambers: "DRISHTI Counsel Panel",
  availability: "available",
  frameworks: [...ALL_FRAMEWORKS],
  bio: "Advises organisations on Indian data privacy and cybersecurity compliance."
};

function esc(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getLegalSession() {
  const name =
    localStorage.getItem("drishti_legal_name") ||
    sessionStorage.getItem("drishti_legal_name") ||
    "Legal Advisor";
  const token =
    localStorage.getItem(LEGAL_TOKEN_KEY) ||
    sessionStorage.getItem(LEGAL_TOKEN_KEY) ||
    "";
  return { name, token };
}

function handleUnauthorized(res) {
  if (res && res._unauthorized) {
    alert("Legal portal session expired or missing. Please sign in again.");
    window.location.href = "legal-login.html";
    return true;
  }
  return false;
}

function showLegalBanner(msg) {
  const banner = document.getElementById("legal-banner");
  if (!banner) return;
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function getSelectedFrameworks(groupId) {
  const group = document.getElementById(groupId);
  if (!group) return [];
  return Array.from(group.querySelectorAll(".scope-pill.selected")).map(function (btn) {
    return btn.getAttribute("data-fw");
  });
}

function setSelectedFrameworks(groupId, frameworksValue) {
  const group = document.getElementById(groupId);
  if (!group) return;
  const list = Array.isArray(frameworksValue)
    ? frameworksValue
    : String(frameworksValue || "")
        .split(",")
        .map(function (s) { return s.trim(); })
        .filter(Boolean);

  group.querySelectorAll(".scope-pill").forEach(function (btn) {
    const fw = btn.getAttribute("data-fw");
    btn.classList.toggle("selected", list.includes(fw));
  });
}

function initScopePillGroups() {
  document.querySelectorAll(".scope-pill-group .scope-pill").forEach(function (btn) {
    btn.addEventListener("click", function () {
      this.classList.toggle("selected");
    });
  });
}

function syncCounselLabels() {
  const sidebarName = document.getElementById("sidebar-counsel-name");
  const topbarName = document.getElementById("topbar-counsel-name");
  const kpiFw = document.getElementById("kpi-frameworks");
  if (sidebarName) sidebarName.textContent = CURRENT_PROFILE.full_name;
  if (topbarName) topbarName.textContent = CURRENT_PROFILE.full_name;
  if (kpiFw) kpiFw.textContent = String((CURRENT_PROFILE.frameworks || ALL_FRAMEWORKS).length);
}

function renderAdvisorProfile() {
  const p = CURRENT_PROFILE;
  const summaryCard = document.getElementById("profile-summary-card");
  if (summaryCard) {
    summaryCard.innerHTML =
      "<strong>" + esc(p.full_name) + "</strong>" +
      "<p><strong>Bar / Counsel ID:</strong> " + esc(p.bar_id || "Not set") + "</p>" +
      "<p><strong>Specialisation:</strong> " + esc(p.specialization) + "</p>" +
      "<p><strong>Consultation Fee:</strong> INR " + esc(p.consultation_fee ?? 2500) + "</p>" +
      "<p><strong>Availability:</strong> " + esc(p.availability || "available") + "</p>";
  }

  const nameInput = document.getElementById("prof-name");
  const barInput = document.getElementById("prof-bar-id");
  const specSelect = document.getElementById("prof-specialisation");
  const feeInput = document.getElementById("prof-fee");
  const chambersInput = document.getElementById("prof-chambers");
  const availInput = document.getElementById("prof-availability");
  const bioInput = document.getElementById("prof-bio");

  if (nameInput) nameInput.value = p.full_name || "";
  if (barInput) barInput.value = p.bar_id || "";
  if (specSelect && p.specialization) specSelect.value = p.specialization;
  if (feeInput) feeInput.value = p.consultation_fee ?? 2500;
  if (chambersInput) chambersInput.value = p.chambers || "DRISHTI Counsel Panel";
  if (availInput) availInput.value = p.availability || "available";
  if (bioInput) bioInput.value = p.bio || "";
}

async function loadAdvisorProfile() {
  const data = await getJson("/legal/profile", LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  CURRENT_PROFILE = Object.assign({}, CURRENT_PROFILE, data);
  syncCounselLabels();
  renderAdvisorProfile();
}

function updateLegalKpis() {
  const reqCount = CACHED_CONSULTATIONS.filter(function (c) { return c.status === "requested"; }).length;
  const schedCount = CACHED_CONSULTATIONS.filter(function (c) { return c.status === "scheduled"; }).length;
  const compCount = CACHED_CONSULTATIONS.filter(function (c) { return c.status === "completed"; }).length;

  const elOpen = document.getElementById("kpi-open");
  const elReview = document.getElementById("kpi-review");
  const elCompleted = document.getElementById("kpi-completed");
  if (elOpen) elOpen.textContent = String(reqCount);
  if (elReview) elReview.textContent = String(schedCount);
  if (elCompleted) elCompleted.textContent = String(compCount);
}

function switchLegalTab(tabName) {
  const meta = {
    queue: ["Consultation Queue", "Review incoming compliance questions, confirm meeting slots, and prepare legal memos."],
    "memo-editor": ["Legal Memo & Review", "Inspect the client question and assessment report, then publish legal guidance."],
    completed: ["Completed Memos", "Browse published legal memos and consultation resolutions."],
    profile: ["Advisor Profile", "Manage counsel credentials, specialisation, and consultation fee."]
  };

  document.querySelectorAll(".nav-btn").forEach(function (btn) {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === tabName);
  });

  document.querySelectorAll(".legal-tab").forEach(function (sec) {
    sec.classList.toggle("hidden", sec.id !== "tab-" + tabName);
  });

  const crumb = document.getElementById("legal-crumb");
  const title = document.getElementById("legal-title");
  const subtitle = document.getElementById("legal-subtitle");
  if (crumb) crumb.textContent = meta[tabName]?.[0] || "Legal Portal";
  if (title && meta[tabName]) title.textContent = meta[tabName][0];
  if (subtitle && meta[tabName]) subtitle.textContent = meta[tabName][1];
}

function formatMeetingLabel(c) {
  const datePart = c.scheduled_at
    ? new Date(c.scheduled_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" })
    : "Date TBD";
  const slotPart = c.time_slot ? (" · " + c.time_slot) : "";
  return datePart + slotPart;
}

async function openConsultationInEditor(requestId) {
  const item = CACHED_CONSULTATIONS.find(function (c) { return Number(c.id) === Number(requestId); });
  if (!item) return;

  const box = document.getElementById("selected-request-box");
  const summary = document.getElementById("selected-report-summary");
  const dlBtn = document.getElementById("legal-download-report-btn");
  const findingsList = document.getElementById("selected-findings-list");

  if (box) {
    box.innerHTML =
      "<strong>#" + item.id + " · " + esc(item.workspace) + "</strong>" +
      "<p><strong>Client:</strong> " + esc(item.client_name) + " (" + esc(item.client_email) + ")</p>" +
      "<p><strong>Requested Meeting:</strong> " + esc(formatMeetingLabel(item)) + " (" + esc(item.timezone) + ")</p>" +
      "<p><strong>Question:</strong> " + esc(item.query) + "</p>";
  }
  if (summary) {
    const cov = item.coverage_percent !== null && item.coverage_percent !== undefined
      ? (item.coverage_percent + "% coverage · " + item.overall_status)
      : "No linked report";
    summary.textContent = item.assessment_name + " (" + item.frameworks + ") — " + cov;
  }

  document.getElementById("memo-request-id").value = item.id;
  document.getElementById("memo-status").value = item.status || "requested";
  document.getElementById("memo-date").value = item.scheduled_at ? String(item.scheduled_at).slice(0, 10) : "";
  document.getElementById("memo-slot").value = item.time_slot || "";
  document.getElementById("memo-citations").value = "";
  document.getElementById("memo-body").value = item.advisor_response || "";
  setSelectedFrameworks("memo-fw-group", item.frameworks);

  if (dlBtn) {
    if (item.assessment_id) {
      dlBtn.classList.remove("hidden");
      dlBtn.onclick = function () {
        downloadWithAuth(
          "/assessments/" + item.assessment_id + "/report.pdf",
          "DRISHTI_Assessment_" + item.assessment_id + ".pdf",
          LEGAL_TOKEN_KEY
        );
      };
    } else {
      dlBtn.classList.add("hidden");
      dlBtn.onclick = null;
    }
  }

  if (findingsList) {
    findingsList.innerHTML = item.assessment_id
      ? '<p class="small muted">Loading full assessment report...</p>'
      : '<p class="small muted">No linked assessment report for this consultation.</p>';
  }

  switchLegalTab("memo-editor");

  if (item.assessment_id && findingsList) {
    const reportData = await getJson("/legal/assessments/" + item.assessment_id, LEGAL_TOKEN_KEY);
    if (!reportData || handleUnauthorized(reportData)) return;

    const a = reportData.assessment;
    const findings = reportData.findings || [];
    if (summary && a) {
      summary.textContent =
        a.name + " (" + (a.frameworks || []).join(", ") + ") — " +
        a.coverage_percent + "% coverage | Addressed: " + a.addressed_count +
        ", Partial: " + a.partial_count +
        ", Not Identified: " + a.not_identified_count +
        ", Manual Review: " + a.manual_review_count;
    }

    if (!findings.length) {
      findingsList.innerHTML = '<p class="small muted">No findings recorded for this assessment.</p>';
    } else {
      findingsList.innerHTML = findings.map(function (f) {
        const loc = (f.page_no ? "Page " + f.page_no : "Full doc") + (f.section_no ? " · " + f.section_no : "");
        return (
          '<div class="memo-item">' +
            "<strong>" + esc(f.title || f.category) + "</strong> " +
            '<span class="badge">' + esc(f.status) + "</span>" +
            '<p class="small muted mt-xs">' + esc(loc) + (f.framework_hint ? " · " + esc(f.framework_hint) : "") + "</p>" +
            (f.evidence_text ? '<p class="small mt-xs"><strong>Evidence:</strong> "' + esc(f.evidence_text) + '"</p>' : "") +
            (f.gap_description ? '<p class="small muted mt-xs"><strong>Gap:</strong> ' + esc(f.gap_description) + "</p>" : "") +
          "</div>"
        );
      }).join("");
    }
  }
}

function renderQueue() {
  const tbody = document.getElementById("queue-tbody");
  const search = (document.getElementById("queue-search")?.value || "").toLowerCase().trim();
  const status = document.getElementById("queue-status")?.value || "all";
  if (!tbody) return;

  const filtered = CACHED_CONSULTATIONS.filter(function (c) {
    const matchesStatus = status === "all" || c.status === status;
    const matchesText =
      !search ||
      String(c.id).includes(search) ||
      (c.client_name || "").toLowerCase().includes(search) ||
      (c.workspace || "").toLowerCase().includes(search) ||
      (c.query || "").toLowerCase().includes(search);
    return matchesStatus && matchesText;
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="small muted">No matching consultations in Neon PostgreSQL.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map(function (c) {
      return (
        "<tr>" +
          "<td><strong>#" + c.id + "</strong></td>" +
          "<td><strong>" + esc(c.workspace) + '</strong><br><span class="small muted">' + esc(c.client_name) + "</span></td>" +
          "<td>" + esc(formatMeetingLabel(c)) + '<br><span class="small muted">' + esc(c.timezone) + "</span></td>" +
          "<td>" + esc(c.assessment_name) + '<br><span class="small muted">' + esc(c.frameworks) + "</span></td>" +
          '<td><span class="badge badge-' + esc(c.status) + '">' + esc(c.status).toUpperCase() + "</span></td>" +
          '<td><button type="button" class="btn btn-sm" data-open-lc="' + c.id + '">Review &amp; Schedule</button></td>' +
        "</tr>"
      );
    })
    .join("");

  tbody.querySelectorAll("[data-open-lc]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      openConsultationInEditor(this.getAttribute("data-open-lc"));
    });
  });
}

function renderCompletedMemos() {
  const container = document.getElementById("completed-list");
  if (!container) return;

  const done = CACHED_CONSULTATIONS.filter(function (c) { return c.status === "completed"; });
  if (!done.length) {
    container.innerHTML = '<p class="small muted">No completed memos published yet.</p>';
    return;
  }

  container.innerHTML = done
    .map(function (c) {
      return (
        '<div class="memo-item">' +
          "<strong>#" + c.id + " &mdash; " + esc(c.workspace) + " (" + esc(c.assessment_name) + ")</strong>" +
          '<p class="small muted mt-xs">Client: ' + esc(c.client_name) + " | Frameworks: " + esc(c.frameworks) + "</p>" +
          '<p class="mt-xs">' + esc(c.advisor_response || "No memo text.") + "</p>" +
        "</div>"
      );
    })
    .join("");
}

async function loadConsultations() {
  const data = await getJson("/legal/consultations", LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;

  CACHED_CONSULTATIONS = data.consultations || [];
  updateLegalKpis();
  renderQueue();
  renderCompletedMemos();
}

const session = getLegalSession();
if (!session.token) {
  window.location.href = "legal-login.html";
}

initScopePillGroups();
syncCounselLabels();
loadAdvisorProfile();
loadConsultations();

document.querySelectorAll(".nav-btn").forEach(function (btn) {
  btn.addEventListener("click", function () {
    switchLegalTab(this.getAttribute("data-tab"));
  });
});

document.getElementById("back-to-queue-btn")?.addEventListener("click", function () {
  switchLegalTab("queue");
});

document.getElementById("queue-search")?.addEventListener("input", renderQueue);
document.getElementById("queue-status")?.addEventListener("change", renderQueue);

document.getElementById("legal-refresh-btn")?.addEventListener("click", function () {
  loadAdvisorProfile();
  loadConsultations();
  showLegalBanner("Consultation queue refreshed from Neon PostgreSQL.");
});

document.getElementById("legal-memo-form")?.addEventListener("submit", async function (event) {
  event.preventDefault();
  const id = document.getElementById("memo-request-id").value;
  if (!id) return;

  const citations = document.getElementById("memo-citations").value.trim();
  const body = document.getElementById("memo-body").value.trim();
  const fullMemo = citations ? (body + "\n\nCitations: " + citations) : body;

  const payload = {
    status: document.getElementById("memo-status").value,
    advisor_response: fullMemo,
    scheduled_at: document.getElementById("memo-date").value || null,
    time_slot: document.getElementById("memo-slot").value.trim() || null
  };

  const res = await sendJson("/legal/consultations/" + id, "PATCH", payload, LEGAL_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    showLegalBanner(res.message);
    await loadConsultations();
    switchLegalTab("queue");
  }
});

document.getElementById("advisor-profile-form")?.addEventListener("submit", async function (event) {
  event.preventDefault();
  const feeVal = parseFloat(document.getElementById("prof-fee").value);
  const payload = {
    full_name: document.getElementById("prof-name").value.trim(),
    bar_id: document.getElementById("prof-bar-id").value.trim(),
    specialization: document.getElementById("prof-specialisation").value,
    consultation_fee: isNaN(feeVal) ? 2500 : feeVal
  };

  const res = await sendJson("/legal/profile", "PUT", payload, LEGAL_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    localStorage.setItem("drishti_legal_name", payload.full_name);
    showLegalBanner(res.message);
    await loadAdvisorProfile();
  }
});

document.getElementById("legal-logout-btn")?.addEventListener("click", function () {
  ["drishti_legal_token", "drishti_legal_role", "drishti_legal_name", "drishti_legal_profile"].forEach(function (k) {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  window.location.href = "legal-login.html";
});
