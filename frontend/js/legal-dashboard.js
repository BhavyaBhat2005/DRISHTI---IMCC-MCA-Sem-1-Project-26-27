const LEGAL_TOKEN_KEY = "drishti_legal_token";
const ALL_FRAMEWORKS = ["DPDP", "IT Rules", "CERT-In", "MeitY", "Digital India"];

let CACHED_CONSULTATIONS = [];
let CURRENT_PROFILE = {
  full_name: "Legal Advisor",
  bar_id: "",
  specialization: "Data Privacy & Technology Law",
  experience_years: 0,
  consultation_fee: 1599,
  chambers: "DRISHTI Counsel Panel",
  availability: "available",
  frameworks: [...ALL_FRAMEWORKS],
  bio: "Advises organisations on Indian data privacy and cybersecurity compliance."
};

function autoCalculateFee(experienceYears) {
  const years = parseInt(experienceYears) || 0;
  if (years <= 5) return 1599;
  if (years <= 10) return 2599;
  return 4599;
}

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
      "<p><strong>Experience:</strong> " + esc(p.experience_years ?? 0) + " years</p>" +
      "<p><strong>Consultation Fee:</strong> INR " + esc(p.consultation_fee ?? 1599) + "</p>" +
      "<p><strong>Availability:</strong> " + esc(p.availability || "available") + "</p>";
  }

  const nameInput = document.getElementById("prof-name");
  const barInput = document.getElementById("prof-bar-id");
  const specSelect = document.getElementById("prof-specialisation");
  const expInput = document.getElementById("prof-experience");
  const feeDisplay = document.getElementById("prof-fee-display");
  const chambersInput = document.getElementById("prof-chambers");
  const availInput = document.getElementById("prof-availability");
  const bioInput = document.getElementById("prof-bio");

  if (nameInput) nameInput.value = p.full_name || "";
  if (barInput) barInput.value = p.bar_id || "";
  if (specSelect && p.specialization) specSelect.value = p.specialization;
  if (expInput) expInput.value = p.experience_years ?? 0;
  if (feeDisplay) feeDisplay.value = p.consultation_fee ?? autoCalculateFee(p.experience_years);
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
  if (tabName === "profile") loadAdvisorSlots();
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
  setupRescheduleCard(item);
  document.getElementById("memo-status").value = item.status || "requested";
  document.getElementById("memo-date").value = item.scheduled_at ? String(item.scheduled_at).slice(0, 10) : "";
  document.getElementById("memo-slot").value = item.time_slot || "";
  const linkInput = document.getElementById("memo-link");
  if (linkInput) linkInput.value = item.meeting_link || "";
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
          "<td><strong>" + esc(c.workspace) + '</strong><br><span class="small muted">' + esc(c.client_name) + "</span>" +
            '<br><span class="small muted">' + (c.paid_amount > 0 ? "Paid ₹" + c.paid_amount : (c.fee_amount > 0 ? "Plan consult" : "Free")) + "</span></td>" +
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
loadAdvisorSlots();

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
    time_slot: document.getElementById("memo-slot").value.trim() || null,
    meeting_link: (document.getElementById("memo-link")?.value || "").trim() || null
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
  const expVal = parseInt(document.getElementById("prof-experience").value) || 0;
  const payload = {
    full_name: document.getElementById("prof-name").value.trim(),
    bar_id: document.getElementById("prof-bar-id").value.trim(),
    specialization: document.getElementById("prof-specialisation").value,
    experience_years: expVal
  };

  const res = await sendJson("/legal/profile", "PUT", payload, LEGAL_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    localStorage.setItem("drishti_legal_name", payload.full_name);
    showLegalBanner(res.message);
    await loadAdvisorProfile();
  }
});

// Auto-calculate fee when experience years change
document.getElementById("prof-experience")?.addEventListener("input", function (event) {
  const expYears = parseInt(event.target.value) || 0;
  const feeDisplay = document.getElementById("prof-fee-display");
  if (feeDisplay) {
    feeDisplay.value = autoCalculateFee(expYears);
  }
});

