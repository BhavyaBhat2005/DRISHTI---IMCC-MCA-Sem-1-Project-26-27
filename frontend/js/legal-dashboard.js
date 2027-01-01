const LEGAL_TOKEN_KEY = "drishti_legal_token";

let CACHED_CONSULTATIONS = [];
let CURRENT_PROFILE = {
  full_name: "Legal Advisor",
  bar_id: "",
  specialization: "Data Privacy & Technology Law",
  experience_years: 0,
  consultation_fee: 1599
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

function syncCounselLabels() {
  const sidebarName = document.getElementById("sidebar-counsel-name");
  const topbarName = document.getElementById("topbar-counsel-name");
  if (sidebarName) sidebarName.textContent = CURRENT_PROFILE.full_name;
  if (topbarName) topbarName.textContent = CURRENT_PROFILE.full_name;
}

function renderAdvisorProfile() {
  const p = CURRENT_PROFILE;
  const summaryCard = document.getElementById("profile-summary-card");
  if (summaryCard) {
    const fullName = p.full_name || "Legal Advisor";
    const initials = fullName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map(function (part) { return part[0].toUpperCase(); })
      .join("") || "LA";
    const fee = Number(p.consultation_fee ?? autoCalculateFee(p.experience_years ?? 0));
    const formattedFee = "₹" + (Number.isFinite(fee) ? fee.toLocaleString("en-IN") : "1,599");

    summaryCard.innerHTML =
      '<div class="counsel-profile-header">' +
        '<div class="counsel-avatar">' + esc(initials) + '</div>' +
        '<div class="counsel-identity">' +
          '<strong>' + esc(fullName) + '</strong>' +
          '<span class="counsel-role-pill">Verified Legal Advisor</span>' +
        '</div>' +
      '</div>' +
      '<div class="counsel-meta-grid">' +
        '<div class="counsel-meta-item">' +
          '<span class="counsel-meta-label">Bar / Counsel ID</span>' +
          '<span class="counsel-meta-value">' + esc(p.bar_id || "Not set") + '</span>' +
        '</div>' +
        '<div class="counsel-meta-item">' +
          '<span class="counsel-meta-label">Experience</span>' +
          '<span class="counsel-meta-value">' + esc(p.experience_years ?? 0) + ' years</span>' +
        '</div>' +
        '<div class="counsel-meta-item counsel-meta-wide">' +
          '<span class="counsel-meta-label">Specialisation</span>' +
          '<span class="counsel-meta-value">' + esc(p.specialization || "Not set") + '</span>' +
        '</div>' +
        '<div class="counsel-meta-item counsel-meta-wide">' +
          '<span class="counsel-meta-label">Consultation Fee</span>' +
          '<span class="counsel-meta-value counsel-fee-value">' + esc(formattedFee) + '</span>' +
        '</div>' +
      '</div>';
  }

  const nameInput = document.getElementById("prof-name");
  const barInput = document.getElementById("prof-bar-id");
  const specSelect = document.getElementById("prof-specialisation");
  const expInput = document.getElementById("prof-experience");
  const feeDisplay = document.getElementById("prof-fee-display");

  if (nameInput) nameInput.value = p.full_name || "";
  if (barInput) barInput.value = p.bar_id || "";
  if (specSelect && p.specialization) specSelect.value = p.specialization;
  if (expInput) expInput.value = p.experience_years ?? 0;
  if (feeDisplay) feeDisplay.value = p.consultation_fee ?? autoCalculateFee(p.experience_years);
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
  const linkInput = document.getElementById("memo-link");
  if (linkInput) linkInput.value = item.meeting_link || "";
  const citationsInput = document.getElementById("memo-citations");
  if (citationsInput) citationsInput.value = item.citations || "";
  document.getElementById("memo-body").value = item.advisor_response || "";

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
          '<p class="mt-xs" style="white-space:pre-line;">' + esc(c.advisor_response || "No memo text.") + "</p>" +
          (c.citations ? '<p class="small muted mt-xs"><strong>Citations:</strong> ' + esc(c.citations) + "</p>" : "") +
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

  const citations = (document.getElementById("memo-citations")?.value || "").trim();
  const body = document.getElementById("memo-body").value.trim();

  const payload = {
    status: document.getElementById("memo-status").value,
    advisor_response: body,
    citations: citations,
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

// ---- Real-time multi-slot advisor availability manager ----
const SLOT_TZ = "Asia/Kolkata";
const slotPanel = {
  month: new Date(),
  slots: [],
  filter: "upcoming", // upcoming | available | booked | all
  selectedDates: new Set(),
  selectedTimes: new Set(), // "HH:MM"
  duration: 30,
  clockTimer: null,
  refreshTimer: null,
  // cache of slots across months for quick duplicate/booked detection on selected date
  knownByDate: {}
};

function istNow() {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: SLOT_TZ,
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false
  }).formatToParts(new Date());
  const map = {};
  parts.forEach(function (p) { map[p.type] = p.value; });
  const h = map.hour === "24" ? "00" : map.hour;
  return {
    dateStr: map.year + "-" + map.month + "-" + map.day,
    timeStr: h + ":" + map.minute,
    minutes: parseInt(h, 10) * 60 + parseInt(map.minute, 10),
    label: new Date().toLocaleString("en-IN", {
      timeZone: SLOT_TZ,
      weekday: "short", day: "2-digit", month: "short",
      hour: "2-digit", minute: "2-digit", hour12: true
    }) + " IST"
  };
}

function addDaysIso(iso, days) {
  const parts = iso.split("-").map(Number);
  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + days));
  return d.toISOString().slice(0, 10);
}

