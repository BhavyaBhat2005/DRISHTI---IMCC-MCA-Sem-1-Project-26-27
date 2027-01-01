const LOGIN_API = (typeof API_URL !== "undefined") ? API_URL : "http://127.0.0.1:8000";

document.getElementById("login").addEventListener("submit", async function (event) {

    event.preventDefault();

    const email = document.getElementById("login-email").value.trim();
    const password = document.getElementById("login-password").value;
    const remember = document.getElementById("remember").checked;
    const messageEl = document.getElementById("login-message");

    messageEl.className = "form-message";
    messageEl.textContent = "";

    if (!isValidGmail(email)) {
        messageEl.textContent = "Please enter a valid @gmail.com email address.";
        messageEl.className = "form-message show error";
        return;
    }

    const submitBtn = this.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    submitBtn.textContent = "Logging in...";

    try {
        const response = await fetch(LOGIN_API + "/auth/login", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                email: email,
                password: password
            })
        });

        const result = await response.json().catch(function () { return {}; });

        if (response.ok) {
            storeUserSession(result, remember);
            await refreshProfile();
            window.location.href = "home.html";
        } else {
            const detail = result.detail;
            messageEl.textContent = typeof detail === "string" ? detail : "Login failed. Please try again.";
            messageEl.className = "form-message show error";
        }
    } catch (err) {
        messageEl.textContent = "Could not reach the server. Is the backend running?";
        messageEl.className = "form-message show error";
        console.error(err);
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Log in →";
    }

});


// Refresh profile fields from the protected API and persist them
// in whichever storage holds the session.
async function refreshProfile() {

    const token = getAuthToken();
    if (!token) return;

    try {
        const response = await fetch(LOGIN_API + "/auth/profile", {
            method: "GET",
            headers: {
                "Authorization": "Bearer " + token
            }
        });

        if (!response.ok) return;

        const result = await response.json();
        const storage = getUserStorage();

        if (result.full_name) storage.setItem("full_name", result.full_name);
        if (result.email) storage.setItem("email", result.email);
        storage.setItem("organisation", result.organisation || "");
        storage.setItem("industry", result.industry || "");
        if (result.phone !== undefined) storage.setItem("phone", result.phone || "");
        if (result.role) storage.setItem("role", result.role);
    } catch (err) {
        console.error(err);
    }
}
