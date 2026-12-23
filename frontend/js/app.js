// Load shared sidebar/topbar or public header/footer
if (document.getElementById("app-sidebar")) {
  loadWorkspaceLayout();
}
if (document.getElementById("site-header")) {
  loadPublicLayout();
}

function getFormValues(form) {
  const formData = new FormData(form);
  const data = {};
  formData.forEach(function (value, key) {
    data[key] = value;
  });
  return data;
}

function getBadgeClass(status) {
  if (status === "Addressed") return "badge badge-addressed";
  if (status === "Partially Addressed") return "badge badge-partial";
  if (status === "Requires Manual Review") return "badge badge-manual";
  if (status === "Not Applicable") return "badge";
  return "badge badge-missing";
}

function escapeHtml(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatFrameworkLabel(key) {
  const map = {
    DPDP: "DPDP Act & Rules",
    IT_RULES: "IT Act & IT Rules",
    CERT_IN: "CERT-In Directions",
    MEITY: "MeitY (Authority)",
    DIGITAL_INDIA: "Digital India (Proposed)"
  };
  return map[key] || key;
}

function formatEmailStatus(status) {
  if (status === "sent") return "Report emailed via Gmail";
  if (status === "not_configured") return "Email pending (configure EMAIL_ADDRESS & EMAIL_APP_PASSWORD in backend/.env)";
  if (status === "failed") return "Email delivery failed (PDF is still available to download)";
  if (status === "missing_recipient") return "No recipient email found";
  return status || "Not sent";
}

const INDUSTRY_OPTIONS = [
  "E-commerce", "FinTech", "EdTech", "SaaS", "Healthcare", "Finance", "Education", "Other"
];

function requireWorkspaceAuth() {
  if (getAuthToken()) return true;
  window.location.href = "index.html";
  return false;
}

function fillIndustrySelect(selectEl, selectedValue) {
  if (!selectEl) return;
  const current = (selectedValue || getUserItem("industry") || "").trim();
  const values = INDUSTRY_OPTIONS.slice();
  if (current && values.indexOf(current) === -1) {
    values.push(current);
  }
  selectEl.innerHTML = values.map(function (v) {
    return '<option value="' + escapeHtml(v) + '">' + escapeHtml(v) + "</option>";
  }).join("");
  if (current) {
    selectEl.value = current;
  }
}

// ============================================================================
// NEW ASSESSMENT PAGE (PDF/TXT upload + Website URL crawl)
// ============================================================================
const newAssessmentForm = document.getElementById("new-assessment-form");
if (newAssessmentForm) {
  requireWorkspaceAuth();
  let sourceType = "upload";
  let selectedFile = null;
  fillIndustrySelect(document.getElementById("industry"));
  const nameInputPrefill = document.getElementById("aname");
  const orgName = (getUserItem("organisation") || "").trim();
  if (nameInputPrefill && !nameInputPrefill.value && orgName) {
    nameInputPrefill.value = orgName + " Privacy Policy";
  }

  const uploadPanel = document.getElementById("source-upload-panel");
  const urlPanel = document.getElementById("source-url-panel");
  const dropzone = document.getElementById("assessment-dropzone");
  const fileInput = document.getElementById("assessment-file-input");
  const browseBtn = document.getElementById("browse-files-btn");
  const fileBox = document.getElementById("selected-file-box");
  const fileNameEl = document.getElementById("selected-file-name");
  const fileMetaEl = document.getElementById("selected-file-meta");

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
    if (fileNameEl) fileNameEl.textContent = file.name;
    if (fileMetaEl) fileMetaEl.textContent = (file.size / (1024 * 1024)).toFixed(2) + " MB · Ready";
    if (fileBox) fileBox.classList.remove("hidden");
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

    const token = getAuthToken();
    if (!token) {
      alert("Please log in first before running an assessment.");
      window.location.href = "index.html";
      return;
    }

    const submitBtn = newAssessmentForm.querySelector('button[type="submit"]');
    const oldText = submitBtn ? submitBtn.textContent : "";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = sourceType === "upload" ? "Analyzing policy..." : "Crawling URL...";
    }

    try {
      let result = null;

      if (sourceType === "upload") {
        if (!selectedFile) {
          alert("Please select a PDF or TXT file first.");
          return;
        }
        const formData = new FormData(newAssessmentForm);
        formData.set("file", selectedFile);
        result = await sendFormData("/assessments/upload", formData);
      } else {
        const urlInput = document.getElementById("url");
        const nameInput = document.getElementById("aname");
        const industrySelect = document.getElementById("industry");
        const sourceUrl = urlInput ? urlInput.value.trim() : "";

        if (!sourceUrl) {
          alert("Please enter a website URL to assess.");
          return;
        }

        const pickedFrameworks = Array.from(
          newAssessmentForm.querySelectorAll('input[name="frameworks"]:checked')
        ).map(function (el) { return el.value; });

        result = await sendJson("/assessments/url", "POST", {
          source_url: sourceUrl,
          name: nameInput ? nameInput.value.trim() : "Website Privacy Policy",
          industry: industrySelect ? industrySelect.value : (getUserItem("industry") || ""),
          frameworks: pickedFrameworks
        });
      }

      if (!result || result._unauthorized) {
        if (result && result._unauthorized) {
          alert("Session expired. Please log in again.");
          window.location.href = "index.html";
        }
        return;
      }

      sessionStorage.setItem("latest_assessment", JSON.stringify(result));
      window.location.href = "assessment-report.html?id=" + encodeURIComponent(result.assessment.id);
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

// ============================================================================
// SHARED TABLE RENDERERS
// ============================================================================
function renderRecentRows(tbody, rows) {
  if (!tbody) return;
  if (!rows || rows.length === 0) {
    tbody.innerHTML =
      '<tr><td colspan="5" class="muted">No assessments yet. Upload a privacy policy PDF or website URL to see results here.</td></tr>';
    return;
  }

  let html = "";
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const frameworks = (r.frameworks && r.frameworks.length)
      ? r.frameworks.map(formatFrameworkLabel).join(", ")
      : "General";
    const srcLabel = (r.source_type === "url") ? "URL" : (r.file_type || "file").toUpperCase();
    const meta = escapeHtml(srcLabel + " · " + frameworks);
    html +=
      "<tr>" +
      "<td><strong>" + escapeHtml(r.name) + "</strong><small>" + meta + "</small></td>" +
      "<td>" + escapeHtml(r.display_date) + "</td>" +
      '<td><span class="' + getBadgeClass(r.overall_status) + '">' + escapeHtml(r.overall_status) + "</span></td>" +
      '<td class="coverage">' + r.coverage_percent + "%</td>" +
      '<td><a href="assessment-report.html?id=' + encodeURIComponent(r.id) + '">View &rarr;</a>' +
      ' &nbsp; <a href="#" data-dl-pdf="' + encodeURIComponent(r.id) + '" class="pdf-link">PDF &darr;</a></td>' +
      "</tr>";
  }
  tbody.innerHTML = html;

  tbody.querySelectorAll("[data-dl-pdf]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      const id = this.getAttribute("data-dl-pdf");
      downloadWithAuth("/assessments/" + id + "/report.pdf", "DRISHTI_Report_" + id + ".pdf");
    });
  });
}

