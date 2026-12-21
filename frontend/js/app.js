// Load shared sidebar/topbar or public header/footer
if (document.getElementById("app-sidebar")) {
  loadWorkspaceLayout();
}
if (document.getElementById("site-header")) {
  loadPublicLayout();
}

// Helper to convert a form into a simple object
function getFormValues(form) {
  const formData = new FormData(form);
  const data = {};
  formData.forEach(function (value, key) {
    data[key] = value;
  });
  return data;
}

// New Assessment page: switch Upload/URL tabs and handle file selection
const newAssessmentForm = document.getElementById("new-assessment-form");
if (newAssessmentForm) {
  let sourceType = "upload";
  let selectedFile = null;

  const uploadPanel = document.getElementById("source-upload-panel");
  const urlPanel = document.getElementById("source-url-panel");
  const dropzone = document.getElementById("assessment-dropzone");
  const fileInput = document.getElementById("assessment-file-input");
  const browseBtn = document.getElementById("browse-files-btn");
  const fileBox = document.getElementById("selected-file-box");
  const fileNameEl = document.getElementById("selected-file-name");
  const fileMetaEl = document.getElementById("selected-file-meta");

  // Tab switch between Upload document and Website URL
  const tabButtons = document.querySelectorAll("[data-source-tab]");
  for (let i = 0; i < tabButtons.length; i++) {
    tabButtons[i].addEventListener("click", function () {
      sourceType = this.getAttribute("data-source-tab");

      for (let j = 0; j < tabButtons.length; j++) {
        tabButtons[j].classList.remove("on");
      }
      this.classList.add("on");

      if (sourceType === "upload") {
        uploadPanel.classList.remove("hidden");
        urlPanel.classList.add("hidden");
      } else {
        uploadPanel.classList.add("hidden");
        urlPanel.classList.remove("hidden");
      }
    });
  }

  // Show selected file name and check size/type
  function showSelectedFile(file) {
    if (!file) return;
    const name = file.name.toLowerCase();

    if (!name.endsWith(".pdf") && !name.endsWith(".txt")) {
      alert("Please select a PDF or TXT file.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      alert("File must be 20 MB or smaller.");
      return;
    }

    selectedFile = file;
    fileNameEl.textContent = file.name;
    fileMetaEl.textContent = (file.size / (1024 * 1024)).toFixed(2) + " MB · Ready";
    fileBox.classList.remove("hidden");
  }

  if (browseBtn && fileInput) {
    browseBtn.addEventListener("click", function () {
      fileInput.click();
    });
    fileInput.addEventListener("change", function () {
      showSelectedFile(fileInput.files[0]);
    });
  }

  if (dropzone) {
    dropzone.addEventListener("dragover", function (event) {
      event.preventDefault();
      dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", function () {
      dropzone.classList.remove("is-dragover");
    });
    dropzone.addEventListener("drop", function (event) {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
      showSelectedFile(event.dataTransfer.files[0]);
    });
  }

  newAssessmentForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    if (sourceType !== "upload") {
      alert("Website URL extraction is not connected yet. Please upload a PDF or TXT file.");
      return;
    }

    if (!selectedFile) {
      alert("Please select a PDF or TXT file first.");
      return;
    }

    const token = sessionStorage.getItem("access_token");
    if (!token) {
      alert("Please log in first before uploading a document.");
      window.location.href = "index.html";
      return;
    }

    const formData = new FormData(newAssessmentForm);
    formData.set("file", selectedFile);

    const submitBtn = newAssessmentForm.querySelector('button[type="submit"]');
    const oldText = submitBtn ? submitBtn.textContent : "";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Extracting...";
    }

    try {
      const result = await sendFormData("/assessments/upload", formData);
      if (!result) return;

      sessionStorage.setItem("latest_assessment", JSON.stringify(result));
      window.location.href = "home.html";
    } catch (err) {
      alert("Could not connect to the backend. Make sure FastAPI is running.");
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = oldText;
      }
    }
  });
}

