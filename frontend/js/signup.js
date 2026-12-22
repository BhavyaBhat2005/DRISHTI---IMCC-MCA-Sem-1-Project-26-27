
// ---------------------------------
// PASSWORD VALIDATION
// ---------------------------------

const passwordInput = document.getElementById("signup-password");

passwordInput.addEventListener("input", function() {

    const password = passwordInput.value;

    // Check password conditions
    const lengthValid = password.length >= 8;
    const uppercaseValid = /[A-Z]/.test(password);
    const lowercaseValid = /[a-z]/.test(password);
    const numberValid = /[0-9]/.test(password);
    const specialValid = /[^A-Za-z0-9]/.test(password);

    // Display validation results
    document.getElementById("length-check").textContent =
        (lengthValid ? "✓" : "✗") + " At least 8 characters";

    document.getElementById("uppercase-check").textContent =
        (uppercaseValid ? "✓" : "✗") + " One uppercase letter (A-Z)";

    document.getElementById("lowercase-check").textContent =
        (lowercaseValid ? "✓" : "✗") + " One lowercase letter (a-z)";

    document.getElementById("number-check").textContent =
        (numberValid ? "✓" : "✗") + " One number (0-9)";

    document.getElementById("special-check").textContent =
        (specialValid ? "✓" : "✗") + " One special character (@, #, !)";

});


// ---------------------------------
// SIGNUP FORM SUBMISSION
// ---------------------------------

document.getElementById("signup").addEventListener("submit", async function(event) {

    event.preventDefault();

    // Get values from signup form
    const full_name = document.getElementById("full-name").value;
    const organisation = document.getElementById("organisation").value;
    const industry = document.getElementById("industry").value;
    const email = document.getElementById("signup-email").value;
    const password = document.getElementById("signup-password").value;

    // Send data to FastAPI
    const response = await fetch("http://127.0.0.1:8000/auth/signup", {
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

    const result = await response.json();

    // Display response
    if (response.ok) {
        alert("Account created successfully!");
    } else {
        alert(JSON.stringify(result, null, 2));
    }

});
