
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