function isoDayOfWeek(iso) {
  const parts = iso.split("-").map(Number);
  return new Date(Date.UTC(parts[0], parts[1] - 1, parts[2])).getUTCDay(); // 0=Sun..6=Sat
}

function hhmmFromMins(mins) {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
}

function labelFromHhmm(hhmm) {
  const parts = hhmm.split(":").map(Number);
  const h = parts[0];
  const m = parts[1];
  const suffix = h < 12 ? "AM" : "PM";
  const h12 = h % 12 || 12;
  return h12 + ":" + String(m).padStart(2, "0") + " " + suffix;
}

function isTimePastOnDate(iso, hhmm) {
  const now = istNow();
  if (iso < now.dateStr) return true;
  if (iso > now.dateStr) return false;
  const parts = hhmm.split(":").map(Number);
  return (parts[0] * 60 + parts[1]) <= now.minutes;
}

function slotMonthKey() {
  return slotPanel.month.getFullYear() + "-" + String(slotPanel.month.getMonth() + 1).padStart(2, "0");
}
function slotMonthLabel() {
  return slotPanel.month.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}
function fmtSlotDate(iso) {
  const now = istNow();
  const d = new Date(iso + "T00:00:00");
  const base = d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", weekday: "short" });
  if (iso === now.dateStr) return "Today · " + base;
  if (iso === addDaysIso(now.dateStr, 1)) return "Tomorrow · " + base;
  return base;
}
function fmtShortDate(iso) {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

function updateLiveClock() {
  const el = document.getElementById("slot-live-clock-text");
  const now = istNow();
  if (el) el.textContent = "Live · " + now.label;
  // Keep date inputs min locked to today in real time
  ["slot-date", "slot-range-from", "slot-range-to"].forEach(function (id) {
    const inp = document.getElementById(id);
    if (inp) inp.min = now.dateStr;
  });
}

function buildTimeOptions(durationMins) {
  // 09:00 through 20:30 start times
  const list = [];
  for (let m = 9 * 60; m + durationMins <= 21 * 60; m += durationMins) {
    list.push({ start: hhmmFromMins(m), end: hhmmFromMins(m + durationMins), startMins: m });
  }
  return list;
}

function getPublishablePairs() {
  const dates = Array.from(slotPanel.selectedDates).sort();
  const times = Array.from(slotPanel.selectedTimes).sort();
  const pairs = [];
  dates.forEach(function (d) {
    times.forEach(function (t) {
      if (isTimePastOnDate(d, t)) return;
      const parts = t.split(":").map(Number);
      const endMins = parts[0] * 60 + parts[1] + slotPanel.duration;
      if (endMins > 24 * 60) return;
      const existing = (slotPanel.knownByDate[d] || []).find(function (s) { return s.start_time === t; });
      if (existing) return;
      pairs.push({ slot_date: d, start_time: t, end_time: hhmmFromMins(endMins) });
    });
  });
  return pairs;
}

function renderDateStrip() {
  const strip = document.getElementById("slot-date-strip");
  if (!strip) return;
  const now = istNow();
  const pills = [];
  for (let i = 0; i < 14; i++) {
    const iso = addDaysIso(now.dateStr, i);
    const d = new Date(iso + "T00:00:00");
    const dayLbl = i === 0 ? "Today" : (i === 1 ? "Tmrw" : d.toLocaleDateString("en-IN", { weekday: "short" }));
    const numLbl = d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
    const sel = slotPanel.selectedDates.has(iso);
    pills.push(
      '<button type="button" class="date-pill' + (sel ? " selected" : "") + '" data-pick-date="' + iso + '">' +
        '<span class="dp-day">' + esc(dayLbl) + "</span>" +
        '<span class="dp-num">' + esc(numLbl) + "</span>" +
      "</button>"
    );
  }
  strip.innerHTML = pills.join("");
  strip.querySelectorAll("[data-pick-date]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const iso = btn.getAttribute("data-pick-date");
      if (slotPanel.selectedDates.has(iso)) slotPanel.selectedDates.delete(iso);
      else slotPanel.selectedDates.add(iso);
      renderSlotBuilder();
    });
  });

  // Render tags for any extra selected dates beyond the 14-day strip
  const bar = document.getElementById("slot-selected-dates-bar");
  if (bar) {
    const sorted = Array.from(slotPanel.selectedDates).sort();
    if (!sorted.length) {
      bar.innerHTML = '<span class="small muted">No dates selected yet.</span>';
    } else {
      bar.innerHTML = '<span class="small muted">' + sorted.length + ' date(s):</span>' +
        sorted.map(function (iso) {
          return '<span class="date-tag">' + esc(fmtShortDate(iso)) +
            '<button type="button" data-unpick-date="' + iso + '" title="Remove date">&times;</button></span>';
        }).join("");
      bar.querySelectorAll("[data-unpick-date]").forEach(function (b) {
        b.addEventListener("click", function () {
          slotPanel.selectedDates.delete(b.getAttribute("data-unpick-date"));
          renderSlotBuilder();
        });
      });
    }
  }
}