// Assessment History page: prefill search box from ?q= and handle filters
const historyFilterForm = document.getElementById("history-filter-form");
if (historyFilterForm) {
  const params = new URLSearchParams(window.location.search);
  const searchQuery = params.get("q");
  const searchInput = historyFilterForm.querySelector('input[name="q"]');
  if (searchInput && searchQuery) {
    searchInput.value = searchQuery;
  }

  historyFilterForm.addEventListener("change", function () {
    const query = new URLSearchParams(new FormData(historyFilterForm)).toString();
    // Example for FastAPI: await getJson("/assessments?" + query);
    console.log("History filters:", query);
  });
}

function getBadgeClass(status) {
  if (status === "Addressed") return "badge badge-addressed";
  if (status === "Partially Addressed") return "badge badge-partial";
  if (status === "Requires Manual Review") return "badge badge-manual";
  return "badge badge-missing";
}

function escapeHtml(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderRecentRows(tbody, rows) {
  if (!tbody) return;
  if (!rows || rows.length === 0) {
    tbody.innerHTML =
      '<tr><td colspan="5" class="muted">No assessments yet. Upload a privacy policy to see extracted results here.</td></tr>';
    return;
  }

  let html = "";
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const frameworks = (r.frameworks && r.frameworks.length) ? r.frameworks.join(", ") : "General";
    const meta = escapeHtml(r.file_type.toUpperCase() + " policy · " + frameworks);
    html +=
      "<tr>" +
      "<td><strong>" + escapeHtml(r.name) + "</strong><small>" + meta + "</small></td>" +
      "<td>" + escapeHtml(r.display_date) + "</td>" +
      '<td><span class="' + getBadgeClass(r.overall_status) + '">' + escapeHtml(r.overall_status) + "</span></td>" +
      '<td class="coverage">' + r.coverage_percent + "%</td>" +
      '<td><a href="assessment-report.html?id=' + encodeURIComponent(r.id) + '">View &rarr;</a></td>' +
      "</tr>";
  }
  tbody.innerHTML = html;
}

async function loadHomePage() {
  if (!sessionStorage.getItem("access_token")) return;

  const data = await getJson("/home/summary");
  if (!data || data._unauthorized) return;

  const orgEl = document.getElementById("home-org");
  const greetingEl = document.getElementById("home-greeting");
  const heroTextEl = document.getElementById("home-hero-text");
  const lastDateEl = document.getElementById("home-last-date");
  const openCountEl = document.getElementById("home-open-count");
  const reviewListEl = document.getElementById("home-review-list");
  const recentBodyEl = document.getElementById("home-recent-body");

  if (orgEl) orgEl.textContent = data.user.organisation;
  if (greetingEl) {
    const firstName = (data.user.full_name || "there").split(" ")[0];
    greetingEl.textContent = "Welcome back, " + firstName;
  }
  if (heroTextEl) {
    if (data.total_assessments === 0) {
      heroTextEl.textContent = "Upload your first privacy policy PDF to extract evidence and see gaps here.";
    } else {
      heroTextEl.textContent =
        "You have reviewed " + data.total_assessments + " assessment(s). Resolve " +
        data.open_checks_count + " open check(s) to keep work moving.";
    }
  }
  if (lastDateEl) {
    lastDateEl.textContent = data.last_assessment_date
      ? "Last assessment · " + data.last_assessment_date
      : "No assessments yet";
  }
  if (openCountEl) openCountEl.textContent = data.open_checks_count + " open checks";

  if (reviewListEl) {
    if (!data.needs_review || data.needs_review.length === 0) {
      reviewListEl.innerHTML =
        '<div class="review-item"><div><strong>No open review items yet</strong><small>Upload a document to detect checks requiring review.</small></div></div>';
    } else {
      let html = "";
      for (let i = 0; i < data.needs_review.length; i++) {
        const item = data.needs_review[i];
        const location = item.page ? (" · Page " + item.page) : "";
        html +=
          '<div class="review-item">' +
          "<div><strong>" + escapeHtml(item.title) + "</strong>" +
          "<small>" + escapeHtml(item.assessment_name + " · " + item.framework_hint + location) + "</small></div>" +
          '<a href="assessment-report.html?id=' + encodeURIComponent(item.assessment_id) + '" class="btn">Review finding</a>' +
          "</div>";
      }
      reviewListEl.innerHTML = html;
    }
  }

  renderRecentRows(recentBodyEl, data.recent_assessments);
}

