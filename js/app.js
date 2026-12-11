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

  // Submit assessment form (connect to FastAPI POST /assessments later)
  newAssessmentForm.addEventListener("submit", function (event) {
    event.preventDefault();

    const formData = new FormData(newAssessmentForm);
    formData.set("source_type", sourceType);
    if (selectedFile) {
      formData.set("file", selectedFile);
    }

    // Example for FastAPI: await sendFormData("/assessments", formData);
    window.location.href = "assessment-report.html";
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

// Dashboard page: filter dropdowns
const dashboardFilterForm = document.getElementById("dashboard-filter-form");
if (dashboardFilterForm) {
  dashboardFilterForm.addEventListener("change", function () {
    const query = new URLSearchParams(new FormData(dashboardFilterForm)).toString();
    // Example for FastAPI: await getJson("/dashboard?" + query);
    console.log("Dashboard filters:", query);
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