function renderTimeGrid() {
  const grid = document.getElementById("slot-time-grid");
  if (!grid) return;
  const options = buildTimeOptions(slotPanel.duration);
  const selDates = Array.from(slotPanel.selectedDates).sort();
  const singleDate = selDates.length === 1 ? selDates[0] : null;
  const onlyPastIfAllDates = function (start) {
    if (!selDates.length) return false;
    return selDates.every(function (d) { return isTimePastOnDate(d, start); });
  };

  grid.innerHTML = options.map(function (opt) {
    const allPast = onlyPastIfAllDates(opt.start);
    const existing = singleDate
      ? (slotPanel.knownByDate[singleDate] || []).find(function (s) { return s.start_time === opt.start; })
      : null;
    const isBooked = existing && existing.status !== "available";
    const isPublished = existing && existing.status === "available";
    const isSelected = slotPanel.selectedTimes.has(opt.start) && !allPast && !existing;
    let cls = "time-chip";
    let sub = "";
    let disabled = false;
    if (allPast) {
      disabled = true;
      sub = "<small>Passed</small>";
    } else if (isBooked) {
      cls += " is-booked";
      disabled = true;
      sub = "<small>" + esc(existing.status) + "</small>";
    } else if (isPublished) {
      cls += " is-existing";
      disabled = true;
      sub = "<small>Published</small>";
    } else if (isSelected) {
      cls += " selected";
      sub = "<small>to " + esc(labelFromHhmm(opt.end)) + "</small>";
    } else {
      sub = "<small>" + slotPanel.duration + " min</small>";
    }
    return '<button type="button" class="' + cls + '" data-pick-time="' + opt.start + '"' +
      (disabled ? " disabled" : "") + ">" + esc(labelFromHhmm(opt.start)) + sub + "</button>";
  }).join("");

  grid.querySelectorAll("[data-pick-time]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const t = btn.getAttribute("data-pick-time");
      if (slotPanel.selectedTimes.has(t)) slotPanel.selectedTimes.delete(t);
      else slotPanel.selectedTimes.add(t);
      renderSlotBuilder();
    });
  });
}

