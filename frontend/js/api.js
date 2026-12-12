// Base URL of your Python FastAPI server
const API_URL = "http://127.0.0.1:8000";

// Send JSON data (POST, PUT) to FastAPI
async function sendJson(path, method, data) {
  const response = await fetch(API_URL + path, {
    method: method,
    headers: {
      "Content-Type": "application/json"
    },
    body: JSON.stringify(data)
  });

  const result = await response.json();

  if (!response.ok) {
    alert(result.detail || "Something went wrong");
    return null;
  }

  return result;
}

// Send FormData (used for PDF/TXT file uploads) to FastAPI
async function sendFormData(path, formData) {
  const response = await fetch(API_URL + path, {
    method: "POST",
    body: formData
  });

  const result = await response.json();

  if (!response.ok) {
    alert(result.detail || "Upload failed");
    return null;
  }

  return result;
}

// Get JSON data (GET) from FastAPI
async function getJson(path) {
  const response = await fetch(API_URL + path);
  const result = await response.json();

  if (!response.ok) {
    alert(result.detail || "Failed to load data");
    return null;
  }

  return result;
}
