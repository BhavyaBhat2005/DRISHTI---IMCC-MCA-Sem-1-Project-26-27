const API_BASE = (typeof API_URL !== "undefined") ? API_URL : "http://127.0.0.1:8000";

// ---------------------------------
// FORM SWITCHING FUNCTIONS
// ---------------------------------

function hideAllForms() {
    document.getElementById("signup-form").style.display = "none";
    document.getElementById("login-form").style.display = "none";
    document.getElementById("forgot-password-form").style.display = "none";
    document.getElementById("verify-otp-form").style.display = "none";
    document.getElementById("reset-password-form").style.display = "none";
}

function showSignup() {
    hideAllForms();

    document.getElementById("signup-form").style.display = "block";

    document.getElementById("signup-tab").classList.add("active");
    document.getElementById("login-tab").classList.remove("active");
}

function showLogin() {
    hideAllForms();

    document.getElementById("login-form").style.display = "block";

    document.getElementById("login-tab").classList.add("active");
    document.getElementById("signup-tab").classList.remove("active");
}

function showForgotPassword() {
    hideAllForms();
    document.getElementById("forgot-password-form").style.display = "block";
}

function showVerifyOTP() {
    hideAllForms();
    document.getElementById("verify-otp-form").style.display = "block";
}

function showResetPassword() {
    hideAllForms();
    document.getElementById("reset-password-form").style.display = "block";
}


// ---------------------------------
// INLINE FORM MESSAGES
// ---------------------------------

function showAuthMessage(elementId, text, type) {
    const el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = text;
    el.className = "form-message show " + (type || "error");
}

function clearAuthMessage(elementId) {
    const el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = "";
    el.className = "form-message";
}

async function postAuth(path, payload) {
    const response = await fetch(API_BASE + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    });
    const result = await response.json().catch(function () { return {}; });
    return { ok: response.ok, status: response.status, result: result };
}

function authErrorText(result) {
    const detail = result && result.result ? result.result.detail : null;
    if (!detail) return "Something went wrong. Please try again.";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
        return detail.map(function (item) {
            return item.msg || JSON.stringify(item);
        }).join("\n");
    }
    return JSON.stringify(detail);
}


function isValidGmail(email) {
    return /^[a-zA-Z0-9._%+-]+@gmail\.com$/i.test((email || "").trim());
}

// Toggle password visibility (eye icon)
document.querySelectorAll(".toggle-password").forEach(function(btn) {
    btn.addEventListener("click", function() {
        const input = document.getElementById(this.getAttribute("data-target"));
        if (!input) return;

        const isHidden = input.type === "password";
        input.type = isHidden ? "text" : "password";

        const eyeOpen = this.querySelector(".eye-open");
        const eyeClosed = this.querySelector(".eye-closed");
        if (eyeOpen && eyeClosed) {
            eyeOpen.style.display = isHidden ? "none" : "block";
            eyeClosed.style.display = isHidden ? "block" : "none";
        }
        this.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
        this.setAttribute("title", isHidden ? "Hide password" : "Show password");
    });
});

// ---------------------------------
// FORGOT PASSWORD NAVIGATION
// ---------------------------------

document.getElementById("forgot-password-link")?.addEventListener("click", function(event) {
    event.preventDefault();
    clearAuthMessage("otp-request-message");
    clearAuthMessage("otp-message");
    clearAuthMessage("reset-message");
    showForgotPassword();
});

document.getElementById("back-to-login").addEventListener("click", function(event) {
    event.preventDefault();
    showLogin();
});

document.getElementById("otp-back-to-login").addEventListener("click", function(event) {
    event.preventDefault();
    showLogin();
});

document.getElementById("reset-back-to-login").addEventListener("click", function(event) {
    event.preventDefault();
    showLogin();
});


// ---------------------------------
// TERMS & PRIVACY PREVIEW MODAL
// ---------------------------------

const termsModal = document.getElementById("terms-modal");
const previewTermsLink = document.getElementById("preview-terms-link");

if (previewTermsLink && termsModal) {
    previewTermsLink.addEventListener("click", function(event) {
        event.preventDefault();
        event.stopPropagation();
        termsModal.classList.remove("hidden");
    });
}

function closeTermsModal() {
    if (termsModal) termsModal.classList.add("hidden");
}

document.getElementById("terms-modal-close")?.addEventListener("click", closeTermsModal);
termsModal?.addEventListener("click", function(event) {
    if (event.target === termsModal) closeTermsModal();
});
document.addEventListener("keydown", function(event) {
    if (event.key === "Escape") closeTermsModal();
});


// ---------------------------------
// FORGOT PASSWORD - OTP PROCESS
// ---------------------------------

// Remember the email between the 3 steps
let resetEmail = "";


// STEP 1: SEND OTP

async function requestOtp() {
    const { ok, result } = await postAuth("/auth/forgot-password", { email: resetEmail });
    return { ok: ok, message: ok ? result.message : authErrorText({ result: result }) };
}