function renderCoverageChart(svg, points) {
  if (!svg) return;
  if (!points || points.length === 0) {
    svg.innerHTML =
      '<text x="300" y="115" fill="#5b6b82" font-size="14" text-anchor="middle">Upload a document to plot coverage over time</text>';
    return;
  }

  const width = 500;
  const startX = 50;
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  const coords = [];
  let circles = "";
  let labels = "";

  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    const x = points.length > 1 ? Math.round(startX + i * step) : 300;
    const y = Math.round(170 - (Math.max(0, Math.min(100, p.coverage_percent)) / 100) * 150);
    coords.push(x + "," + y);
    circles += '<circle cx="' + x + '" cy="' + y + '" r="4"/>';
    labels += '<text x="' + x + '" y="205">' + escapeHtml(p.label) + " (" + p.coverage_percent + "%)</text>";
  }

  svg.innerHTML =
    '<g stroke="#e1e6ee">' +
    '<line x1="20" y1="20" x2="590" y2="20"/>' +
    '<line x1="20" y1="70" x2="590" y2="70"/>' +
    '<line x1="20" y1="120" x2="590" y2="120"/>' +
    '<line x1="20" y1="170" x2="590" y2="170"/>' +
    "</g>" +
    '<polyline fill="none" stroke="#2f5a8a" stroke-width="2.5" points="' + coords.join(" ") + '"/>' +
    '<g fill="#2f5a8a">' + circles + "</g>" +
    '<g fill="#5b6b82" font-size="11" text-anchor="middle">' + labels + "</g>";
}

async function loadDashboardPage(framework) {
  if (!sessionStorage.getItem("access_token")) return;

  const query = framework && framework !== "all"
    ? "?framework=" + encodeURIComponent(framework)
    : "";
  const data = await getJson("/dashboard/summary" + query);
  if (!data || data._unauthorized) return;

  const totalEl = document.getElementById("dash-total");
  const totalSubEl = document.getElementById("dash-total-sub");
  const avgEl = document.getElementById("dash-avg-coverage");
  const avgSubEl = document.getElementById("dash-avg-sub");
  const manualEl = document.getElementById("dash-manual");
  const manualSubEl = document.getElementById("dash-manual-sub");
  const addrEl = document.getElementById("dash-addressed");
  const addrSubEl = document.getElementById("dash-addressed-sub");
  const updatedEl = document.getElementById("dash-updated");
  const catBoxEl = document.getElementById("dash-categories");
  const chartEl = document.getElementById("dash-chart");
  const recentBodyEl = document.getElementById("dash-recent-body");

  if (totalEl) totalEl.textContent = data.total_assessments;
  if (totalSubEl) totalSubEl.textContent = data.total_assessments === 0 ? "Upload a policy to start" : "Saved in Neon PostgreSQL";
  if (avgEl) avgEl.textContent = data.average_coverage + "%";
  if (avgSubEl) avgSubEl.textContent = data.total_assessments === 0 ? "No data yet" : "Across " + data.total_assessments + " assessment(s)";
  if (manualEl) manualEl.textContent = String(data.pending_manual_review).padStart(2, "0");
  if (manualSubEl) manualSubEl.textContent = "Across " + data.manual_review_assessments + " assessment(s)";
  if (addrEl) addrEl.textContent = data.addressed_findings;
  if (addrSubEl) addrSubEl.textContent = "Of " + data.total_checks + " identified checks";
  if (updatedEl) updatedEl.textContent = "Updated just now";

  if (catBoxEl) {
    if (!data.category_coverage || data.category_coverage.length === 0) {
      catBoxEl.innerHTML = '<p class="muted">No category coverage yet. Upload a PDF or TXT policy first.</p>';
    } else {
      let html = "";
      for (let i = 0; i < data.category_coverage.length; i++) {
        const c = data.category_coverage[i];
        html +=
          '<div class="bar-row">' +
          '<div class="top"><span>' + escapeHtml(c.category) + "</span><b>" + c.coverage_percent + "%</b></div>" +
          '<div class="progress"><div style="width:' + c.coverage_percent + '%"></div></div>' +
          "</div>";
      }
      catBoxEl.innerHTML = html;
    }
  }

  renderCoverageChart(chartEl, data.coverage_over_time);
  renderRecentRows(recentBodyEl, data.recent_assessments);
}

