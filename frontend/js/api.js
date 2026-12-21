// Base URL of your Python FastAPI server
const API_URL = "http://127.0.0.1:8000";

function getAuthHeaders(extraHeaders) {
  const headers = Object.assign({}, extraHeaders || {});
  const token = sessionStorage.getItem("access_token");
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }
  return headers;
}

async function sendJson(path, method, data) {
  const response = await fetch(API_URL + path, {
    method: method,
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(data)
  });

  const result = await response.json();

  if (!response.ok) {
    alert(result.detail || "Something went wrong");
    return null;
  }

  return result;
}

async function sendFormData(path, formData) {
  const response = await fetch(API_URL + path, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData
  });

  const result = await response.json();

  if (!response.ok) {
    alert(result.detail || "Upload failed");
    return null;
  }

  return result;
}

async function getJson(path) {
  const response = await fetch(API_URL + path, {
    headers: getAuthHeaders()
  });
  const result = await response.json();

  if (!response.ok) {
    if (response.status === 401) {
      return { _unauthorized: true };
    }
    alert(result.detail || "Failed to load data");
    return null;
  }

  return result;
}
