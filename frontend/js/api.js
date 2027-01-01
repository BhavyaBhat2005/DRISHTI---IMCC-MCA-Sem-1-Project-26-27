// Base URL of your Python FastAPI server
const API_URL = "http://127.0.0.1:8000";

function formatApiDetail(detail) {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map(function (item) {
      if (typeof item === "string") return item;
      return item.msg || JSON.stringify(item);
    }).join("\n");
  }
  return JSON.stringify(detail);
}

function getStoredToken(tokenKey) {
  if (tokenKey) {
    return sessionStorage.getItem(tokenKey) || localStorage.getItem(tokenKey) || "";
  }
  return getAuthToken();
}

// Returns whichever storage currently holds the signed-in user's session
// (sessionStorage for normal logins, localStorage when "Remember me" is used).
function getUserStorage() {
  if (sessionStorage.getItem("access_token")) return sessionStorage;
  if (localStorage.getItem("access_token")) return localStorage;
  return sessionStorage;
}

function getAuthToken() {
  return sessionStorage.getItem("access_token") || localStorage.getItem("access_token") || "";
}

function getUserItem(key) {
  return sessionStorage.getItem(key) || localStorage.getItem(key) || "";
}

function storeUserSession(data, remember) {
  const storage = remember ? localStorage : sessionStorage;
  // If the user previously chose "remember me", clear the other store so
  // stale tokens don't linger in both places.
  const other = remember ? sessionStorage : localStorage;
  ["access_token", "user_id", "full_name", "email", "organisation", "industry", "role", "phone"].forEach(function (k) {
    other.removeItem(k);
  });
  storage.setItem("access_token", data.access_token);
  storage.setItem("user_id", data.user_id);
  storage.setItem("full_name", data.full_name);
  storage.setItem("email", data.email);
  storage.setItem("organisation", data.organisation || "");
  storage.setItem("industry", data.industry || "");
  storage.setItem("role", data.role);
  storage.setItem("phone", data.phone || "");
}

function clearUserSession() {
  ["access_token", "user_id", "full_name", "email", "organisation", "industry", "role", "phone"].forEach(function (k) {
    sessionStorage.removeItem(k);
    localStorage.removeItem(k);
  });
}

function getAuthHeaders(extraHeaders, tokenKey) {
  const headers = Object.assign({}, extraHeaders || {});
  const token = getStoredToken(tokenKey);
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }
  return headers;
}

async function sendJson(path, method, data, tokenKey) {
  const response = await fetch(API_URL + path, {
    method: method,
    headers: getAuthHeaders({ "Content-Type": "application/json" }, tokenKey),
    body: JSON.stringify(data)
  });

  const result = await response.json().catch(function () { return {}; });

  if (!response.ok) {
    if (response.status === 401) {
      return { _unauthorized: true, detail: result.detail };
    }
    if (response.status === 402) {
      return { _payment_required: true, detail: result.detail };
    }
    alert(formatApiDetail(result.detail) || "Something went wrong");
    return null;
  }

  return result;
}

async function sendFormData(path, formData, tokenKey) {
  const response = await fetch(API_URL + path, {
    method: "POST",
    headers: getAuthHeaders({}, tokenKey),
    body: formData
  });

  const result = await response.json().catch(function () { return {}; });

  if (!response.ok) {
    if (response.status === 401) {
      return { _unauthorized: true, detail: result.detail };
    }
    if (response.status === 402) {
      return { _payment_required: true, detail: result.detail };
    }
    alert(formatApiDetail(result.detail) || "Upload failed");
    return null;
  }

  return result;
}

async function getJson(path, tokenKey) {
  const response = await fetch(API_URL + path, {
    headers: getAuthHeaders({}, tokenKey)
  });
  const result = await response.json().catch(function () { return {}; });

  if (!response.ok) {
    if (response.status === 401) {
      return { _unauthorized: true };
    }
    alert(formatApiDetail(result.detail) || "Failed to load data");
    return null;
  }

  return result;
}

async function deleteJson(path, tokenKey) {
  const response = await fetch(API_URL + path, {
    method: "DELETE",
    headers: getAuthHeaders({}, tokenKey)
  });
  const result = await response.json().catch(function () { return {}; });

  if (!response.ok) {
    if (response.status === 401) {
      return { _unauthorized: true };
    }
    alert(formatApiDetail(result.detail) || "Delete failed");
    return null;
  }

  return result;
}

async function downloadWithAuth(path, fallbackFilename, tokenKey) {
  const response = await fetch(API_URL + path, {
    headers: getAuthHeaders({}, tokenKey)
  });

  if (!response.ok) {
    const err = await response.json().catch(function () { return {}; });
    alert(formatApiDetail(err.detail) || "Could not download file");
    return false;
  }

  const blob = await response.blob();
  let filename = fallbackFilename || "download";
  const disp = response.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  if (match && match[1]) {
    filename = match[1];
  }

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return true;
}
