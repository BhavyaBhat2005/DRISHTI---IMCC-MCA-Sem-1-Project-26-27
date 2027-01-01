const LEGAL_API_BASE = "http://127.0.0.1:8000";
const LEGAL_DASHBOARD_URL = "legal-dashboard.html";

const legalLoginForm = document.getElementById("legal-login-form");
const emailInput = document.getElementById("legal-email");
const passwordInput = document.getElementById("legal-password");
const barIdInput = document.getElementById("legal-bar-id");
const rememberInput = document.getElementById("legal-remember");
const submitBtn = document.getElementById("legal-login-btn");
const alertBox = document.getElementById("legal-alert");

function showLegalError(message) {
  if (!alertBox) return;
  alertBox.textContent = message;
  alertBox.classList.remove("hidden");
}

function clearLegalError() {
  if (!alertBox) return;
  alertBox.textContent = "";
  alertBox.classList.add("hidden");
}

function storeLegalSession(data, remember) {
  const storage = remember ? localStorage : sessionStorage;
  if (data.access_token) {
    storage.setItem("drishti_legal_token", data.access_token);
  }
  storage.setItem("drishti_legal_role", data.role || "legal_advisor");
  storage.setItem("drishti_legal_name", data.full_name || data.name || emailInput.value.trim());
}

if (legalLoginForm) {
  legalLoginForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    clearLegalError();

    const email = emailInput.value.trim();
    const password = passwordInput.value;
    const barId = barIdInput.value.trim();

    if (!email || !password) {
      showLegalError("Please enter your counsel email and password.");
      return;
    }

    submitBtn.disabled = true;
    const prevText = submitBtn.innerHTML;
    submitBtn.textContent = "Signing in...";

    try {
      const payload = { email: email, password: password };
      if (barId) {
        payload.bar_id = barId;
      }

      const response = await fetch(LEGAL_API_BASE + "/auth/legal/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      const result = await response.json().catch(function () {
        return {};
      });

      if (!response.ok) {
        showLegalError(result.detail || "Unable to sign in to Legal Portal.");
        submitBtn.disabled = false;
        submitBtn.innerHTML = prevText;
        return;
      }

      storeLegalSession(result, rememberInput.checked);
      window.location.href = LEGAL_DASHBOARD_URL;
    } catch (err) {
      showLegalError("Cannot reach authentication server. Check if FastAPI is running.");
      submitBtn.disabled = false;
      submitBtn.innerHTML = prevText;
    }
  });
}