// ---- Advisor availability manager ----
const slotPanel = { month: new Date(), slots: [] };

function slotMonthKey() {
  return slotPanel.month.getFullYear() + "-" + String(slotPanel.month.getMonth() + 1).padStart(2, "0");
}
function slotMonthLabel() {
  return slotPanel.month.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}
function fmtSlotDate(iso) {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", weekday: "short" });
}

async function loadAdvisorSlots() {
  const panel = document.getElementById("advisor-slots-panel");
  if (!panel) return;
  const data = await getJson("/legal/advisor-slots?month=" + slotMonthKey(), LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;
  slotPanel.slots = data.slots || [];
  renderAdvisorSlots();
}

function renderAdvisorSlots() {
  const panel = document.getElementById("advisor-slots-panel");
  if (!panel) return;
  let html =
    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
      '<button type="button" class="btn btn-sm" id="slot-month-prev">&larr;</button>' +
      "<strong>" + esc(slotMonthLabel()) + "</strong>" +
      '<button type="button" class="btn btn-sm" id="slot-month-next">&rarr;</button>' +
    "</div>";

  if (!slotPanel.slots.length) {
    html += '<p class="small muted">No slots published this month.</p>';
  } else {
    html += '<div class="table-wrap"><table class="data-table"><thead><tr><th>Date</th><th>Time</th><th>Status</th><th></th></tr></thead><tbody>';
    html += slotPanel.slots.map(function (s) {
      const canDelete = s.status === "available";
      return "<tr>" +
        "<td>" + esc(fmtSlotDate(s.date)) + "</td>" +
        "<td>" + esc(s.label) + "</td>" +
        '<td><span class="badge">' + esc(s.status) + "</span></td>" +
        "<td>" + (canDelete ? '<button type="button" class="btn btn-sm" data-del-slot="' + s.id + '">Remove</button>' : "") + "</td>" +
      "</tr>";
    }).join("");
    html += "</tbody></table></div>";
  }
  panel.innerHTML = html;

  document.getElementById("slot-month-prev")?.addEventListener("click", function () {
    slotPanel.month = new Date(slotPanel.month.getFullYear(), slotPanel.month.getMonth() - 1, 1);
    loadAdvisorSlots();
  });
  document.getElementById("slot-month-next")?.addEventListener("click", function () {
    slotPanel.month = new Date(slotPanel.month.getFullYear(), slotPanel.month.getMonth() + 1, 1);
    loadAdvisorSlots();
  });
  panel.querySelectorAll("[data-del-slot]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const res = await sendJson("/legal/advisor-slots/" + btn.getAttribute("data-del-slot"), "DELETE", null, LEGAL_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showLegalBanner(res.message || "Slot removed.");
        loadAdvisorSlots();
      }
    });
  });
}

document.getElementById("slot-add-btn")?.addEventListener("click", async function () {
  const date = document.getElementById("slot-date").value;
  const start = document.getElementById("slot-start").value;
  const end = document.getElementById("slot-end").value;
  if (!date || !start || !end) {
    showLegalBanner("Please fill in date, start and end time.");
    return;
  }
  const res = await sendJson("/legal/advisor-slots", "POST", { slots: [{ slot_date: date, start_time: start, end_time: end }] }, LEGAL_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    showLegalBanner(res.message);
    loadAdvisorSlots();
  }
});

// ---- Advisor reschedule proposal ----
const resched = { consultId: null, month: new Date(), date: null, slots: [], chosen: null };

function reschedMonthKey() {
  return resched.month.getFullYear() + "-" + String(resched.month.getMonth() + 1).padStart(2, "0");
}
function reschedMonthLabel() {
  return resched.month.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}