function updatePublishBar() {
  const btn = document.getElementById("slot-publish-btn");
  const summary = document.getElementById("slot-selection-summary");
  const pairs = getPublishablePairs();
  if (btn) {
    btn.disabled = pairs.length === 0;
    btn.textContent = "Publish " + pairs.length + " slot" + (pairs.length === 1 ? "" : "s");
  }
  if (summary) {
    if (!slotPanel.selectedDates.size && !slotPanel.selectedTimes.size) {
      summary.textContent = "Select at least one date and one time slot.";
    } else if (!slotPanel.selectedDates.size) {
      summary.textContent = "Now select one or more dates above.";
    } else if (!slotPanel.selectedTimes.size) {
      summary.textContent = "Now click one or more time slots (or use a quick-select preset).";
    } else if (pairs.length === 0) {
      summary.textContent = "All selected combinations are already published or in the past.";
    } else {
      summary.textContent = "Ready to publish " + pairs.length + " new slot(s) across " +
        slotPanel.selectedDates.size + " date(s) (" + slotPanel.duration + " min each).";
    }
  }
}

function renderSlotBuilder() {
  updateLiveClock();
  renderDateStrip();
  renderTimeGrid();
  updatePublishBar();
}

function applyDatePreset(preset) {
  const now = istNow();
  if (preset === "clear") {
    slotPanel.selectedDates.clear();
  } else if (preset === "today") {
    slotPanel.selectedDates.add(now.dateStr);
  } else if (preset === "tomorrow") {
    slotPanel.selectedDates.add(addDaysIso(now.dateStr, 1));
  } else if (preset === "next3") {
    for (let i = 0; i < 3; i++) slotPanel.selectedDates.add(addDaysIso(now.dateStr, i));
  } else if (preset === "weekdays5") {
    let added = 0;
    for (let i = 0; i < 14 && added < 5; i++) {
      const iso = addDaysIso(now.dateStr, i);
      const dow = isoDayOfWeek(iso);
      if (dow >= 1 && dow <= 5) {
        slotPanel.selectedDates.add(iso);
        added++;
      }
    }
  }
  renderSlotBuilder();
}

function applyTimePreset(preset) {
  const options = buildTimeOptions(slotPanel.duration);
  if (preset === "clear") {
    slotPanel.selectedTimes.clear();
    renderSlotBuilder();
    return;
  }
  const ranges = {
    morning: [9 * 60, 12 * 60],
    afternoon: [12 * 60, 17 * 60],
    evening: [17 * 60, 20 * 60],
    fullday: [10 * 60, 18 * 60]
  };
  const r = ranges[preset];
  if (!r) return;
  options.forEach(function (opt) {
    if (opt.startMins >= r[0] && opt.startMins < r[1]) {
      slotPanel.selectedTimes.add(opt.start);
    }
  });
  renderSlotBuilder();
}

function initSlotBuilderControls() {
  const now = istNow();
  const fromEl = document.getElementById("slot-range-from");
  const toEl = document.getElementById("slot-range-to");
  const singleDateEl = document.getElementById("slot-date");
  if (fromEl && !fromEl.value) fromEl.value = now.dateStr;
  if (toEl && !toEl.value) toEl.value = addDaysIso(now.dateStr, 4);
  if (singleDateEl && !singleDateEl.value) singleDateEl.value = now.dateStr;

  // Default to Today selected so advisor immediately sees real-time disabled past slots
  if (slotPanel.selectedDates.size === 0) {
    slotPanel.selectedDates.add(now.dateStr);
  }

  document.querySelectorAll("[data-date-preset]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyDatePreset(btn.getAttribute("data-date-preset"));
    });
  });

  document.querySelectorAll("[data-duration]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const next = parseInt(btn.getAttribute("data-duration"), 10);
      if (!next || next === slotPanel.duration) return;
      slotPanel.duration = next;
      slotPanel.selectedTimes.clear();
      document.querySelectorAll("[data-duration]").forEach(function (b) {
        b.classList.toggle("active", b === btn);
      });
      renderSlotBuilder();
    });
  });

  document.querySelectorAll("[data-time-preset]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyTimePreset(btn.getAttribute("data-time-preset"));
    });
  });

  document.getElementById("slot-range-add-btn")?.addEventListener("click", function () {
    const f = document.getElementById("slot-range-from")?.value;
    const t = document.getElementById("slot-range-to")?.value;
    const skipWknd = !!document.getElementById("slot-skip-weekends")?.checked;
    if (!f || !t || t < f) {
      showLegalBanner("Please choose a valid From / To date range.");
      return;
    }
    const todayStr = istNow().dateStr;
    let cur = f < todayStr ? todayStr : f;
    let guard = 0;
    while (cur <= t && guard < 62) {
      const dow = isoDayOfWeek(cur);
      if (!skipWknd || (dow >= 1 && dow <= 5)) {
        slotPanel.selectedDates.add(cur);
      }
      cur = addDaysIso(cur, 1);
      guard++;
    }
    renderSlotBuilder();
  });

  document.getElementById("slot-publish-btn")?.addEventListener("click", async function () {
    const pairs = getPublishablePairs();
    if (!pairs.length) return;
    const btn = this;
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Publishing...";
    try {
      const res = await sendJson(
        "/legal/advisor-slots",
        "POST",
        { slots: pairs, timezone: SLOT_TZ },
        LEGAL_TOKEN_KEY
      );
      if (res && !handleUnauthorized(res)) {
        const msg = res.message || "Slots published successfully!";
        showLegalBanner(msg);
        showLegalPopup(msg);
        slotPanel.selectedTimes.clear();
        await loadAdvisorSlots();
      }
    } finally {
      btn.textContent = oldText;
      renderSlotBuilder();
    }
  });

  // Live clock + real-time past-slot auto-update every 30s
  if (!slotPanel.clockTimer) {
    slotPanel.clockTimer = setInterval(function () {
      updateLiveClock();
      if (!document.getElementById("tab-profile")?.classList.contains("hidden")) {
        renderTimeGrid();
        updatePublishBar();
        renderAdvisorSlots();
      }
    }, 30000);
  }
  // Auto-refresh DB state every 60s when viewing Profile tab
  if (!slotPanel.refreshTimer) {
    slotPanel.refreshTimer = setInterval(function () {
      if (!document.getElementById("tab-profile")?.classList.contains("hidden")) {
        loadAdvisorSlots();
      }
    }, 60000);
  }

  renderSlotBuilder();
}

