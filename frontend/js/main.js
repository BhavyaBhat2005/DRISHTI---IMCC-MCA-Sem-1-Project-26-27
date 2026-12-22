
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
// FORGOT PASSWORD NAVIGATION
// ---------------------------------

document.getElementById("forgot-password-link").addEventListener("click", function(event) {
    event.preventDefault();
    showForgotPassword();
});

document.getElementById("back-to-login").addEventListener("click", function(event) {
    event.preventDefault();
    showLogin();
});


// ---------------------------------
// FORGOT PASSWORD - OTP PROCESS
// ---------------------------------

// Remember the email between the 3 steps
let resetEmail = "";


// STEP 1: SEND OTP

document.getElementById("send-otp-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    resetEmail = document.getElementById("reset-email").value;

    try {

        const response = await fetch("http://127.0.0.1:8000/auth/forgot-password", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                email: resetEmail
            })
        });

        const result = await response.json();

        if (response.ok) {

            alert(result.message);
            showVerifyOTP();

        } else {

            alert(result.detail);

        }

    } catch (error) {

        alert("Could not reach the server.");
        console.error(error);

    }
});


// STEP 2: VERIFY OTP

document.getElementById("otp-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    const otp = document.getElementById("otp").value;

    try {

        const response = await fetch("http://127.0.0.1:8000/auth/verify-otp", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                email: resetEmail,
                otp: otp
            })
        });

        const result = await response.json();

        if (response.ok) {

            alert("OTP verified successfully!");
            showResetPassword();

        } else {

            alert(result.detail);

        }

    } catch (error) {

        alert("Could not reach the server.");
        console.error(error);

    }
});


// STEP 3: RESET PASSWORD

document.getElementById("reset-form").addEventListener("submit", async function(event) {

    event.preventDefault();

    const newPassword = document.getElementById("new-password").value;
    const confirmPassword = document.getElementById("confirm-password").value;

    if (newPassword !== confirmPassword) {

        alert("Passwords do not match.");
        return;

    }

    try {

        const response = await fetch("http://127.0.0.1:8000/auth/reset-password", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                email: resetEmail,
                new_password: newPassword,
                confirm_password: confirmPassword
            })
        });

        const result = await response.json();

        if (response.ok) {

            alert("Password reset successfully. Please log in.");

            resetEmail = "";

            document.getElementById("reset-form").reset();
            document.getElementById("otp-form").reset();

            showLogin();

        } else {

            alert(
                typeof result.detail === "string"
                    ? result.detail
                    : JSON.stringify(result.detail)
            );

        }

    } catch (error) {

        alert("Could not reach the server.");
        console.error(error);

    }
});
