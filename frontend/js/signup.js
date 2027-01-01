const SIGNUP_API = (typeof API_URL !== "undefined") ? API_URL : "http://127.0.0.1:8000";

// ---------------------------------
// PASSWORD VALIDATION
// ---------------------------------

// Title-case helper matching the backend _smart_title normaliser:
// "arushi nikam", "ARUSHI NIKAM", "arushi Nikam" all become "Arushi Nikam",
// while mixed-case names like "McDonald" are preserved.
function smartTitleCase(value) {
    return (value || "").split(/\s+/).filter(Boolean).map(function (w) {
        if (w === w.toUpperCase() || w === w.toLowerCase()) {
            return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
        }
        return w;
    }).join(" ");
}

const fullNameInput = document.getElementById("full-name");

// Live-correct name casing while typing ("arushi nikam" -> "Arushi Nikam").
// Trailing/leading spaces are preserved so typing a space between names works.
function applyNameCaseLive(input) {
    if (!input) return;
    const raw = input.value;
    const lead = (raw.match(/^\s*/) || [""])[0];
    const trail = (raw.match(/\s*$/) || [""])[0];
    const core = raw.trim();
    if (!core) return;
    const start = input.selectionStart;
    const end = input.selectionEnd;
    const next = lead + smartTitleCase(core) + trail;
    if (next !== raw) {
        input.value = next;
        if (start !== null && end !== null) {
            input.setSelectionRange(
                Math.min(start, next.length),
                Math.min(end, next.length)
            );
        }
    }
}

if (fullNameInput) {
    ["input", "blur"].forEach(function (evt) {
        fullNameInput.addEventListener(evt, function () {
            applyNameCaseLive(this);
        });
    });
}

const passwordInput = document.getElementById("signup-password");

function passwordRules(password) {
    return {
        length: password.length >= 8 && password.length <= 12,
        uppercase: /[A-Z]/.test(password),
        lowercase: /[a-z]/.test(password),
        number: /[0-9]/.test(password),
        special: /[^A-Za-z0-9]/.test(password)
    };
}

function isPasswordValid(rules) {
    return rules.length && rules.uppercase && rules.lowercase && rules.number && rules.special;
}

const strengthTrack = document.getElementById("strength-track");
const strengthLabel = document.getElementById("strength-label");

function updateStrengthMeter(password, rules) {
    if (!strengthTrack || !strengthLabel) return;
    if (!password) {
        strengthTrack.setAttribute("data-level", "0");
        strengthLabel.textContent = "Enter a password";
        return;
    }
    const passed = [rules.length, rules.uppercase, rules.lowercase, rules.number, rules.special]
        .filter(Boolean).length;
    // Bonus for longer passwords
    const score = passed + (password.length >= 12 ? 1 : 0);
    let level, label;
    if (score >= 5) { level = 4; label = "Strong"; }
    else if (score >= 3) { level = 3; label = "Good"; }
    else if (score >= 1) { level = 2; label = "Medium"; }
    else { level = 1; label = "Weak"; }
    strengthTrack.setAttribute("data-level", String(level));
    strengthLabel.textContent = label;
}

const lengthHint = document.getElementById("signup-length-hint");

function updateLengthHint() {
    if (!lengthHint) return;
    if (passwordInput.value.length >= 12) {
        lengthHint.style.display = "block";
    } else {
        lengthHint.textContent = "Maximum 12 characters reached.";
        lengthHint.style.display = "none";
    }
}

passwordInput.addEventListener("input", function() {

    updateLengthHint();
    const rules = passwordRules(passwordInput.value);
    updateStrengthMeter(passwordInput.value, rules);

    const checks = [
        ["length-check", rules.length, "8–12 characters"],
        ["uppercase-check", rules.uppercase, "Uppercase A–Z"],
        ["lowercase-check", rules.lowercase, "Lowercase a–z"],
        ["number-check", rules.number, "Number 0–9"],
        ["special-check", rules.special, "Special character"]
    ];

    for (let i = 0; i < checks.length; i++) {
        const el = document.getElementById(checks[i][0]);
        if (!el) continue;
        el.textContent = (checks[i][1] ? "✓ " : "") + checks[i][2];
        el.className = "rule-chip" + (checks[i][1] ? " valid" : "");
    }

});

// Warn when a paste is truncated by the 12-character limit
passwordInput.addEventListener("paste", function() {
    setTimeout(function () {
        if (passwordInput.value.length >= 12 && lengthHint) {
            lengthHint.textContent = "Password cannot be more than 12 characters — extra characters were not pasted.";
            lengthHint.style.display = "block";
        }
    }, 0);
});


// ---------------------------------
// SIGNUP FORM SUBMISSION
// ---------------------------------

document.getElementById("signup").addEventListener("submit", async function(event) {

    event.preventDefault();

    const messageEl = document.getElementById("signup-message");

    // Get values from signup form
    const full_name = smartTitleCase(document.getElementById("full-name").value.trim());
    const organisation = document.getElementById("organisation").value.trim();
    const industry = document.getElementById("industry").value;
    const email = document.getElementById("signup-email").value.trim();
    const password = document.getElementById("signup-password").value;

    messageEl.className = "form-message";
    messageEl.textContent = "";

    if (!isValidGmail(email)) {
        messageEl.textContent = "Please enter a valid @gmail.com email address.";
        messageEl.className = "form-message show error";
        return;
    }

    if (!isPasswordValid(passwordRules(password))) {
        messageEl.textContent = "Password does not meet all requirements listed above.";
        messageEl.className = "form-message show error";
        return;
    }

    const submitBtn = this.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    submitBtn.textContent = "Creating workspace...";

    try {
        const response = await fetch(SIGNUP_API + "/auth/signup", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                full_name: full_name,
                organisation: organisation,
                industry: industry,
                email: email,
                password: password
            })
        });

        const result = await response.json().catch(function () { return {}; });

        if (response.ok) {
            // Switch to the login tab and prefill the email
            showLogin();
            document.getElementById("login-email").value = email;
            const loginMsg = document.getElementById("login-message");
            loginMsg.textContent = "Account created successfully! Check your email for a welcome note, then log in.";
            loginMsg.className = "form-message show success";
            document.getElementById("signup").reset();
            passwordInput.dispatchEvent(new Event("input"));
        } else {
            const detail = result.detail;
            const text = typeof detail === "string"
                ? detail
                : (Array.isArray(detail)
                    ? detail.map(function (item) { return item.msg || JSON.stringify(item); }).join("\n")
                    : "Could not create account. Please try again.");
            messageEl.textContent = text;
            messageEl.className = "form-message show error";
        }
    } catch (err) {
        messageEl.textContent = "Could not reach the server. Is the backend running?";
        messageEl.className = "form-message show error";
        console.error(err);
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Create workspace →";
    }

});