document.getElementById("send-otp-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    resetEmail = document.getElementById("reset-email").value.trim();
    clearAuthMessage("otp-request-message");

    if (!isValidGmail(resetEmail)) {
        showAuthMessage("otp-request-message", "Please enter a valid @gmail.com email address.", "error");
        return;
    }

    const submitBtn = this.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    submitBtn.textContent = "Sending...";

    try {
        const outcome = await requestOtp();
        if (outcome.ok) {
            showAuthMessage("otp-request-message", outcome.message, "success");
            showVerifyOTP();
        } else {
            showAuthMessage("otp-request-message", outcome.message, "error");
        }
    } catch (error) {
        showAuthMessage("otp-request-message", "Could not reach the server. Is the backend running?", "error");
        console.error(error);
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Send OTP →";
    }
});


// STEP 2: VERIFY OTP

document.getElementById("otp-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    const otp = document.getElementById("otp").value.trim();
    clearAuthMessage("otp-message");

    const submitBtn = this.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    submitBtn.textContent = "Verifying...";

    try {
        const { ok, result } = await postAuth("/auth/verify-otp", {
            email: resetEmail,
            otp: otp
        });

        if (ok) {
            showAuthMessage("otp-message", "OTP verified successfully!", "success");
            setTimeout(showResetPassword, 600);
        } else {
            showAuthMessage("otp-message", authErrorText({ result: result }), "error");
        }
    } catch (error) {
        showAuthMessage("otp-message", "Could not reach the server. Is the backend running?", "error");
        console.error(error);
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Verify OTP →";
    }
});

// Resend OTP from the verify step
document.getElementById("otp-resend").addEventListener("click", async function(event) {
    event.preventDefault();
    if (!resetEmail) {
        showLogin();
        return;
    }
    this.textContent = "Sending...";
    try {
        const outcome = await requestOtp();
        showAuthMessage("otp-message", outcome.ok
            ? "A new OTP has been sent to your email."
            : outcome.message, outcome.ok ? "success" : "error");
    } catch (error) {
        showAuthMessage("otp-message", "Could not reach the server.", "error");
    } finally {
        this.textContent = "Resend OTP";
    }
});


// STEP 3: RESET PASSWORD

// Live confirm-password match hint
const newPwInput = document.getElementById("new-password");
const confirmPwInput = document.getElementById("confirm-password");
const matchHint = document.getElementById("reset-match-hint");
const resetLengthHint = document.getElementById("reset-length-hint");

function updateResetLengthHint() {
    if (!resetLengthHint || !newPwInput) return;
    if (newPwInput.value.length >= 12) {
        resetLengthHint.style.display = "block";
    } else {
        resetLengthHint.textContent = "Maximum 12 characters reached.";
        resetLengthHint.style.display = "none";
    }
}

function updateMatchHint() {
    if (!matchHint) return;
    const a = newPwInput.value;
    const b = confirmPwInput.value;
    if (!a && !b) {
        matchHint.textContent = "";
        matchHint.className = "password-hint";
        return;
    }
    if (a && b && a === b) {
        matchHint.textContent = "✓ Passwords match";
        matchHint.className = "password-hint ok";
    } else {
        matchHint.textContent = "Passwords do not match";
        matchHint.className = "password-hint bad";
    }
}

if (newPwInput && confirmPwInput) {
    newPwInput.addEventListener("input", function () {
        updateMatchHint();
        updateResetLengthHint();
    });
    confirmPwInput.addEventListener("input", updateMatchHint);
    newPwInput.addEventListener("paste", function () {
        setTimeout(function () {
            if (newPwInput.value.length >= 12 && resetLengthHint) {
                resetLengthHint.textContent = "Password cannot be more than 12 characters — extra characters were not pasted.";
                resetLengthHint.style.display = "block";
            }
        }, 0);
    });
}

document.getElementById("reset-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    const newPassword = newPwInput.value;
    const confirmPassword = confirmPwInput.value;

    if (newPassword !== confirmPassword) {
        showAuthMessage("reset-message", "Passwords do not match.", "error");
        return;
    }

    clearAuthMessage("reset-message");

    const submitBtn = this.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    submitBtn.textContent = "Resetting...";

    try {
        const { ok, result } = await postAuth("/auth/reset-password", {
            email: resetEmail,
            new_password: newPassword,
            confirm_password: confirmPassword
        });

        if (ok) {
            showAuthMessage("reset-message", "Password reset successfully. Redirecting to login...", "success");
            resetEmail = "";
            document.getElementById("reset-form").reset();
            document.getElementById("otp-form").reset();
            setTimeout(showLogin, 1200);
        } else {
            showAuthMessage("reset-message", authErrorText({ result: result }), "error");
        }
    } catch (error) {
        showAuthMessage("reset-message", "Could not reach the server. Is the backend running?", "error");
        console.error(error);
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Reset Password →";
    }
});
