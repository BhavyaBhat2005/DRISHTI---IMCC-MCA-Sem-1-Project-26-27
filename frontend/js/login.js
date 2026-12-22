document.getElementById("login").addEventListener("submit", async function (event) {

    event.preventDefault();

    const email = document.getElementById("login-email").value;
    const password = document.getElementById("login-password").value;

    const response = await fetch("http://127.0.0.1:8000/auth/login", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({
            email: email,
            password: password
        })
    });

    const result = await response.json();

    if (response.ok) {

        // Store JWT token
        sessionStorage.setItem("access_token", result.access_token);

        // Store user details
        sessionStorage.setItem("user_id", result.user_id);
        sessionStorage.setItem("full_name", result.full_name);
        sessionStorage.setItem("email", result.email);
        sessionStorage.setItem("role", result.role);
        await getProfile();
        window.location.href = "home.html";
    } else {
        alert(result.detail);
    }

});


// Function to access protected profile API
async function getProfile() {

    // Get JWT token from sessionStorage
    const token = sessionStorage.getItem("access_token");

    const response = await fetch("http://127.0.0.1:8000/auth/profile", {
        method: "GET",
        headers: {
            "Authorization": "Bearer " + token
        }
    });

    const result = await response.json();

    if (response.ok) {
        console.log("Profile:", result);
    } else {
        alert(result.detail);
    }
}
