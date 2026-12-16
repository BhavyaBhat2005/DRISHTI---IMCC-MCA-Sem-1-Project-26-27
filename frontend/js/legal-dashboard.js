const LEGAL_API_URL = "http://127.0.0.1:8000";
const ALL_FRAMEWORKS = ["DPDP", "IT Rules", "CERT-In", "MeitY", "Digital India"];

const MOCK_CONSULTATIONS = [
  {
    id: "LC-2026-011",
    client: "Ananya Sharma",
    workspace: "Northstar Technologies",
    frameworks: "DPDP, IT Rules",
    reportId: "DR-2026-024",
    status: "open",
    question: "How should we update our consent notice and deletion request workflow before rolling out analytics SDK v4?",
    reportSummary: "74% overall coverage. Consent withdrawal mechanism marked Partially Addressed; erasure SLA requires manual legal verification.",
    citations: "DPDP Act Sec. 6(1), Sec. 8(7)",
    memo: ""
  },
  {
    id: "LC-2026-012",
    client: "Siddharth Verma",
    workspace: "FinBridge Ledger",
    frameworks: "CERT-In, MeitY",
    reportId: "DR-2026-022",
    status: "in_review",
    question: "Do our incident escalation timelines and log retention clauses satisfy CERT-In directions for SaaS/FinTech?",
    reportSummary: "61% overall coverage. Incident reporting reference marked Not Identified; audit log retention window Partial.",
    citations: "CERT-In Directions (70B)",
    memo: "Initial review started: verify 6-hour incident reporting reference and 180-day log retention alignment."
  },
  {
    id: "LC-2026-008",
    client: "Dr. R. Kulkarni",
    workspace: "Veridian Health Systems",
    frameworks: "DPDP, Digital India",
    reportId: "DR-2026-019",
    status: "completed",
    question: "Can we share anonymised diagnostic metrics with research partners without fresh consent?",
    reportSummary: "82% overall coverage. Cross-border transfer and de-identification clauses Addressed with minor note.",
    citations: "DPDP Act Sec. 3(c), Sec. 17",
    memo: "Ensure datasets meet strict de-identification standards so personal data identifiers cannot be re-associated, and document governance controls."
  }
];

function getLegalSession() {
  const name =
    localStorage.getItem("drishti_legal_name") ||
    sessionStorage.getItem("drishti_legal_name") ||
    "Adv. Meera Iyer";
  const token =
    localStorage.getItem("drishti_legal_token") ||
    sessionStorage.getItem("drishti_legal_token") ||
    "";
  return { name, token };
}

function getAdvisorProfile() {
  const saved = localStorage.getItem("drishti_legal_profile") || sessionStorage.getItem("drishti_legal_profile");
  if (saved) {
    try {
      return JSON.parse(saved);
    } catch (e) {
      // fall through to default
    }
  }
  return {
    full_name: getLegalSession().name,
    bar_id: "MAH/1248/2016",
    specialisation: "Data Privacy & Technology Law",
    chambers: "Iyer & Associates Privacy Chambers",
    availability: "available",
    frameworks: [...ALL_FRAMEWORKS],
    bio: "Advises technology and regulated enterprises on data governance, privacy notices, incident response readiness, and product compliance."
  };
}

function saveAdvisorProfile(profile) {
  const raw = JSON.stringify(profile);
  localStorage.setItem("drishti_legal_profile", raw);
  localStorage.setItem("drishti_legal_name", profile.full_name);
}