async function loadAdvisorSlots() {
  const panel = document.getElementById("advisor-slots-panel");
  if (!panel) return;
  const data = await getJson("/legal/advisor-slots?month=" + slotMonthKey() + "&tz=" + encodeURIComponent(SLOT_TZ), LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;
  slotPanel.slots = data.slots || [];
  // Update cache for duplicate detection on dates in this month
  const prefix = slotMonthKey();
  Object.keys(slotPanel.knownByDate).forEach(function (d) {
    if (d.startsWith(prefix)) delete slotPanel.knownByDate[d];
  });
  slotPanel.slots.forEach(function (s) {
    (slotPanel.knownByDate[s.date] = slotPanel.knownByDate[s.date] || []).push(s);
  });
  renderSlotBuilder();
  renderAdvisorSlots();
}

function renderAdvisorSlots() {
  const panel = document.getElementById("advisor-slots-panel");
  if (!panel) return;

  const visibleSlots = slotPanel.slots.map(function (s) {
    const past = isTimePastOnDate(s.date, s.start_time);
    return Object.assign({}, s, { _isPast: past });
  }).filter(function (s) {
    if (slotPanel.filter === "upcoming") return !s._isPast;
    if (slotPanel.filter === "available") return s.status === "available" && !s._isPast;
    if (slotPanel.filter === "booked") return s.status === "booked" || s.status === "held";
    return true;
  });

  const byDate = {};
  visibleSlots.forEach(function (s) {
    (byDate[s.date] = byDate[s.date] || []).push(s);
  });
  const dateList = Object.keys(byDate).sort();

  const filterBtn = function (key, label) {
    return '<button type="button" class="preset-btn' + (slotPanel.filter === key ? " active" : "") + '" data-slot-filter="' + key + '">' + esc(label) + "</button>";
  };

  let html =
    '<div class="slots-toolbar">' +
      '<div class="slots-month-nav">' +
        '<button type="button" class="btn btn-sm" id="slot-month-prev">&larr;</button>' +
        "<strong>" + esc(slotMonthLabel()) + "</strong>" +
        '<button type="button" class="btn btn-sm" id="slot-month-next">&rarr;</button>' +
      "</div>" +
      '<div class="slot-presets">' +
        filterBtn("upcoming", "Upcoming") +
        filterBtn("available", "Available") +
        filterBtn("booked", "Booked / Held") +
        filterBtn("all", "All") +
      "</div>" +
    "</div>" +
    '<div class="slots-legend">' +
      '<span><i class="legend-dot" style="background:#b7dec6;"></i>Available (click × to remove)</span>' +
      '<span><i class="legend-dot" style="background:#edd7a3;"></i>Held (awaiting payment)</span>' +
      '<span><i class="legend-dot" style="background:#c9d7ea;"></i>Booked</span>' +
      '<span><i class="legend-dot" style="background:#dde2ea;"></i>Past</span>' +
    "</div>";

  if (!dateList.length) {
    html += '<p class="small muted">No matching slots for this month.</p>';
  } else {
    html += dateList.map(function (iso) {
      const daySlots = byDate[iso];
      const freeIds = daySlots
        .filter(function (s) { return s.status === "available" && !s._isPast; })
        .map(function (s) { return s.id; });
      const chips = daySlots.map(function (s) {
        const cls = s._isPast && s.status === "available" ? "past" : s.status;
        const canDel = s.status === "available";
        const timeTxt = s.label + (s.end_label ? "–" + s.end_label : "");
        return '<span class="slot-status-chip ' + esc(cls) + '">' +
          esc(timeTxt) +
          (s.status === "held" ? " <small>(held)</small>" : (s.status === "booked" ? " <small>(booked)</small>" : "")) +
          (canDel ? '<button type="button" class="chip-x" data-del-slot="' + s.id + '" title="Remove slot">&times;</button>' : "") +
        "</span>";
      }).join("");
      return '<div class="day-group">' +
        '<div class="day-group-head">' +
          "<strong>" + esc(fmtSlotDate(iso)) + ' <span class="small muted">(' + daySlots.length + ")</span></strong>" +
          (freeIds.length > 1
            ? '<button type="button" class="preset-btn" data-clear-day="' + freeIds.join(",") + '">Clear ' + freeIds.length + " free</button>"
            : "") +
        "</div>" +
        '<div class="day-chips">' + chips + "</div>" +
      "</div>";
    }).join("");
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
  panel.querySelectorAll("[data-slot-filter]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      slotPanel.filter = btn.getAttribute("data-slot-filter");
      renderAdvisorSlots();
    });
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
  panel.querySelectorAll("[data-clear-day]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      const ids = btn.getAttribute("data-clear-day").split(",").map(Number).filter(Boolean);
      if (!ids.length) return;
      if (!confirm("Remove all " + ids.length + " free upcoming slot(s) on this day?")) return;
      const res = await sendJson("/legal/advisor-slots/delete-bulk", "POST", { slot_ids: ids }, LEGAL_TOKEN_KEY);
      if (res && !handleUnauthorized(res)) {
        showLegalBanner(res.message || "Slots removed.");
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
  const res = await sendJson(
    "/legal/advisor-slots",
    "POST",
    { slots: [{ slot_date: date, start_time: start, end_time: end }], timezone: SLOT_TZ },
    LEGAL_TOKEN_KEY
  );
  if (res && !handleUnauthorized(res)) {
    showLegalBanner(res.message);
    loadAdvisorSlots();
  }
});

initSlotBuilderControls();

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
  const data = await getJson("/legal/advisor-slots?month=" + reschedMonthKey() + "&tz=" + encodeURIComponent(SLOT_TZ), LEGAL_TOKEN_KEY);
  if (!data || handleUnauthorized(data)) return;
  resched.slots = (data.slots || []).filter(function (s) {
    return s.status === "available" && !isTimePastOnDate(s.date, s.start_time);
  });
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

function showLegalPopup(message) {
  let toast = document.getElementById("legal-toast-popup");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "legal-toast-popup";
    toast.className = "legal-toast-popup";
    document.body.appendChild(toast);
  }
  toast.innerHTML = '<span class="legal-toast-icon">✓</span><span>' + esc(message) + '</span>';
  toast.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(function () {
    toast.classList.remove("show");
  }, 3500);
}

document.getElementById("memo-pdf-file")?.addEventListener("change", function () {
  const file = this.files && this.files[0];
  const statusEl = document.getElementById("memo-pdf-status");
  const bodyEl = document.getElementById("memo-body");
  if (file) {
    if (statusEl) statusEl.textContent = "Selected: " + file.name + " (" + (file.size / 1024).toFixed(1) + " KB)";
    if (bodyEl && !bodyEl.value.trim()) {
      bodyEl.value = "Legal memo attached: " + file.name;
    }
  } else if (statusEl) {
    statusEl.textContent = "Attach a signed PDF memo if available.";
  }
});
