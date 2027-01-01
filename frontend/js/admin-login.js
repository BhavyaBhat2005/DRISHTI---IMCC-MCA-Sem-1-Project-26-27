const ADMIN_API_BASE = "http://127.0.0.1:8000";
const ADMIN_REDIRECT_URL = "admin-dashboard.html";

const adminForm = document.getElementById("admin-login-form");
const emailInput = document.getElementById("admin-email");
const passwordInput = document.getElementById("admin-password");
const codeInput = document.getElementById("admin-code");
const rememberInput = document.getElementById("admin-remember");
const submitBtn = document.getElementById("admin-submit-btn");
const alertBox = document.getElementById("admin-alert");

function showAdminError(message) {
  alertBox.textContent = message;
  alertBox.classList.remove("hidden");
}

function clearAdminError() {
  alertBox.textContent = "";
  alertBox.classList.add("hidden");
}

function storeAdminSession(data, remember) {
  const storage = remember ? localStorage : sessionStorage;
  if (data.access_token) {
    storage.setItem("drishti_admin_token", data.access_token);
  }
  storage.setItem("drishti_admin_role", data.role || "admin");
  storage.setItem("drishti_admin_name", data.full_name || data.name || emailInput.value.trim());
}

if (adminForm) {
  adminForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    clearAdminError();

    const email = emailInput.value.trim();
    const password = passwordInput.value;
    const otpCode = codeInput.value.trim();

    if (!email || !password) {
      showAdminError("Please enter both your admin email and password.");
      return;
    }

    submitBtn.disabled = true;
    const originalText = submitBtn.innerHTML;
    submitBtn.textContent = "Signing in...";

    try {
      const payload = { email: email, password: password };
      if (otpCode) {
        payload.otp_code = otpCode;
      }

      const response = await fetch(ADMIN_API_BASE + "/auth/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      const result = await response.json().catch(function () {
        return {};
      });

      if (!response.ok) {
        showAdminError(result.detail || "Invalid admin credentials.");
        submitBtn.disabled = false;
        submitBtn.innerHTML = originalText;
        return;
      }

      storeAdminSession(result, rememberInput.checked);
      window.location.href = ADMIN_REDIRECT_URL;
    } catch (err) {
      showAdminError("Unable to reach the authentication server. Check if the backend is running.");
      submitBtn.disabled = false;
      submitBtn.innerHTML = originalText;
    }
  });
}