// ============================================================================
// HOME PAGE
// ============================================================================
async function loadHomePage() {
  if (!requireWorkspaceAuth()) return;

  const data = await getJson("/home/summary");
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

  const orgEl = document.getElementById("home-org");
  const greetingEl = document.getElementById("home-greeting");
  const heroTextEl = document.getElementById("home-hero-text");
  const lastDateEl = document.getElementById("home-last-date");
  const openCountEl = document.getElementById("home-open-count");
  const reviewListEl = document.getElementById("home-review-list");
  const recentBodyEl = document.getElementById("home-recent-body");

  if (data.user) {
    if (data.user.organisation) getUserStorage().setItem("organisation", data.user.organisation);
    if (data.user.full_name) getUserStorage().setItem("full_name", data.user.full_name);
    if (orgEl) orgEl.textContent = data.user.organisation || "Your Workspace";
    if (greetingEl) {
      const firstName = (data.user.full_name || "there").split(" ")[0];
      greetingEl.textContent = "Welcome back, " + firstName;
    }
  }

  if (heroTextEl) {
    if (data.total_assessments === 0) {
      heroTextEl.textContent = "Upload your first privacy policy PDF or website URL to extract evidence and generate a report.";
    } else {
      heroTextEl.textContent =
        "You have completed " + data.total_assessments + " assessment(s). Resolve " +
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
        '<div class="review-item"><div><strong>No open review items yet</strong><small>Upload a document or URL to detect checks requiring review.</small></div></div>';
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

// ============================================================================
// DASHBOARD PAGE
// ============================================================================
function renderCoverageChart(svg, points) {
  if (!svg) return;
  if (!points || points.length === 0) {
    svg.innerHTML =
      '<text x="300" y="115" fill="#5b6b82" font-size="14" text-anchor="middle">Upload a document or URL to plot coverage over time</text>';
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

async function loadDashboardPage() {
  if (!requireWorkspaceAuth()) return;

  const frameworkSelect = document.getElementById("dashboard-framework-filter");
  const dateSelect = document.getElementById("dashboard-date-filter");
  const framework = frameworkSelect ? frameworkSelect.value : "all";
  const dateRange = dateSelect ? dateSelect.value : "all";
  const params = [];
  if (framework && framework !== "all") {
    params.push("framework=" + encodeURIComponent(framework));
  }
  if (dateRange && dateRange !== "all") {
    params.push("date_range=" + encodeURIComponent(dateRange));
  }
  const query = params.length ? "?" + params.join("&") : "";
  const data = await getJson("/dashboard/summary" + query);
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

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
      catBoxEl.innerHTML = '<p class="muted">No category coverage yet. Upload a PDF/TXT or crawl a URL first.</p>';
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

// ============================================================================
// ASSESSMENT HISTORY PAGE
// ============================================================================
async function loadHistoryPage() {
  const tbody = document.getElementById("history-tbody");
  const countEl = document.getElementById("history-count");
  const form = document.getElementById("history-filter-form");
  if (!tbody || !requireWorkspaceAuth()) return;

  const qs = form ? new URLSearchParams(new FormData(form)).toString() : "";
  const data = await getJson("/assessments" + (qs ? "?" + qs : ""));
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

  if (countEl) {
    countEl.textContent = data.total + " assessment(s) found";
  }
  renderRecentRows(tbody, data.assessments);
}

const historyFilterForm = document.getElementById("history-filter-form");
if (historyFilterForm) {
  const params = new URLSearchParams(window.location.search);
  const searchQuery = params.get("q");
  const searchInput = historyFilterForm.querySelector('input[name="q"]');
  if (searchInput && searchQuery) {
    searchInput.value = searchQuery;
  }

  loadHistoryPage();

  historyFilterForm.addEventListener("change", loadHistoryPage);
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      clearTimeout(searchInput._debounce);
      searchInput._debounce = setTimeout(loadHistoryPage, 250);
    });
  }
}

// ============================================================================
// ASSESSMENT REPORT PAGE
// ============================================================================
async function loadAssessmentReportPage() {
  const params = new URLSearchParams(window.location.search);
  const assessmentId = params.get("id");
  const titleEl = document.getElementById("report-title");
  if (!titleEl) return;

  if (!requireWorkspaceAuth()) return;

  if (!assessmentId) {
    titleEl.textContent = "No assessment selected";
    document.getElementById("report-subtitle").textContent = "Choose an assessment from your history or upload a new document.";
    const emptyFindings = document.getElementById("report-findings-list");
    if (emptyFindings) emptyFindings.innerHTML = '<p class="muted">Open an assessment from Dashboard or History to view findings.</p>';
    return;
  }

  const data = await getJson("/assessments/" + encodeURIComponent(assessmentId));
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    titleEl.textContent = "Could not load assessment";
    const failFindings = document.getElementById("report-findings-list");
    if (failFindings) failFindings.innerHTML = '<p class="muted">The report could not be loaded. Try Dashboard or Assessment history.</p>';
    return;
  }

  const a = data.assessment;
  const fwResults = data.framework_results || [];
  const findings = data.findings || [];

  document.getElementById("report-eyebrow").textContent = "Assessment #" + a.id + " · Live Neon DB audit";
  titleEl.textContent = a.name;
  document.getElementById("report-subtitle").textContent =
    (data.owner && data.owner.organisation ? data.owner.organisation + " · " : "") +
    a.display_date + " · " + ((a.frameworks || []).map(formatFrameworkLabel).join(", ") || "All active frameworks");

  document.getElementById("rep-addressed").textContent = a.addressed_count;
  document.getElementById("rep-partial").textContent = a.partial_count;
  document.getElementById("rep-missing").textContent = a.not_identified_count;
  document.getElementById("rep-manual").textContent = a.manual_review_count;

  document.getElementById("report-doc-label").textContent = "DRISHTI_Report_" + a.id + ".pdf";
  document.getElementById("report-coverage-pill").textContent = a.coverage_percent + "% coverage";
  document.getElementById("paper-title").textContent = a.name;
  document.getElementById("paper-ref").textContent = "ID #" + a.id + " / " + a.display_date + " / " + (a.source_url || a.filename);
  document.getElementById("paper-coverage").textContent = a.coverage_percent + "%";
  document.getElementById("paper-overall-status").textContent = a.overall_status;
  document.getElementById("paper-check-counts").textContent =
    a.total_checks + " checks evaluated · " + a.addressed_count + " addressed + " + a.partial_count + " partial";

  document.getElementById("det-source").textContent = a.source_url || a.filename;
  document.getElementById("det-type").textContent = a.source_type === "url" ? "Website URL Crawl" : (a.file_type || "PDF").toUpperCase() + " Upload";
  document.getElementById("det-frameworks").textContent = (a.frameworks || []).map(formatFrameworkLabel).join(", ") || "—";
  document.getElementById("det-industry").textContent = a.industry || "—";
  document.getElementById("det-owner").textContent = (data.owner && data.owner.full_name) ? data.owner.full_name : "—";
  document.getElementById("det-email").textContent = formatEmailStatus(a.email_status);

  const emailBanner = document.getElementById("report-email-banner");
  if (emailBanner) {
    emailBanner.textContent = "Email status: " + formatEmailStatus(a.email_status);
    emailBanner.classList.remove("hidden");
  }

  // Buttons
  const pdfBtn = document.getElementById("report-download-pdf-btn");
  if (pdfBtn) {
    pdfBtn.onclick = function () {
      downloadWithAuth("/assessments/" + a.id + "/report.pdf", "DRISHTI_Report_" + a.id + ".pdf");
    };
  }
  const srcBtn = document.getElementById("report-download-source-btn");
  if (srcBtn && a.has_source_file) {
    srcBtn.classList.remove("hidden");
    srcBtn.onclick = function () {
      downloadWithAuth("/assessments/" + a.id + "/source-file", a.filename);
    };
  }

  // Per-framework breakdown
  const fwGrid = document.getElementById("report-frameworks-grid");
  if (fwGrid) {
    if (!fwResults.length) {
      fwGrid.innerHTML = '<p class="muted">No framework breakdown stored for this assessment.</p>';
    } else {
      fwGrid.innerHTML = fwResults.map(function (fw) {
        return (
          '<div class="card">' +
            '<div class="eyebrow">' + escapeHtml(fw.framework_key) + "</div>" +
            "<h3>" + escapeHtml(fw.framework_name) + "</h3>" +
            '<div class="coverage-box" style="margin:8px 0;">' +
              '<span class="big" style="font-size:24px;">' + fw.coverage_percent + "%</span>" +
              '<div><span class="' + getBadgeClass(fw.overall_status) + '">' + escapeHtml(fw.overall_status) + "</span>" +
              '<br><small class="muted">' + fw.addressed_count + "/" + fw.total_checks + " addressed</small></div>" +
            "</div>" +
            '<p class="small muted">' + escapeHtml(fw.summary_note || "") + "</p>" +
          "</div>"
        );
      }).join("");
    }
  }

  // Detailed findings
  const findingsList = document.getElementById("report-findings-list");
  if (findingsList) {
    if (!findings.length) {
      findingsList.innerHTML = '<p class="muted">No findings generated (no active clauses matched).</p>';
    } else {
      findingsList.innerHTML = findings.map(function (f) {
        const loc = (f.page_no ? "Page " + f.page_no : "Full document") +
          (f.section_no ? " · " + escapeHtml(f.section_no) : "");
        return (
          '<div class="finding">' +
            '<div class="top"><strong>' + escapeHtml(f.title || f.category) + "</strong>" +
            '<span class="' + getBadgeClass(f.status) + '">' + escapeHtml(f.status) + "</span></div>" +
            '<div class="page">' + escapeHtml(f.framework_hint || "") + " · " + loc + "</div>" +
            "<p><b>" + escapeHtml(f.evidence_text || "") + "</b></p>" +
            (f.explanation ? '<p class="small muted">' + escapeHtml(f.explanation) + "</p>" : "") +
            (f.gap_description ? '<p class="gap">Gap: ' + escapeHtml(f.gap_description) + "</p>" : "") +
            (f.recommendation ? "<p>Recommendation: " + escapeHtml(f.recommendation) + "</p>" : "") +
            '<div style="margin-top:6px;">' +
              '<label class="small muted">Update status: </label>' +
              '<select data-finding-status="' + f.id + '" style="font-size:12px;padding:2px 6px;">' +
                ["Addressed", "Partially Addressed", "Not Identified", "Requires Manual Review", "Not Applicable"].map(function (opt) {
                  return '<option value="' + opt + '"' + (opt === f.status ? " selected" : "") + ">" + opt + "</option>";
                }).join("") +
              "</select>" +
            "</div>" +
          "</div>"
        );
      }).join("");

      findingsList.querySelectorAll("[data-finding-status]").forEach(function (sel) {
        sel.addEventListener("change", async function () {
          const fid = this.getAttribute("data-finding-status");
          const newStatus = this.value;
          const res = await sendJson("/findings/" + fid, "PATCH", {
            status: newStatus,
            manual_review: newStatus === "Requires Manual Review"
          });
          if (res) {
            loadAssessmentReportPage();
          }
        });
      });
    }
  }

  // Authorities (MeitY) & Proposed Legislation (Digital India)
  function renderRefBox(elId, notes) {
    const box = document.getElementById(elId);
    if (!box) return;
    if (!notes || !notes.length) {
      box.innerHTML = "<p>No reference notes attached for this assessment.</p>";
      return;
    }
    box.innerHTML = notes.map(function (n) {
      const docs = (n.documents || []).map(function (d) {
        return "<li>" + escapeHtml(d.name) + " <span class='muted'>(" + escapeHtml(d.type) + ")</span></li>";
      }).join("");
      return (
        "<p><strong>" + escapeHtml(n.framework_name) + "</strong> &middot; " + escapeHtml(n.status) + "</p>" +
        "<p>" + escapeHtml(n.note) + "</p>" +
        (docs ? "<ul style='margin:6px 0 0 18px;'>" + docs + "</ul>" : "")
      );
    }).join("");
  }

  renderRefBox("report-authorities-box", data.authority_notes);
  renderRefBox("report-proposed-box", data.proposed_notes);
}

// Route page initializers
const currentPage = document.body.getAttribute("data-page");
if (currentPage === "home") {
  loadHomePage();
}
if (currentPage === "assessment-report") {
  loadAssessmentReportPage();
}

const dashboardFilterForm = document.getElementById("dashboard-filter-form");
if (dashboardFilterForm) {
  loadDashboardPage();
  dashboardFilterForm.addEventListener("change", loadDashboardPage);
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
    alert("AI Q&A endpoint will be connected once an LLM API key is configured.");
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
    alert("Consultation request captured (M4 booking API pending next phase).");
  });
}