async function loadReschedSlots() {
  const picker = document.getElementById("advisor-resched-picker");
  if (!picker) return;
  picker.innerHTML = '<p class="small muted">Loading availability...</p>';
  const data = await getJson("/legal/advisor-slots?month=" + reschedMonthKey(), LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;
  resched.slots = (data.slots || []).filter(function (s) { return s.status === "available"; });
  renderReschedPicker();
}

function renderReschedPicker() {
  const picker = document.getElementById("advisor-resched-picker");
  if (!picker) return;
  const dates = {};
  resched.slots.forEach(function (s) { (dates[s.date] = dates[s.date] || []).push(s); });
  const dateList = Object.keys(dates).sort();
  let html =
    '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
      '<button type="button" class="btn btn-sm" id="resched-month-prev">&larr;</button>' +
      "<strong>" + esc(reschedMonthLabel()) + "</strong>" +
      '<button type="button" class="btn btn-sm" id="resched-month-next">&rarr;</button>' +
    "</div>";

  if (!dateList.length) {
    html += '<p class="small muted">No available slots this month. Publish slots in your profile tab first.</p>';
  } else {
    if (!resched.date || !dates[resched.date]) resched.date = dateList[0];
    html += '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;">' +
      dateList.map(function (d) {
        return '<button type="button" class="btn btn-sm" data-resched-date="' + d + '">' + esc(fmtSlotDate(d)) + "</button>";
      }).join("") + "</div>";
    html += '<div style="display:flex;flex-wrap:wrap;gap:6px;">' +
      (dates[resched.date] || []).map(function (s) {
        const sel = resched.chosen && resched.chosen.id === s.id;
        return '<button type="button" class="btn btn-sm" data-resched-slot="' + s.id + '" style="' +
          (sel ? "background:#1e7a4f;color:#fff;border-color:#1e7a4f;" : "") + '">' + esc(s.label) + "</button>";
      }).join("") + "</div>";
  }
  picker.innerHTML = html;

  document.getElementById("resched-month-prev")?.addEventListener("click", function () {
    resched.month = new Date(resched.month.getFullYear(), resched.month.getMonth() - 1, 1);
    resched.chosen = null;
    loadReschedSlots();
  });
  document.getElementById("resched-month-next")?.addEventListener("click", function () {
    resched.month = new Date(resched.month.getFullYear(), resched.month.getMonth() + 1, 1);
    resched.chosen = null;
    loadReschedSlots();
  });
  picker.querySelectorAll("[data-resched-date]").forEach(function (b) {
    b.addEventListener("click", function () { resched.date = b.getAttribute("data-resched-date"); renderReschedPicker(); });
  });
  picker.querySelectorAll("[data-resched-slot]").forEach(function (b) {
    b.addEventListener("click", function () {
      resched.chosen = { id: parseInt(b.getAttribute("data-resched-slot"), 10) };
      renderReschedPicker();
    });
  });
}

function setupRescheduleCard(item) {
  const card = document.getElementById("reschedule-card");
  if (!card) return;
  const show = item && item.status === "scheduled" && !item.pending_reschedule;
  card.classList.toggle("hidden", !show);
  if (!show) return;
  resched.consultId = item.id;
  resched.month = new Date();
  resched.date = null;
  resched.chosen = null;
  loadReschedSlots();
}

document.getElementById("propose-resched-btn")?.addEventListener("click", async function () {
  if (!resched.consultId) return;
  if (!resched.chosen) {
    showLegalBanner("Please pick a slot first.");
    return;
  }
  const res = await sendJson("/legal/consultations/" + resched.consultId + "/reschedule", "POST", { slot_id: resched.chosen.id }, LEGAL_TOKEN_KEY);
  if (res && !handleUnauthorized(res)) {
    showLegalBanner(res.message || "Reschedule proposed.");
    await loadConsultations();
    switchLegalTab("queue");
  }
});

// ---- Profile / queue wiring ----
document.getElementById("legal-logout-btn")?.addEventListener("click", function () {
  ["drishti_legal_token", "drishti_legal_role", "drishti_legal_name", "drishti_legal_profile"].forEach(function (k) {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  window.location.href = "legal-login.html";
});
