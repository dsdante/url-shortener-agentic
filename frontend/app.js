"use strict";

// Same-origin, destination-only creation form for the URL shortener. Talks
// only to POST /api with no credentials, and renders results with
// textContent only (no HTML injection).

const CODE_RE = /^[A-Za-z0-9_-]{12}$/;

const form = document.getElementById("create-form");
const urlInput = document.getElementById("url");
const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");

function showError(message) {
  resultEl.textContent = "";
  statusEl.textContent = message;
}

function showSuccess(code) {
  // The code passed CODE_RE, so the only characters here are URL-safe; the
  // origin is fixed to this page's own origin.
  const href = location.origin + "/api/" + code;
  const link = document.createElement("a");
  link.href = href;
  link.textContent = href;
  resultEl.textContent = "";
  resultEl.appendChild(link);
  statusEl.textContent = "Short link created.";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  statusEl.textContent = "";
  resultEl.textContent = "";

  const url = urlInput.value;

  statusEl.textContent = "Shortening…";
  let response;
  try {
    response = await fetch("/api", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url }),
      mode: "same-origin",
      redirect: "error",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    showError("Network error: could not reach the service. Please try again.");
    return;
  }

  let data;
  try {
    data = await response.json();
  } catch {
    showError("Unexpected response from the service (HTTP " + response.status + ").");
    return;
  }

  if (response.ok) {
    // Validate the shape before building anything from it.
    if (data === null || typeof data !== "object"
        || typeof data.code !== "string" || data.code.length !== 12 || !CODE_RE.test(data.code)) {
      showError("Unexpected response from the service (HTTP " + response.status + ").");
      return;
    }
    showSuccess(data.code);
    return;
  }

  const detail = (data !== null && typeof data === "object"
    && typeof data.error === "string") ? data.error : "request failed";
  showError("Error " + response.status + ": " + detail);
});