// Profile & Settings page: load & save live user profile
const profileForm = document.getElementById("profile-settings-form");
if (profileForm) {
  (async function () {
    if (!requireWorkspaceAuth()) return;
    const prof = await getJson("/auth/profile");
    if (!prof || prof._unauthorized) {
      if (prof && prof._unauthorized) window.location.href = "index.html";
      return;
    }
    const parts = (prof.full_name || "").split(" ");
    const fn = document.getElementById("fn");
    const ln = document.getElementById("ln");
    const em = document.getElementById("em");
    const org = document.getElementById("org");
    const ind = document.getElementById("ind");
    const roleEl = document.getElementById("role");
    if (fn) fn.value = parts[0] || "";
    if (ln) ln.value = parts.slice(1).join(" ");
    if (em) em.value = prof.email || "";
    if (org) org.value = prof.organisation || "";
    if (roleEl) roleEl.value = prof.role || getUserItem("role") || "";
    fillIndustrySelect(ind, prof.industry || getUserItem("industry") || "");
    const phoneInput = document.getElementById("phone");
    if (phoneInput) phoneInput.value = prof.phone || "";
    if (prof.organisation) getUserStorage().setItem("organisation", prof.organisation);
    if (prof.industry) getUserStorage().setItem("industry", prof.industry);
    if (prof.full_name) getUserStorage().setItem("full_name", prof.full_name);
  })();

  profileForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const fn = (document.getElementById("fn")?.value || "").trim();
    const ln = (document.getElementById("ln")?.value || "").trim();
    const org = (document.getElementById("org")?.value || "").trim();
    const ind = (document.getElementById("ind")?.value || "").trim();
    const phone = (document.getElementById("phone")?.value || "").trim();
    const fullName = (fn + " " + ln).trim();

    const res = await sendJson("/profile", "PUT", {
      full_name: fullName,
      organisation: org,
      industry: ind,
      phone: phone || null
    });
    if (res && res.user) {
      const storage = getUserStorage();
      storage.setItem("full_name", res.user.full_name);
      storage.setItem("organisation", res.user.organisation || "");
      storage.setItem("industry", res.user.industry || "");
      alert("Profile saved to database!");
    }
  });
}

// Contact page
const contactForm = document.getElementById("contact-form");
if (contactForm) {
  contactForm.addEventListener("submit", function (event) {
    event.preventDefault();
    alert("Enquiry submitted!");
  });
}

// Terms & Privacy tab hash
if (window.location.hash === "#privacy") {
  const privacyTab = document.getElementById("tab-privacy");
  if (privacyTab) {
    privacyTab.checked = true;
  }
}