if (document.body.getAttribute("data-page") === "home") {
  loadHomePage();
}

const dashboardFilterForm = document.getElementById("dashboard-filter-form");
if (dashboardFilterForm) {
  const frameworkSelect = document.getElementById("dashboard-framework-filter");
  loadDashboardPage(frameworkSelect ? frameworkSelect.value : "all");

  dashboardFilterForm.addEventListener("change", function () {
    loadDashboardPage(frameworkSelect ? frameworkSelect.value : "all");
  });
}

// AI Suggestions page: clickable prompt chips and question form
const aiChatForm = document.getElementById("ai-chat-form");
if (aiChatForm) {
  const questionInput = document.getElementById("ai-question-input");
  const chips = document.querySelectorAll("[data-prompt]");

  for (let i = 0; i < chips.length; i++) {
    chips[i].addEventListener("click", function () {
      questionInput.value = this.getAttribute("data-prompt");
      questionInput.focus();
    });
  }

  aiChatForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const question = questionInput.value.trim();
    if (!question) {
      alert("Please enter a question first.");
      return;
    }

    // Example for FastAPI: await sendJson("/ai/ask", "POST", { question: question });
    alert("Question submitted: " + question);
  });
}

// Legal Consultation page: advisor card selection and request form
const consultationForm = document.getElementById("consultation-form");
if (consultationForm) {
  const advisorSelect = document.getElementById("adv");
  const advisorCards = document.querySelectorAll(".advisor[data-advisor-id]");

  function selectAdvisor(advisorId) {
    advisorSelect.value = advisorId;

    for (let i = 0; i < advisorCards.length; i++) {
      const card = advisorCards[i];
      const btn = card.querySelector(".select-advisor-btn");

      if (card.getAttribute("data-advisor-id") === advisorId) {
        card.classList.add("is-selected");
        btn.innerHTML = "Selected advisor &#10003;";
      } else {
        card.classList.remove("is-selected");
        btn.innerHTML = "View availability &rarr;";
      }
    }
  }

  for (let i = 0; i < advisorCards.length; i++) {
    advisorCards[i].addEventListener("click", function () {
      selectAdvisor(this.getAttribute("data-advisor-id"));
    });
  }

  advisorSelect.addEventListener("change", function () {
    selectAdvisor(advisorSelect.value);
  });

  consultationForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const data = getFormValues(consultationForm);

    // Example for FastAPI: await sendJson("/consultations", "POST", data);
    console.log("Consultation request:", data);
    alert("Consultation request submitted!");
  });
}

// Profile & Settings page: save form
const profileForm = document.getElementById("profile-settings-form");
if (profileForm) {
  profileForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const data = getFormValues(profileForm);

    // Example for FastAPI: await sendJson("/profile", "PUT", data);
    console.log("Profile data:", data);
    alert("Settings saved!");
  });
}

// Contact page: enquiry form
const contactForm = document.getElementById("contact-form");
if (contactForm) {
  contactForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const data = getFormValues(contactForm);

    // Example for FastAPI: await sendJson("/contact", "POST", data);
    console.log("Contact enquiry:", data);
    alert("Enquiry sent!");
  });
}

// Login page (index.html)
const loginForm = document.getElementById("login-form");
if (loginForm) {
  loginForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const data = getFormValues(loginForm);

    // Example for FastAPI: const result = await sendJson("/auth/login", "POST", data);
    console.log("Login email:", data.email);
    window.location.href = "home.html";
  });
}

// Terms & Privacy page: open Privacy tab if URL ends with #privacy
if (window.location.hash === "#privacy") {
  const privacyTab = document.getElementById("tab-privacy");
  if (privacyTab) {
    privacyTab.checked = true;
  }
}