function syncCounselLabels() {
  const profile = getAdvisorProfile();
  const sidebarName = document.getElementById("sidebar-counsel-name");
  const topbarName = document.getElementById("topbar-counsel-name");
  const kpiFw = document.getElementById("kpi-frameworks");
  if (sidebarName) sidebarName.textContent = profile.full_name;
  if (topbarName) topbarName.textContent = profile.full_name;
  if (kpiFw) {
    const count = Array.isArray(profile.frameworks) ? profile.frameworks.length : ALL_FRAMEWORKS.length;
    kpiFw.textContent = String(count);
  }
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

function renderAdvisorProfile() {
  const profile = getAdvisorProfile();
  const fwList = Array.isArray(profile.frameworks) ? profile.frameworks : ALL_FRAMEWORKS;
  const summaryCard = document.getElementById("profile-summary-card");
  if (summaryCard) {
    summaryCard.innerHTML =
      "<strong>" + profile.full_name + "</strong>" +
      "<p><strong>Bar / Counsel ID:</strong> " + profile.bar_id + "</p>" +
      "<p><strong>Field of Specialisation:</strong> " + (profile.specialisation || "Data Privacy & Technology Law") + "</p>" +
      "<p><strong>Chambers / Practice:</strong> " + profile.chambers + "</p>" +
      "<p><strong>Availability:</strong> " + profile.availability + "</p>" +
      "<p><strong>Regulatory Frameworks:</strong> " + (fwList.length ? fwList.join(", ") : "None selected") + "</p>" +
      "<p><strong>Bio:</strong> " + profile.bio + "</p>";
  }

  const nameInput = document.getElementById("prof-name");
  const barInput = document.getElementById("prof-bar-id");
  const specSelect = document.getElementById("prof-specialisation");
  const chambersInput = document.getElementById("prof-chambers");
  const availInput = document.getElementById("prof-availability");
  const bioInput = document.getElementById("prof-bio");

  if (nameInput) nameInput.value = profile.full_name;
  if (barInput) barInput.value = profile.bar_id;
  if (specSelect) specSelect.value = profile.specialisation || "Data Privacy & Technology Law";
  if (chambersInput) chambersInput.value = profile.chambers;
  if (availInput) availInput.value = profile.availability;
  if (bioInput) bioInput.value = profile.bio;
  setSelectedFrameworks("prof-fw-group", fwList);
}

function showLegalBanner(msg) {
  const banner = document.getElementById("legal-banner");
  if (!banner) return;
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function updateLegalKpis() {
  const openCount = MOCK_CONSULTATIONS.filter(function (c) { return c.status === "open"; }).length;
  const reviewCount = MOCK_CONSULTATIONS.filter(function (c) { return c.status === "in_review"; }).length;
  const completedCount = MOCK_CONSULTATIONS.filter(function (c) { return c.status === "completed"; }).length;

  const elOpen = document.getElementById("kpi-open");
  const elReview = document.getElementById("kpi-review");
  const elCompleted = document.getElementById("kpi-completed");
  if (elOpen) elOpen.textContent = String(openCount);
  if (elReview) elReview.textContent = String(reviewCount);
  if (elCompleted) elCompleted.textContent = String(completedCount);
}

function switchLegalTab(tabName) {
  const meta = {
    queue: ["Consultation Queue", "Review incoming compliance questions, inspect linked reports, and prepare legal memos."],
    "memo-editor": ["Legal Memo & Review", "Inspect the client question and assessment report, then publish legal guidance."],
    completed: ["Completed Memos", "Browse published legal memos and consultation resolutions."],
    profile: ["Advisor Profile", "Manage counsel credentials, field of specialisation, availability, and bio."]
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

function openConsultationInEditor(requestId) {
  const item = MOCK_CONSULTATIONS.find(function (c) { return c.id === requestId; });
  if (!item) return;

  const box = document.getElementById("selected-request-box");
  const summary = document.getElementById("selected-report-summary");
  if (box) {
    box.innerHTML =
      "<strong>" + item.id + " &middot; " + item.workspace + "</strong>" +
      "<p><strong>Contact:</strong> " + item.client + " | <strong>Frameworks:</strong> " + item.frameworks + "</p>" +
      "<p><strong>Question:</strong> " + item.question + "</p>";
  }
  if (summary) {
    summary.textContent = "Report " + item.reportId + ": " + item.reportSummary;
  }

  document.getElementById("memo-request-id").value = item.id;
  document.getElementById("memo-status").value = item.status;
  document.getElementById("memo-citations").value = item.citations || "";
  document.getElementById("memo-body").value = item.memo || "";
  setSelectedFrameworks("memo-fw-group", item.frameworks);

  switchLegalTab("memo-editor");
}

function renderQueue() {
  const tbody = document.getElementById("queue-tbody");
  const search = (document.getElementById("queue-search")?.value || "").toLowerCase().trim();
  const status = document.getElementById("queue-status")?.value || "all";
  if (!tbody) return;

  const filtered = MOCK_CONSULTATIONS.filter(function (c) {
    const matchesStatus = status === "all" || c.status === status;
    const matchesText =
      !search ||
      c.id.toLowerCase().includes(search) ||
      c.client.toLowerCase().includes(search) ||
      c.workspace.toLowerCase().includes(search) ||
      c.question.toLowerCase().includes(search);
    return matchesStatus && matchesText;
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="small muted">No matching consultations.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map(function (c) {
      const label = c.status === "in_review" ? "In Review" : c.status.charAt(0).toUpperCase() + c.status.slice(1);
      return (
        "<tr>" +
          "<td><strong>" + c.id + "</strong></td>" +
          "<td><strong>" + c.workspace + '</strong><br><span class="small muted">' + c.client + "</span></td>" +
          "<td>" + c.frameworks + "</td>" +
          "<td>" + c.reportId + "</td>" +
          '<td><span class="badge badge-' + c.status + '">' + label + "</span></td>" +
          '<td><button type="button" class="btn btn-sm" data-open-lc="' + c.id + '">Review &amp; Memo</button></td>' +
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

  const done = MOCK_CONSULTATIONS.filter(function (c) { return c.status === "completed"; });
  if (!done.length) {
    container.innerHTML = '<p class="small muted">No completed memos yet.</p>';
    return;
  }

  container.innerHTML = done
    .map(function (c) {
      return (
        '<div class="memo-item">' +
          "<strong>" + c.id + " &mdash; " + c.workspace + " (" + c.reportId + ")</strong>" +
          '<p class="small muted mt-xs">Frameworks: ' + c.frameworks + " | Citations: " + (c.citations || "None listed") + "</p>" +
          '<p class="mt-xs">' + (c.memo || "") + "</p>" +
        "</div>"
      );
    })
    .join("");
}

// Init Dashboard
initScopePillGroups();
syncCounselLabels();
renderAdvisorProfile();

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
  renderQueue();
  renderCompletedMemos();
  renderAdvisorProfile();
  syncCounselLabels();
  updateLegalKpis();
  showLegalBanner("Consultation queue refreshed.");
});

document.getElementById("legal-memo-form")?.addEventListener("submit", function (event) {
  event.preventDefault();
  const id = document.getElementById("memo-request-id").value;
  const target = MOCK_CONSULTATIONS.find(function (c) { return c.id === id; });
  if (!target) return;

  const pickedFw = getSelectedFrameworks("memo-fw-group");
  target.status = document.getElementById("memo-status").value;
  target.citations = document.getElementById("memo-citations").value.trim();
  target.memo = document.getElementById("memo-body").value.trim();
  if (pickedFw.length) {
    target.frameworks = pickedFw.join(", ");
  }

  renderQueue();
  renderCompletedMemos();
  updateLegalKpis();
  showLegalBanner("Saved legal memo for " + target.id + " (" + target.status + ").");
  switchLegalTab("queue");
});

document.getElementById("advisor-profile-form")?.addEventListener("submit", function (event) {
  event.preventDefault();
  const updatedProfile = {
    full_name: document.getElementById("prof-name").value.trim(),
    bar_id: document.getElementById("prof-bar-id").value.trim(),
    specialisation: document.getElementById("prof-specialisation").value,
    chambers: document.getElementById("prof-chambers").value.trim(),
    availability: document.getElementById("prof-availability").value,
    frameworks: getSelectedFrameworks("prof-fw-group"),
    bio: document.getElementById("prof-bio").value.trim()
  };

  saveAdvisorProfile(updatedProfile);
  syncCounselLabels();
  renderAdvisorProfile();
  showLegalBanner("Updated advisor profile for " + updatedProfile.full_name + ".");
});

document.getElementById("legal-logout-btn")?.addEventListener("click", function () {
  ["drishti_legal_token", "drishti_legal_role", "drishti_legal_name", "drishti_legal_profile"].forEach(function (k) {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  window.location.href = "legal-login.html";
});

updateLegalKpis();
renderQueue();
renderCompletedMemos();