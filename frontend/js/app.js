// Load shared sidebar/topbar or public header/footer
if (document.getElementById("app-sidebar")) {
  loadWorkspaceLayout();
}
if (document.getElementById("site-header")) {
  loadPublicLayout();
}
// Footer appears on every page that has the placeholder element
if (document.getElementById("site-footer")) {
  loadSiteFooter();
}

function getFormValues(form) {
  const formData = new FormData(form);
  const data = {};
  formData.forEach(function (value, key) {
    data[key] = value;
  });
  return data;
}

function getBadgeClass(status) {
  if (status === "Addressed") return "badge badge-addressed";
  if (status === "Partially Addressed") return "badge badge-partial";
  if (status === "Requires Manual Review") return "badge badge-manual";
  if (status === "Not Applicable") return "badge";
  return "badge badge-missing";
}

function escapeHtml(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatFrameworkLabel(key) {
  const map = {
    DPDP: "DPDP Act & Rules",
    IT_RULES: "IT Act & IT Rules",
    CERT_IN: "CERT-In Directions",
    MEITY: "MeitY (Authority)",
    DIGITAL_INDIA: "Digital India (Proposed)"
  };
  return map[key] || key;
}

function formatEmailStatus(status) {
  if (status === "sent") return "Report emailed via Gmail";
  if (status === "opted_out") return "Skipped (disabled in notification preferences)";
  if (status === "not_configured") return "Email pending (configure EMAIL_ADDRESS & EMAIL_APP_PASSWORD in backend/.env)";
  if (status === "failed") return "Email delivery failed (PDF is still available to download)";
  if (status === "missing_recipient") return "No recipient email found";
  return status || "Not sent";
}

const INDUSTRY_OPTIONS = [
  "E-commerce", "FinTech", "EdTech", "SaaS", "Other"
];

function requireWorkspaceAuth() {
  if (getAuthToken()) return true;
  window.location.href = "index.html";
  return false;
}

function fillIndustrySelect(selectEl, selectedValue) {
  if (!selectEl) return;
  const current = (selectedValue || getUserItem("industry") || "").trim();
  const values = INDUSTRY_OPTIONS.slice();
  if (current && values.indexOf(current) === -1) {
    values.push(current);
  }
  selectEl.innerHTML = values.map(function (v) {
    return '<option value="' + escapeHtml(v) + '">' + escapeHtml(v) + "</option>";
  }).join("");
  if (current) {
    selectEl.value = current;
  }
}

// ============================================================================
// RAZORPAY REPORT PAYMENT (used when the 4 free reports are exhausted)
// ============================================================================
let razorpayScriptPromise = null;

function loadRazorpayScript() {
  if (window.Razorpay) return Promise.resolve();
  if (razorpayScriptPromise) return razorpayScriptPromise;
  razorpayScriptPromise = new Promise(function (resolve, reject) {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = resolve;
    s.onerror = function () { reject(new Error("Could not load Razorpay checkout")); };
    document.body.appendChild(s);
  });
  return razorpayScriptPromise;
}

const PLAN_MODAL_HTML =
  '<div id="plan-modal" class="plan-modal hidden">' +
    '<div class="plan-modal-box">' +
      "<h2>Choose a plan to continue</h2>" +
      '<p class="small muted">Credits work for compliance reports and AI usage. Legal consultations are included for paid plans (free consults from your allowance).</p>' +
      '<p class="small muted">Checkout is prefilled with your profile name, email and phone — you can edit them in the payment window if needed.</p>' +
      '<p class="small muted">Plans renew manually every 30 days — we will email you before expiry. Subscription payments are non-refundable; consultations follow the cancellation &amp; refund policy in our <a href="terms-privacy.html" target="_blank" rel="noopener">Terms</a>.</p>' +
      '<div class="plan-options">' +
        '<button type="button" class="plan-option" data-plan="premium">' +
          "<strong>Premium</strong>" +
          '<span class="plan-price">₹2,999 / month</span>' +
          "<small>25 credits &middot; 1 free legal consultation &middot; Extra consults at advisor fee</small>" +
        "</button>" +
        '<button type="button" class="plan-option" data-plan="institution">' +
          "<strong>Institution</strong>" +
          '<span class="plan-price">₹5,999 / month</span>' +
          "<small>50 credits &middot; 2 free legal consultations &middot; Best for teams</small>" +
        "</button>" +
      "</div>" +
      '<p class="small muted mt-md">Non-subscribers can also book consultations — you will pay the advisor\'s fee directly based on their experience (₹1,599–₹4,599 per session).</p>' +
      '<div class="button-row"><button type="button" id="plan-modal-close" class="btn">Cancel</button></div>' +
    "</div>" +
  "</div>";

function ensurePlanModal() {
  let modal = document.getElementById("plan-modal");
  if (!modal) {
    document.body.insertAdjacentHTML("beforeend", PLAN_MODAL_HTML);
    modal = document.getElementById("plan-modal");
  }
  return modal;
}

// Shows the plan picker and resolves with the chosen plan (or null on cancel).
function pickSubscriptionPlan() {
  const modal = ensurePlanModal();

  return new Promise(function (resolve) {
    function done(plan) {
      modal.classList.add("hidden");
      modal.querySelectorAll(".plan-option").forEach(function (b) {
        b.onclick = null;
      });
      const closeBtn = document.getElementById("plan-modal-close");
      if (closeBtn) closeBtn.onclick = null;
      resolve(plan);
    }

    modal.querySelectorAll(".plan-option").forEach(function (btn) {
      btn.onclick = function () { done(this.getAttribute("data-plan")); };
    });
    const closeBtn = document.getElementById("plan-modal-close");
    if (closeBtn) closeBtn.onclick = function () { done(null); };

    modal.classList.remove("hidden");
  });
}

async function paymentsConfigured() {
  const config = await getJson("/payments/config");
  if (!config || config._unauthorized) {
    if (config && config._unauthorized) window.location.href = "index.html";
    return null;
  }
  return config;
}

// Payment-failed popup — replaces the native alert with a branded modal.
const FAILED_MODAL_HTML =
  '<div id="payment-failed-modal" class="plan-modal hidden">' +
    '<div class="plan-modal-box" style="text-align:center;">' +
      '<div style="font-size:34px;color:#c0392b;margin-bottom:8px;">&#10007;</div>' +
      "<h2>Payment failed</h2>" +
      '<p class="small muted" style="margin:0 0 10px;">Your payment could not be completed. <strong>No amount has been charged.</strong></p>' +
      '<p class="small" id="payment-failed-reason" style="margin:0 0 16px;color:#7a4a00;background:#fff8ec;border:1px solid #f0dfc0;border-radius:8px;padding:8px 12px;display:none;"></p>' +
      '<div class="button-row" style="justify-content:center;">' +
        '<button type="button" id="payment-failed-close" class="btn btn-primary">Close</button>' +
      "</div>" +
    "</div>" +
  "</div>";

function showPaymentFailedModal(reason) {
  let modal = document.getElementById("payment-failed-modal");
  if (!modal) {
    document.body.insertAdjacentHTML("beforeend", FAILED_MODAL_HTML);
    modal = document.getElementById("payment-failed-modal");
    document.getElementById("payment-failed-close").onclick = function () {
      modal.classList.add("hidden");
    };
  }
  const reasonEl = document.getElementById("payment-failed-reason");
  if (reasonEl) {
    if (reason) {
      reasonEl.textContent = "Reason: " + reason;
      reasonEl.style.display = "block";
    } else {
      reasonEl.style.display = "none";
    }
  }
  modal.classList.remove("hidden");
}

// Post-payment prompt: offer to save the checkout phone number to the profile.
const PAYER_MODAL_HTML =
  '<div id="payer-modal" class="plan-modal hidden">' +
    '<div class="plan-modal-box">' +
      "<h2>Save payment number?</h2>" +
      '<div id="payer-modal-body"></div>' +
      '<div class="button-row" style="margin-top:16px;">' +
        '<button type="button" id="payer-modal-save" class="btn btn-primary">Save to profile</button>' +
        '<button type="button" id="payer-modal-skip" class="btn">Not now</button>' +
      "</div>" +
    "</div>" +
  "</div>";

function offerPayerPhone(verify) {
  const payerPhone = verify && verify.payer_phone;
  const profilePhone = getUserItem("phone") || "";
  if (!payerPhone || payerPhone === profilePhone) return Promise.resolve(false);

  let modal = document.getElementById("payer-modal");
  if (!modal) {
    document.body.insertAdjacentHTML("beforeend", PAYER_MODAL_HTML);
    modal = document.getElementById("payer-modal");
  }
  const body = document.getElementById("payer-modal-body");
  const profileText = profilePhone || "not set";
  body.innerHTML =
    '<p class="small muted" style="margin:0 0 8px;">The phone number used at checkout differs from your profile.</p>' +
    '<p class="small" style="margin:0;">Payment number: <strong>' + escapeHtml(payerPhone) + '</strong><br>' +
    'Profile number: <strong>' + escapeHtml(profileText) + '</strong></p>';

  return new Promise(function (resolve) {
    function done(saved) {
      modal.classList.add("hidden");
      document.getElementById("payer-modal-save").onclick = null;
      document.getElementById("payer-modal-skip").onclick = null;
      resolve(saved);
    }
    document.getElementById("payer-modal-save").onclick = async function () {
      const res = await sendJson("/payments/use-payer-phone", "POST", {
        payment_id: verify.payment_id
      });
      if (res && res.phone) {
        getUserStorage().setItem("phone", res.phone);
        done(true);
      } else {
        alert("Could not save the payment number. Please try again from Profile & Settings.");
      }
    };
    document.getElementById("payer-modal-skip").onclick = function () { done(false); };
    modal.classList.remove("hidden");
  });
}

// Opens the Razorpay checkout for any order (subscription or consultation).
// Resolves with the /payments/verify response on success, null on failure/dismiss.
function openRazorpayCheckout(opts) {
  return new Promise(function (resolve) {
    const rzp = new window.Razorpay({
      key: opts.key_id,
      amount: opts.amount,
      currency: opts.currency,
      order_id: opts.order_id,
      name: "DRISHTI",
      description: opts.description || "DRISHTI payment",
      prefill: {
        email: getUserItem("email") || "",
        name: getUserItem("full_name") || "",
        contact: getUserItem("phone") || ""
      },
      theme: { color: "#162d4c" },
      handler: async function (response) {
        const verify = await sendJson("/payments/verify", "POST", {
          razorpay_order_id: response.razorpay_order_id,
          razorpay_payment_id: response.razorpay_payment_id,
          razorpay_signature: response.razorpay_signature
        });
        resolve(verify && verify.payment_id ? verify : null);
      }
    });
    rzp.on("payment.failed", function (failedResponse) {
      // Let the backend email the user about the failed attempt (webhook does
      // the same server-side when configured — this covers localhost/dev).
      sendJson("/payments/report-failure", "POST", { order_id: opts.order_id });
      const err = failedResponse && failedResponse.error;
      const reason = err && (err.description || err.reason);
      showPaymentFailedModal(reason || "");
      resolve(null);
    });
    rzp.on("dismiss", function () { resolve(null); });
    rzp.open();
  });
}

// Razorpay checkout for a chosen plan. Resolves true when credits are added.
async function subscribeWithPlan(plan) {
  const order = await sendJson("/payments/create-order", "POST", { plan: plan });
  if (!order) return false;

  await loadRazorpayScript();

  const verify = await openRazorpayCheckout({
    key_id: order.key_id,
    order_id: order.order_id,
    amount: order.amount,
    currency: order.currency,
    description: plan === "institution" ? "Institution plan — 50 credits/month" : "Premium plan — 25 credits/month"
  });

  if (verify && verify.payment_id) {
    showPaymentReceipt(verify.payment_id);
    await offerPayerPhone(verify);
    return true;
  }
  return false;
}

// Full flow: plan picker -> Razorpay checkout -> verify.
async function startSubscriptionCheckout(onSuccess) {
  const config = await paymentsConfigured();
  if (!config) return false;
  if (!config.configured || !config.key_id) {
    alert("Online payments are not configured yet. Please contact support.");
    return false;
  }
  const plan = await pickSubscriptionPlan();
  if (!plan) return false;
  const ok = await subscribeWithPlan(plan);
  if (ok && typeof onSuccess === "function") onSuccess();
  return ok;
}

// Used when credits run out during report creation.
async function startReportPayment() {
  return startSubscriptionCheckout(null);
}

// Receipt modal (injected once, reused for payment success + history)
const RECEIPT_MODAL_HTML =
  '<div id="receipt-modal" class="plan-modal hidden">' +
    '<div class="plan-modal-box">' +
      '<div class="card-head"><h2>Payment receipt</h2>' +
      '<button type="button" id="receipt-modal-close" class="btn">Close</button></div>' +
      '<div id="receipt-body"><p class="muted">Loading receipt...</p></div>' +
    "</div>" +
  "</div>";

function ensureReceiptModal() {
  let modal = document.getElementById("receipt-modal");
  if (!modal) {
    document.body.insertAdjacentHTML("beforeend", RECEIPT_MODAL_HTML);
    modal = document.getElementById("receipt-modal");
    document.getElementById("receipt-modal-close").onclick = function () {
      modal.classList.add("hidden");
    };
  }
  return modal;
}

function formatINR(amount) {
  return "₹" + Number(amount || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function receiptRow(label, value) {
  return '<div style="display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid #eef1f6;font-size:13px;">' +
    '<span class="muted">' + escapeHtml(label) + '</span><strong>' + escapeHtml(value || "-") + "</strong></div>";
}

async function showPaymentReceipt(paymentId) {
  const modal = ensureReceiptModal();
  const body = document.getElementById("receipt-body");
  modal.classList.remove("hidden");
  body.innerHTML = '<p class="muted">Loading receipt...</p>';

  const r = await getJson("/payments/" + paymentId + "/receipt");
  if (!r || r._unauthorized) {
    body.innerHTML = '<p class="muted">Could not load receipt.</p>';
    return;
  }

  const method = (r.payment_method || "online").replace(/_/g, " ");
  body.innerHTML =
    '<p class="small" style="color:#1f6f4a;font-weight:bold;">Payment successful &middot; receipt also emailed to you</p>' +
    receiptRow("Receipt No.", r.receipt_no) +
    receiptRow("Date", r.paid_at ? r.paid_at.slice(0, 10) : (r.created_at || "").slice(0, 10)) +
    receiptRow("Plan", r.plan_name || "-") +
    receiptRow("Amount Paid", formatINR(r.amount)) +
    receiptRow("Credits Added", r.credits != null ? r.credits : "-") +
    (r.consultations ? receiptRow("Free Consultations", r.consultations) : "") +
    receiptRow("Payment Method", method) +
    receiptRow("Transaction ID", r.razorpay_payment_id) +
    receiptRow("Order ID", r.razorpay_order_id) +
    '<p class="small muted" style="margin-top:12px;">You can view this receipt anytime under <b>Plan &amp; credits</b> on your dashboard.</p>';
}

// Plan & Credits card on the home page.
async function loadBillingCard() {
  const summaryEl = document.getElementById("billing-summary");
  const btn = document.getElementById("billing-subscribe");
  if (!summaryEl) return;

  const status = await getJson("/payments/status");
  if (!status || status._unauthorized) {
    if (status && status._unauthorized) window.location.href = "index.html";
    return;
  }

  if (status.subscription) {
    const s = status.subscription;
    const planName = s.plan.charAt(0).toUpperCase() + s.plan.slice(1);
    summaryEl.innerHTML =
      "<strong>" + status.credit_balance + " credits</strong> remaining &middot; " +
      planName + " plan active (expires " + (s.expires_at || "").slice(0, 10) + ")" +
      " &middot; " + s.consultations_remaining + " free legal consultation(s) left";
    if (btn) btn.textContent = "Renew / Upgrade";
  } else {
    summaryEl.innerHTML =
      "<strong>" + status.credit_balance + " free credits</strong> remaining" +
      " &middot; Reports and AI usage cost 1 credit each" +
      " &middot; Subscribe for 25–50 credits/month + legal consultations";
    if (btn) btn.textContent = "View plans";
  }

  if (btn) {
    btn.onclick = async function () {
      btn.disabled = true;
      await startSubscriptionCheckout(loadBillingCard);
      btn.disabled = false;
    };
  }

  // Payment history + receipts
  const historyEl = document.getElementById("payment-history");
  if (historyEl) {
    const hist = await getJson("/payments/history");
    const payments = (hist && hist.payments) || [];
    const visible = payments.filter(function (p) {
      return p.status === "paid" || p.status === "failed";
    });
    if (!visible.length) {
      historyEl.innerHTML = "";
    } else {
      historyEl.innerHTML =
        '<p class="small muted" style="margin:0 0 6px 0;"><strong>Payment history</strong></p>' +
        visible.map(function (p) {
          const method = (p.payment_method || "online").replace(/_/g, " ");
          const failed = p.status === "failed";
          const badge = failed
            ? ' <span style="color:#c0392b;font-weight:600;">Failed</span>'
            : (p.receipt_no ? ' <span class="muted">(' + escapeHtml(p.receipt_no) + ')</span>' : "");
          return '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:6px 0;border-top:1px solid #eef1f6;font-size:12px;' + (failed ? 'opacity:0.65;' : '') + '">' +
            '<span>' + escapeHtml((p.paid_at || p.created_at || "").slice(0, 10)) +
            ' &middot; ' + escapeHtml(p.plan_name || "Payment") +
            ' &middot; ' + escapeHtml(method) + badge +
            '</span><span><strong>' + formatINR(p.amount) + '</strong>' +
            (failed ? '' : ' <button type="button" class="btn btn-sm" data-receipt="' + p.id + '">Receipt</button>') +
            '</span></div>';
        }).join("");
      historyEl.querySelectorAll("[data-receipt]").forEach(function (b) {
        b.onclick = function () { showPaymentReceipt(this.getAttribute("data-receipt")); };
      });
    }
  }
}

// Show remaining credits on the new-assessment page
async function loadCreditsHint() {
  const hint = document.getElementById("credits-hint");
  if (!hint) return;
  const status = await getJson("/payments/status");
  if (!status || status._unauthorized) {
    if (status && status._unauthorized) window.location.href = "index.html";
    return;
  }
  if (status.subscription) {
    hint.textContent = status.credit_balance + " credits remaining · " +
      status.subscription.plan.charAt(0).toUpperCase() + status.subscription.plan.slice(1) +
      " plan (expires " + (status.subscription.expires_at || "").slice(0, 10) + ")";
  } else {
    hint.textContent = status.credit_balance + " free credits remaining (" +
      status.free_credits_grant + " granted · 1 credit per report)";
  }
}

// ============================================================================
// NEW ASSESSMENT PAGE (PDF/TXT upload + Website URL crawl)
// ============================================================================
const newAssessmentForm = document.getElementById("new-assessment-form");
if (newAssessmentForm) {
  requireWorkspaceAuth();
  loadCreditsHint();

  const assessmentMsgEl = document.getElementById("assessment-message");
  function showAssessmentError(text) {
    if (!assessmentMsgEl) { alert(text); return; }
    assessmentMsgEl.textContent = text;
    assessmentMsgEl.className = "form-message show error";
    assessmentMsgEl.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function clearAssessmentError() {
    if (!assessmentMsgEl) return;
    assessmentMsgEl.textContent = "";
    assessmentMsgEl.className = "form-message";
  }
  let sourceType = "upload";
  let selectedFile = null;
  fillIndustrySelect(document.getElementById("industry"));
  const nameInputPrefill = document.getElementById("aname");
  const orgName = (getUserItem("organisation") || "").trim();
  if (nameInputPrefill && !nameInputPrefill.value && orgName) {
    nameInputPrefill.value = orgName + " Privacy Policy";
  }

  const uploadPanel = document.getElementById("source-upload-panel");
  const urlPanel = document.getElementById("source-url-panel");
  const dropzone = document.getElementById("assessment-dropzone");
  const fileInput = document.getElementById("assessment-file-input");
  const browseBtn = document.getElementById("browse-files-btn");
  const fileBox = document.getElementById("selected-file-box");
  const fileNameEl = document.getElementById("selected-file-name");
  const fileMetaEl = document.getElementById("selected-file-meta");

  const tabButtons = document.querySelectorAll("[data-source-tab]");
  for (let i = 0; i < tabButtons.length; i++) {
    tabButtons[i].addEventListener("click", function () {
      sourceType = this.getAttribute("data-source-tab");

      for (let j = 0; j < tabButtons.length; j++) {
        tabButtons[j].classList.remove("on");
      }
      this.classList.add("on");

      if (sourceType === "upload") {
        uploadPanel.classList.remove("hidden");
        urlPanel.classList.add("hidden");
      } else {
        uploadPanel.classList.add("hidden");
        urlPanel.classList.remove("hidden");
      }
    });
  }

  function showSelectedFile(file) {
    if (!file) return;
    const name = file.name.toLowerCase();

    if (!name.endsWith(".pdf") && !name.endsWith(".txt")) {
      showAssessmentError("Please select a PDF or TXT file.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      showAssessmentError("File must be 20 MB or smaller.");
      return;
    }

    selectedFile = file;
    if (fileNameEl) fileNameEl.textContent = file.name;
    if (fileMetaEl) fileMetaEl.textContent = (file.size / (1024 * 1024)).toFixed(2) + " MB · Ready";
    if (fileBox) fileBox.classList.remove("hidden");
  }

  if (browseBtn && fileInput) {
    browseBtn.addEventListener("click", function () {
      fileInput.click();
    });
    fileInput.addEventListener("change", function () {
      showSelectedFile(fileInput.files[0]);
    });
  }

  if (dropzone) {
    dropzone.addEventListener("dragover", function (event) {
      event.preventDefault();
      dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", function () {
      dropzone.classList.remove("is-dragover");
    });
    dropzone.addEventListener("drop", function (event) {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
      showSelectedFile(event.dataTransfer.files[0]);
    });
  }

  newAssessmentForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    const token = getAuthToken();
    if (!token) {
      showAssessmentError("Please log in first before running an assessment.");
      setTimeout(function () { window.location.href = "index.html"; }, 1200);
      return;
    }
    clearAssessmentError();

    const submitBtn = newAssessmentForm.querySelector('button[type="submit"]');
    const oldText = submitBtn ? submitBtn.textContent : "";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = sourceType === "upload" ? "Analyzing policy..." : "Crawling URL...";
    }

    try {
      let result = null;

      if (sourceType === "upload") {
        if (!selectedFile) {
          showAssessmentError("Please select a PDF or TXT file first.");
          return;
        }
        const formData = new FormData(newAssessmentForm);
        formData.set("file", selectedFile);
        result = await sendFormData("/assessments/upload", formData);
      } else {
        const urlInput = document.getElementById("url");
        const nameInput = document.getElementById("aname");
        const industrySelect = document.getElementById("industry");
        const sourceUrl = urlInput ? urlInput.value.trim() : "";

        if (!sourceUrl) {
          showAssessmentError("Please enter a website URL to assess.");
          return;
        }

        const pickedFrameworks = Array.from(
          newAssessmentForm.querySelectorAll('input[name="frameworks"]:checked')
        ).map(function (el) { return el.value; });

        result = await sendJson("/assessments/url", "POST", {
          source_url: sourceUrl,
          name: nameInput ? nameInput.value.trim() : "Website Privacy Policy",
          industry: industrySelect ? industrySelect.value : (getUserItem("industry") || ""),
          frameworks: pickedFrameworks
        });
      }

      if (!result || result._unauthorized) {
        if (result && result._unauthorized) {
          showAssessmentError("Session expired. Please log in again.");
          setTimeout(function () { window.location.href = "index.html"; }, 1200);
        } else if (result && result.detail) {
          const d = result.detail;
          showAssessmentError(typeof d === "string" ? d : (d.message || JSON.stringify(d)));
        }
        return;
      }

      if (result && result._payment_required) {
        const paid = await startReportPayment();
        if (paid) {
          // Credit is now available — resubmit the same assessment
          if (newAssessmentForm.requestSubmit) {
            newAssessmentForm.requestSubmit();
          }
        }
        return;
      }

      sessionStorage.setItem("latest_assessment", JSON.stringify(result));
      window.location.href = "assessment-report.html?id=" + encodeURIComponent(result.assessment.id);
    } catch (err) {
      showAssessmentError("Could not connect to the backend. Make sure the server is running.");
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = oldText;
      }
    }
  });
}

// ============================================================================
// SHARED TABLE RENDERERS
// ============================================================================
function renderRecentRows(tbody, rows) {
  if (!tbody) return;
  if (!rows || rows.length === 0) {
    tbody.innerHTML =
      '<tr><td colspan="5" class="muted">No assessments yet. Upload a privacy policy PDF or website URL to see results here.</td></tr>';
    return;
  }

  let html = "";
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const frameworks = (r.frameworks && r.frameworks.length)
      ? r.frameworks.map(formatFrameworkLabel).join(", ")
      : "General";
    const srcLabel = (r.source_type === "url") ? "URL" : (r.file_type || "file").toUpperCase();
    const meta = escapeHtml("#" + (r.assessment_no || r.id) + " · " + srcLabel + " · " + frameworks);
    html +=
      "<tr>" +
      "<td><strong>" + escapeHtml(r.name) + "</strong><small>" + meta + "</small></td>" +
      "<td>" + escapeHtml(r.display_date) + "</td>" +
      '<td><span class="' + getBadgeClass(r.overall_status) + '">' + escapeHtml(r.overall_status) + "</span></td>" +
      '<td class="coverage">' + r.coverage_percent + "%</td>" +
      '<td><a href="assessment-report.html?id=' + encodeURIComponent(r.id) + '">View &rarr;</a>' +
      ' &nbsp; <a href="#" data-dl-pdf="' + encodeURIComponent(r.id) + '" data-dl-seq="' + encodeURIComponent(r.assessment_no || r.id) + '" class="pdf-link">PDF &darr;</a>' +
      (document.body.getAttribute("data-page") === "assessment-history"
        ? ' &nbsp; <a href="#" data-del-assessment="' + encodeURIComponent(r.id) + '" data-del-name="' + escapeHtml(r.name) + '" style="color:#c0392b;">Delete</a>'
        : "") +
      "</td>" +
      "</tr>";
  }
  tbody.innerHTML = html;

  tbody.querySelectorAll("[data-dl-pdf]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      const id = this.getAttribute("data-dl-pdf");
      const seq = this.getAttribute("data-dl-seq") || id;
      downloadWithAuth("/assessments/" + id + "/report.pdf", "DRISHTI_Report_" + seq + ".pdf");
    });
  });

  tbody.querySelectorAll("[data-del-assessment]").forEach(function (link) {
    link.addEventListener("click", async function (event) {
      event.preventDefault();
      const id = this.getAttribute("data-del-assessment");
      const name = this.getAttribute("data-del-name") || "this assessment";
      if (!confirm("Permanently delete '" + name + "' and its findings? This cannot be undone.")) return;
      const res = await deleteJson("/assessments/" + id);
      if (res && !res._unauthorized) {
        loadHistoryPage();
      }
    });
  });
}

// ============================================================================
// HOME PAGE
// ============================================================================
async function loadHomePage() {
  if (!requireWorkspaceAuth()) return;
  loadBillingCard();

  const data = await getJson("/home/summary");
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

  const orgEl = document.getElementById("home-org");
  const greetingEl = document.getElementById("home-greeting");
  const heroTextEl = document.getElementById("home-hero-text");
  const lastDateEl = document.getElementById("home-last-date");
  const openCountEl = document.getElementById("home-open-count");
  const reviewListEl = document.getElementById("home-review-list");
  const recentBodyEl = document.getElementById("home-recent-body");

  if (data.user) {
    if (data.user.organisation) getUserStorage().setItem("organisation", data.user.organisation);
    if (data.user.full_name) getUserStorage().setItem("full_name", data.user.full_name);
    if (orgEl) orgEl.textContent = data.user.organisation || "Your Workspace";
    if (greetingEl) {
      const firstName = (data.user.full_name || "there").split(" ")[0];
      greetingEl.textContent = "Welcome back, " + firstName;
    }
  }

  if (heroTextEl) {
    if (data.total_assessments === 0) {
      heroTextEl.textContent = "Upload your first privacy policy PDF or website URL to extract evidence and generate a report.";
    } else {
      heroTextEl.textContent =
        "You have completed " + data.total_assessments + " assessment(s). Resolve " +
        data.open_checks_count + " open check(s) to keep work moving.";
    }
  }
  if (lastDateEl) {
    lastDateEl.textContent = data.last_assessment_date
      ? "Last assessment · " + data.last_assessment_date
      : "No assessments yet";
  }
  if (openCountEl) openCountEl.textContent = data.open_checks_count + " open checks";

  if (reviewListEl) {
    if (!data.needs_review || data.needs_review.length === 0) {
      reviewListEl.innerHTML =
        '<div class="review-item"><div><strong>No open review items yet</strong><small>Upload a document or URL to detect checks requiring review.</small></div></div>';
    } else {
      let html = "";
      for (let i = 0; i < data.needs_review.length; i++) {
        const item = data.needs_review[i];
        const location = item.page ? (" · Page " + item.page) : "";
        html +=
          '<div class="review-item">' +
          "<div><strong>" + escapeHtml(item.title) + "</strong>" +
          "<small>" + escapeHtml(item.assessment_name + " · " + item.framework_hint + location) + "</small></div>" +
          '<a href="assessment-report.html?id=' + encodeURIComponent(item.assessment_id) + '" class="btn">Review finding</a>' +
          "</div>";
      }
      reviewListEl.innerHTML = html;
    }
  }

  renderRecentRows(recentBodyEl, data.recent_assessments);
}

// ============================================================================
// DASHBOARD PAGE
// ============================================================================
function formatAiMarkdown(text) {
  return escapeHtml(String(text || ""))
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\n/g, "<br>");
}

function renderCoverageChart(svg, points) {
  if (!svg) return;
  if (!points || points.length === 0) {
    svg.innerHTML =
      '<text x="300" y="115" fill="#5b6b82" font-size="14" text-anchor="middle">Upload a document or URL to plot coverage over time</text>';
    return;
  }

  const width = 520;
  const startX = 60;
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  const coords = [];
  let circles = "";
  let labels = "";
  let singlePointLine = "";

  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    const x = points.length > 1 ? Math.round(startX + i * step) : 310;
    const y = Math.round(170 - (Math.max(0, Math.min(100, p.coverage_percent)) / 100) * 150);
    coords.push(x + "," + y);
    circles += '<circle cx="' + x + '" cy="' + y + '" r="' + (points.length === 1 ? 6 : 4) + '"/>';
    labels += '<text x="' + x + '" y="205">' + escapeHtml(p.label) + " (" + p.coverage_percent + "%)</text>";
  }

  // A lone point can't form a line — draw a dashed level guide so it doesn't
  // look like a rendering glitch.
  if (points.length === 1) {
    const y = Math.round(170 - (Math.max(0, Math.min(100, points[0].coverage_percent)) / 100) * 150);
    singlePointLine =
      '<line x1="44" y1="' + y + '" x2="590" y2="' + y + '" stroke="#2f5a8a" stroke-width="1.5" stroke-dasharray="6 5" opacity="0.5"/>';
  }

  svg.innerHTML =
    '<g stroke="#e1e6ee" stroke-width="1">' +
    '<line x1="44" y1="20" x2="590" y2="20"/>' +
    '<line x1="44" y1="58" x2="590" y2="58"/>' +
    '<line x1="44" y1="95" x2="590" y2="95"/>' +
    '<line x1="44" y1="133" x2="590" y2="133"/>' +
    '<line x1="44" y1="170" x2="590" y2="170"/>' +
    "</g>" +
    '<g fill="#5b6b82" font-size="11" text-anchor="end">' +
    '<text x="38" y="24">100%</text>' +
    '<text x="38" y="62">75%</text>' +
    '<text x="38" y="99">50%</text>' +
    '<text x="38" y="137">25%</text>' +
    '<text x="38" y="174">0%</text>' +
    "</g>" +
    singlePointLine +
    '<polyline fill="none" stroke="#2f5a8a" stroke-width="2.5" points="' + coords.join(" ") + '"/>' +
    '<g fill="#2f5a8a">' + circles + "</g>" +
    '<g fill="#5b6b82" font-size="11" text-anchor="middle">' + labels + "</g>";
}

async function loadDashboardPage() {
  if (!requireWorkspaceAuth()) return;

  const frameworkSelect = document.getElementById("dashboard-framework-filter");
  const dateSelect = document.getElementById("dashboard-date-filter");
  const framework = frameworkSelect ? frameworkSelect.value : "all";
  const dateRange = dateSelect ? dateSelect.value : "all";
  const params = [];
  if (framework && framework !== "all") {
    params.push("framework=" + encodeURIComponent(framework));
  }
  if (dateRange && dateRange !== "all") {
    params.push("date_range=" + encodeURIComponent(dateRange));
  }
  const query = params.length ? "?" + params.join("&") : "";
  const data = await getJson("/dashboard/summary" + query);
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

  const totalEl = document.getElementById("dash-total");
  const totalSubEl = document.getElementById("dash-total-sub");
  const avgEl = document.getElementById("dash-avg-coverage");
  const avgSubEl = document.getElementById("dash-avg-sub");
  const manualEl = document.getElementById("dash-manual");
  const manualSubEl = document.getElementById("dash-manual-sub");
  const addrEl = document.getElementById("dash-addressed");
  const addrSubEl = document.getElementById("dash-addressed-sub");
  const updatedEl = document.getElementById("dash-updated");
  const catBoxEl = document.getElementById("dash-categories");
  const chartEl = document.getElementById("dash-chart");
  const recentBodyEl = document.getElementById("dash-recent-body");

  if (totalEl) totalEl.textContent = data.total_assessments;
  if (totalSubEl) totalSubEl.textContent = data.total_assessments === 0 ? "Upload a policy to start" : "Completed assessments";
  if (avgEl) avgEl.textContent = data.average_coverage + "%";
  if (avgSubEl) avgSubEl.textContent = data.total_assessments === 0 ? "No data yet" : "Across " + data.total_assessments + " assessment(s)";
  if (manualEl) manualEl.textContent = String(data.pending_manual_review).padStart(2, "0");
  if (manualSubEl) manualSubEl.textContent = "Across " + data.manual_review_assessments + " assessment(s)";
  if (addrEl) addrEl.textContent = data.addressed_findings;
  if (addrSubEl) addrSubEl.textContent = "Of " + data.total_checks + " identified checks";
  if (updatedEl) updatedEl.textContent = "Updated just now";

  if (catBoxEl) {
    if (!data.category_coverage || data.category_coverage.length === 0) {
      catBoxEl.innerHTML = '<p class="muted">No category coverage yet. Upload a PDF/TXT or crawl a URL first.</p>';
    } else {
      let html = "";
      for (let i = 0; i < data.category_coverage.length; i++) {
        const c = data.category_coverage[i];
        html +=
          '<div class="bar-row">' +
          '<div class="top"><span>' + escapeHtml(c.category) + "</span><b>" + c.coverage_percent + "%</b></div>" +
          '<div class="progress"><div style="width:' + c.coverage_percent + '%"></div></div>' +
          "</div>";
      }
      catBoxEl.innerHTML = html;
    }
  }

  renderCoverageChart(chartEl, data.coverage_over_time);
  renderRecentRows(recentBodyEl, data.recent_assessments);
}

// ============================================================================
// ASSESSMENT HISTORY PAGE
// ============================================================================
async function loadHistoryPage() {
  const tbody = document.getElementById("history-tbody");
  const countEl = document.getElementById("history-count");
  const form = document.getElementById("history-filter-form");
  if (!tbody || !requireWorkspaceAuth()) return;

  const qs = form ? new URLSearchParams(new FormData(form)).toString() : "";
  const data = await getJson("/assessments" + (qs ? "?" + qs : ""));
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    return;
  }

  if (countEl) {
    countEl.textContent = data.total + " assessment(s) found";
  }
  renderRecentRows(tbody, data.assessments);
}

const historyFilterForm = document.getElementById("history-filter-form");
if (historyFilterForm) {
  const params = new URLSearchParams(window.location.search);
  const searchQuery = params.get("q");
  const searchInput = historyFilterForm.querySelector('input[name="q"]');
  if (searchInput && searchQuery) {
    searchInput.value = searchQuery;
  }

  loadHistoryPage();

  historyFilterForm.addEventListener("change", loadHistoryPage);
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      clearTimeout(searchInput._debounce);
      searchInput._debounce = setTimeout(loadHistoryPage, 250);
    });
  }
}

// ============================================================================
// ASSESSMENT REPORT PAGE
// ============================================================================
async function loadAssessmentReportPage() {
  const params = new URLSearchParams(window.location.search);
  const assessmentId = params.get("id");
  const titleEl = document.getElementById("report-title");
  if (!titleEl) return;

  if (!requireWorkspaceAuth()) return;

  if (!assessmentId) {
    titleEl.textContent = "No assessment selected";
    document.getElementById("report-subtitle").textContent = "Choose an assessment from your history or upload a new document.";
    const emptyFindings = document.getElementById("report-findings-list");
    if (emptyFindings) emptyFindings.innerHTML = '<p class="muted">Open an assessment from Dashboard or History to view findings.</p>';
    return;
  }

  const data = await getJson("/assessments/" + encodeURIComponent(assessmentId));
  if (!data || data._unauthorized) {
    if (data && data._unauthorized) window.location.href = "index.html";
    titleEl.textContent = "Could not load assessment";
    const failFindings = document.getElementById("report-findings-list");
    if (failFindings) failFindings.innerHTML = '<p class="muted">The report could not be loaded. Try Dashboard or Assessment history.</p>';
    return;
  }

  const a = data.assessment;
  const fwResults = data.framework_results || [];
  const findings = data.findings || [];

  document.getElementById("report-eyebrow").textContent = "Assessment #" + (a.assessment_no || a.id);
  titleEl.textContent = a.name;
  document.getElementById("report-subtitle").textContent =
    (data.owner && data.owner.organisation ? data.owner.organisation + " · " : "") +
    a.display_date + " · " + ((a.frameworks || []).map(formatFrameworkLabel).join(", ") || "All active frameworks");

  document.getElementById("rep-addressed").textContent = a.addressed_count;
  document.getElementById("rep-partial").textContent = a.partial_count;
  document.getElementById("rep-missing").textContent = a.not_identified_count;
  document.getElementById("rep-manual").textContent = a.manual_review_count;

  document.getElementById("report-doc-label").textContent = "DRISHTI_Report_" + (a.assessment_no || a.id) + ".pdf";
  document.getElementById("report-coverage-pill").textContent = a.coverage_percent + "% coverage";
  document.getElementById("paper-title").textContent = a.name;
  document.getElementById("paper-ref").textContent = "ID #" + (a.assessment_no || a.id) + " / " + a.display_date + " / " + (a.source_url || a.filename);
  document.getElementById("paper-coverage").textContent = a.coverage_percent + "%";
  document.getElementById("paper-overall-status").textContent = a.overall_status;
  document.getElementById("paper-check-counts").textContent =
    a.total_checks + " checks evaluated · " + a.addressed_count + " addressed + " + a.partial_count + " partial";

  document.getElementById("det-source").textContent = a.source_url || a.filename;
  document.getElementById("det-type").textContent = a.source_type === "url" ? "Website URL Crawl" : (a.file_type || "PDF").toUpperCase() + " Upload";
  document.getElementById("det-frameworks").textContent = (a.frameworks || []).map(formatFrameworkLabel).join(", ") || "—";
  document.getElementById("det-industry").textContent = a.industry || "—";
  document.getElementById("det-owner").textContent = (data.owner && data.owner.full_name) ? data.owner.full_name : "—";
  document.getElementById("det-email").textContent = formatEmailStatus(a.email_status);

  const emailBanner = document.getElementById("report-email-banner");
  if (emailBanner) {
    emailBanner.textContent = "Email status: " + formatEmailStatus(a.email_status);
    emailBanner.classList.remove("hidden");
  }

  // Buttons
  const pdfBtn = document.getElementById("report-download-pdf-btn");
  if (pdfBtn) {
    pdfBtn.onclick = function () {
      downloadWithAuth("/assessments/" + a.id + "/report.pdf", "DRISHTI_Report_" + (a.assessment_no || a.id) + ".pdf");
    };
  }
  const srcBtn = document.getElementById("report-download-source-btn");
  if (srcBtn && a.has_source_file) {
    srcBtn.classList.remove("hidden");
    srcBtn.onclick = function () {
      downloadWithAuth("/assessments/" + a.id + "/source-file", a.filename);
    };
  }
  const delBtn = document.getElementById("report-delete-btn");
  if (delBtn) {
    delBtn.classList.remove("hidden");
    delBtn.onclick = async function () {
      if (!confirm("Permanently delete '" + a.name + "' and its findings? This cannot be undone.")) return;
      const res = await deleteJson("/assessments/" + a.id);
      if (res && !res._unauthorized) {
        window.location.href = "assessment-history.html";
      }
    };
  }

  // Per-framework breakdown
  const fwGrid = document.getElementById("report-frameworks-grid");
  if (fwGrid) {
    if (!fwResults.length) {
      fwGrid.innerHTML = '<p class="muted">No framework breakdown stored for this assessment.</p>';
    } else {
      fwGrid.innerHTML = fwResults.map(function (fw) {
        return (
          '<div class="card">' +
            '<div class="eyebrow">' + escapeHtml(fw.framework_key) + "</div>" +
            "<h3>" + escapeHtml(fw.framework_name) + "</h3>" +
            '<div class="coverage-box" style="margin:8px 0;">' +
              '<span class="big" style="font-size:24px;">' + fw.coverage_percent + "%</span>" +
              '<div><span class="' + getBadgeClass(fw.overall_status) + '">' + escapeHtml(fw.overall_status) + "</span>" +
              '<br><small class="muted">' + fw.addressed_count + "/" + fw.total_checks + " addressed</small></div>" +
            "</div>" +
            '<p class="small muted">' + escapeHtml(fw.summary_note || "") + "</p>" +
          "</div>"
        );
      }).join("");
    }
  }

  // Detailed findings
  const findingsList = document.getElementById("report-findings-list");
  if (findingsList) {
    if (!findings.length) {
      findingsList.innerHTML = '<p class="muted">No findings generated (no active clauses matched).</p>';
    } else {
      findingsList.innerHTML = findings.map(function (f) {
        const loc = (f.page_no ? "Page " + f.page_no : "Full document") +
          (f.section_no ? " · " + escapeHtml(f.section_no) : "");
        return (
          '<div class="finding">' +
            '<div class="top"><strong>' + escapeHtml(f.title || f.category) + "</strong>" +
            '<span class="' + getBadgeClass(f.status) + '">' + escapeHtml(f.status) + "</span></div>" +
            '<div class="page">' + escapeHtml(f.framework_hint || "") + " · " + loc + "</div>" +
            "<p><b>" + escapeHtml(f.evidence_text || "") + "</b></p>" +
            (f.explanation ? '<p class="small muted">' + escapeHtml(f.explanation) + "</p>" : "") +
            (f.gap_description ? '<p class="gap">Gap: ' + escapeHtml(f.gap_description) + "</p>" : "") +
            (f.recommendation ? "<p>Recommendation: " + escapeHtml(f.recommendation) + "</p>" : "") +
          "</div>"
        );
      }).join("");
    }
  }

  // Authorities (MeitY) & Proposed Legislation (Digital India)
  function renderRefBox(elId, notes) {
    const box = document.getElementById(elId);
    if (!box) return;
    if (!notes || !notes.length) {
      box.innerHTML = "<p>No reference notes attached for this assessment.</p>";
      return;
    }
    box.innerHTML = notes.map(function (n) {
      const docs = (n.documents || []).map(function (d) {
        return "<li>" + escapeHtml(d.name) + " <span class='muted'>(" + escapeHtml(d.type) + ")</span></li>";
      }).join("");
      return (
        "<p><strong>" + escapeHtml(n.framework_name) + "</strong> &middot; " + escapeHtml(n.status) + "</p>" +
        "<p>" + escapeHtml(n.note) + "</p>" +
        (docs ? "<ul style='margin:6px 0 0 18px;'>" + docs + "</ul>" : "")
      );
    }).join("");
  }

  renderRefBox("report-authorities-box", data.authority_notes);
  renderRefBox("report-proposed-box", data.proposed_notes);
}

// Route page initializers
const currentPage = document.body.getAttribute("data-page");
if (currentPage === "home") {
  loadHomePage();
}
if (currentPage === "assessment-report") {
  loadAssessmentReportPage();
}

const dashboardFilterForm = document.getElementById("dashboard-filter-form");
if (dashboardFilterForm) {
  loadDashboardPage();
  dashboardFilterForm.addEventListener("change", loadDashboardPage);
}

// AI Suggestions page: clickable prompt chips and question form
const aiChatForm = document.getElementById("ai-chat-form");
if (aiChatForm) {
  const questionInput = document.getElementById("ai-question-input");
  const chips = document.querySelectorAll("[data-prompt]");
  const assessSelect = document.getElementById("ai-assessment-select");
  const titleEl = document.getElementById("ai-assessment-title");
  const metaEl = document.getElementById("ai-assessment-meta");
  const threadEl = document.getElementById("ai-chat-thread");
  const evidenceBodyEl = document.getElementById("ai-evidence-body");
  const referencesBodyEl = document.getElementById("ai-references-body");
  const reportLinkEl = document.getElementById("ai-report-link");

  for (let i = 0; i < chips.length; i++) {
    chips[i].addEventListener("click", function () {
      questionInput.value = this.getAttribute("data-prompt");
      questionInput.focus();
    });
  }

  function renderAiContextSidebar(assessment, findings, clauses) {
    if (assessment) {
      if (titleEl) titleEl.textContent = assessment.name;
      if (metaEl) {
        const fws = (assessment.frameworks || []).join(", ") || "DRISHTI";
        metaEl.textContent = fws + " · " + (assessment.coverage_percent ?? 0) + "% coverage · " + (assessment.page_count || 0) + " pages";
      }
      if (reportLinkEl) reportLinkEl.href = "assessment-report.html?id=" + encodeURIComponent(assessment.id);
    }

    if (evidenceBodyEl) {
      if (findings && findings.length) {
        const f = findings[0];
        evidenceBodyEl.innerHTML =
          '<div class="eyebrow eyebrow-muted">Top related finding</div>' +
          '<h3 class="mt-xs mb-xs">' + escapeHtml(f.title || f.category) + "</h3>" +
          '<span class="' + getBadgeClass(f.status) + '">' + escapeHtml(f.status) + "</span>" +
          '<div class="kv mt-md"><small>Location</small><b>' + (f.page_no ? "Page " + f.page_no : "Full document") + (f.section_no ? " · " + escapeHtml(f.section_no) : "") + "</b></div>" +
          '<p class="small muted mt-xs">' + escapeHtml(f.evidence_text || f.gap_description || "") + "</p>";
      } else {
        evidenceBodyEl.innerHTML = '<p class="small muted">No matching findings loaded yet.</p>';
      }
    }

    if (referencesBodyEl) {
      if (clauses && clauses.length) {
        referencesBodyEl.innerHTML = clauses.slice(0, 4).map(function (c) {
          return '<div class="kv"><b>' + escapeHtml((c.framework_name || "Regulation") + " · " + (c.clause_no || "Clause")) + "</b><small>" + escapeHtml((c.clause || "").slice(0, 140)) + "</small></div>";
        }).join("");
      } else {
        referencesBodyEl.innerHTML = '<p class="small muted">Matched statutory clauses will appear here.</p>';
      }
    }
  }

  // ---- Chat rendering helpers (shared by live responses and loaded history) ----
  const AI_WELCOME_HTML =
    '<div class="chat-ai">' +
      '<div class="eyebrow eyebrow-muted">DRISHTI AI &middot; Evidence-linked assistant</div>' +
      "<h3>Ask about your assessment findings</h3>" +
      '<p class="answer-text">I only answer questions about your DRISHTI privacy policy assessments, compliance gaps, and Indian regulatory requirements (DPDP Act, IT Rules, CERT-In, MeitY, Digital India).</p>' +
    "</div>";

  function aiBubbleTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
  }

  function appendUserBubble(text, timeStr) {
    if (!threadEl) return;
    threadEl.insertAdjacentHTML("beforeend",
      '<div class="chat-user"><small>You' + (timeStr ? " · " + escapeHtml(timeStr) : "") + "</small><p>" + escapeHtml(text) + "</p></div>");
  }

  function assistantBubbleHtml(msg) {
    let stepsHtml = "";
    if (msg.steps && msg.steps.length) {
      stepsHtml =
        '<div class="steps-label">Suggested next steps</div><ul>' +
        msg.steps.map(function (s) { return "<li>" + escapeHtml(s) + "</li>"; }).join("") +
        "</ul>";
    }
    const refsHtml = (msg.references && msg.references.length)
      ? '<div class="references">' +
        msg.references.map(function (r) { return '<span class="ref-chip">' + escapeHtml(r) + "</span>"; }).join("") +
        "</div>"
      : "";
    const time = aiBubbleTime(msg.created_at);
    return (
      '<div class="chat-ai">' +
        '<div class="eyebrow eyebrow-muted">DRISHTI AI' + (time ? " · " + escapeHtml(time) : "") +
          " · " + (msg.in_scope === false ? "Scope guard" : "Evidence-linked response") + "</div>" +
        "<h3>" + escapeHtml(msg.headline || "Response") + "</h3>" +
        '<p class="answer-text">' + formatAiMarkdown(msg.answer || msg.content || "") + "</p>" +
        stepsHtml + refsHtml +
      "</div>"
    );
  }

  function scrollChatBottom() {
    if (threadEl) threadEl.scrollTop = threadEl.scrollHeight;
  }

  async function loadAiHistory(assessmentId) {
    if (!threadEl) return;
    const hist = await getJson("/ai/history" + (assessmentId ? "?assessment_id=" + assessmentId : ""));
    if (!hist || hist._unauthorized) return;
    const msgs = hist.messages || [];
    if (!msgs.length) {
      threadEl.innerHTML = AI_WELCOME_HTML;
      return;
    }
    const noticeHtml =
      '<div class="chat-resume-note">Resumed your previous conversation. ' +
      '<button type="button" id="ai-clear-chat" class="linklike">Start fresh</button></div>';
    threadEl.innerHTML = noticeHtml + msgs.map(function (m) {
      if (m.role === "user") {
        return '<div class="chat-user"><small>You' + (aiBubbleTime(m.created_at) ? " · " + escapeHtml(aiBubbleTime(m.created_at)) : "") +
          "</small><p>" + escapeHtml(m.content) + "</p></div>";
      }
      return assistantBubbleHtml({
        headline: m.headline, answer: m.content, in_scope: m.in_scope,
        steps: m.steps, references: m.references, created_at: m.created_at
      });
    }).join("");
    const clearBtn = document.getElementById("ai-clear-chat");
    if (clearBtn) {
      clearBtn.onclick = async function () {
        await sendJson("/ai/history" + (assessmentId ? "?assessment_id=" + assessmentId : ""), "DELETE");
        threadEl.innerHTML = AI_WELCOME_HTML;
      };
    }
    scrollChatBottom();
    // Re-scroll after paint in case layout shifted
    requestAnimationFrame(scrollChatBottom);
  }

  (async function () {
    if (!requireWorkspaceAuth()) return;

    const listData = await getJson("/assessments");
    if (!listData || listData._unauthorized) return;

    const items = listData.assessments || [];
    const params = new URLSearchParams(window.location.search);
    const urlId = params.get("id");

    if (assessSelect) {
      if (items.length) {
        assessSelect.innerHTML = items.map(function (a) {
          return '<option value="' + a.id + '">' + escapeHtml(a.name) + "</option>";
        }).join("");
        if (urlId) assessSelect.value = urlId;
      } else {
        assessSelect.innerHTML = '<option value="">No assessments uploaded yet</option>';
      }
    }

    const activeId = (assessSelect && assessSelect.value) || (items[0] && items[0].id);
    if (activeId) {
      const detail = await getJson("/assessments/" + activeId);
      if (detail && !detail._unauthorized) {
        renderAiContextSidebar(detail.assessment, detail.findings || [], []);
      }
      loadAiHistory(activeId);
    } else {
      loadAiHistory(null);
    }
  })();

  if (assessSelect) {
    assessSelect.addEventListener("change", async function () {
      if (!assessSelect.value) return;
      const detail = await getJson("/assessments/" + assessSelect.value);
      if (detail && !detail._unauthorized) {
        renderAiContextSidebar(detail.assessment, detail.findings || [], []);
      }
      loadAiHistory(parseInt(assessSelect.value, 10) || null);
    });
  }

  aiChatForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!requireWorkspaceAuth()) return;

    const question = questionInput.value.trim();
    if (!question) {
      alert("Please enter a question first.");
      return;
    }

    const selectedId = assessSelect ? parseInt(assessSelect.value, 10) : NaN;
    const nowTime = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });

    appendUserBubble(question, nowTime);
    if (threadEl) {
      threadEl.insertAdjacentHTML("beforeend",
        '<div class="chat-ai" id="ai-thinking"><div class="eyebrow eyebrow-muted">DRISHTI AI</div>' +
        '<p class="answer-text" style="color:var(--muted);">Thinking…</p></div>');
      scrollChatBottom();
    }
    questionInput.value = "";

    const submitBtn = aiChatForm.querySelector('button[type="submit"]');
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Thinking...";
    }

    try {
      const res = await sendJson("/ai/ask", "POST", {
        question: question,
        assessment_id: isNaN(selectedId) ? null : selectedId
      });
      const thinkingEl = document.getElementById("ai-thinking");
      if (thinkingEl) thinkingEl.remove();
      if (!res) return;
      if (res._unauthorized) return;

      if (res._payment_required) {
        if (threadEl) {
          threadEl.insertAdjacentHTML("beforeend",
            '<div class="chat-ai"><div class="eyebrow eyebrow-muted">DRISHTI AI</div>' +
            "<h3>You're out of credits</h3>" +
            '<p class="answer-text">Sorry, you\'ve used all your credits. Subscribe to a plan to keep asking questions and generating reports.</p>' +
            '<button type="button" id="ai-view-plans" class="btn btn-primary btn-sm" style="margin-top:6px;">View plans</button>' +
            "</div>");
          const plansBtn = document.getElementById("ai-view-plans");
          if (plansBtn) plansBtn.onclick = function () { startSubscriptionCheckout(); };
          scrollChatBottom();
        }
        return;
      }

      if (threadEl) {
        threadEl.insertAdjacentHTML("beforeend", assistantBubbleHtml({
          headline: res.headline,
          answer: res.answer,
          in_scope: res.in_scope,
          steps: res.steps,
          references: res.references
        }));
        scrollChatBottom();
      }

      if (res.in_scope) {
        renderAiContextSidebar(res.assessment, res.findings, res.clauses);
      }
    } finally {
      const leftover = document.getElementById("ai-thinking");
      if (leftover) leftover.remove();
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Send ↑";
      }
    }
  });
}

// Legal Consultation page: advisor card selection, request form, history
const consultationForm = document.getElementById("consultation-form");
if (consultationForm) {
  const advisorSelect = document.getElementById("adv");
  const assessmentSelect = document.getElementById("rel");
  const advisorGrid = document.getElementById("advisor-cards-grid");
  const historyList = document.getElementById("consultation-history-list");
  const latestReportBtn = document.getElementById("latest-legal-report-btn");
  const slotPicker = document.getElementById("slot-picker");
  const slotIdInput = document.getElementById("slot-id-input");
  const prefDateInput = document.getElementById("pref-date-input");
  const slotLabelInput = document.getElementById("slot-label-input");

  // ---- Slot picker state ----
  const picker = { advisorId: null, month: new Date(), date: null, slots: [] };

  function pickerMonthKey() {
    return picker.month.getFullYear() + "-" + String(picker.month.getMonth() + 1).padStart(2, "0");
  }
  function pickerMonthLabel() {
    return picker.month.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  }
  function fmtSlotDate(iso) {
    const todayIso = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    const d = new Date(iso + "T00:00:00");
    const base = d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", weekday: "short" });
    if (iso === todayIso) return "Today · " + base;
    const tmrwParts = todayIso.split("-").map(Number);
    const tmrwIso = new Date(Date.UTC(tmrwParts[0], tmrwParts[1] - 1, tmrwParts[2] + 1)).toISOString().slice(0, 10);
    if (iso === tmrwIso) return "Tomorrow · " + base;
    return base;
  }

  function clearSlotSelection() {
    picker.date = null;
    if (slotIdInput) slotIdInput.value = "";
    if (prefDateInput) prefDateInput.value = "";
    if (slotLabelInput) slotLabelInput.value = "";
  }

  function renderSlotPicker() {
    if (!slotPicker) return;
    if (!picker.advisorId) {
      slotPicker.innerHTML = '<p class="small muted">Select an advisor to see published availability.</p>';
      return;
    }
    const dates = {};
    picker.slots.forEach(function (s) { (dates[s.date] = dates[s.date] || []).push(s); });
    const dateList = Object.keys(dates).sort();

    let html =
      '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
        '<button type="button" class="btn btn-sm" data-slot-nav="-1">&larr;</button>' +
        "<strong>" + escapeHtml(pickerMonthLabel()) + "</strong>" +
        '<button type="button" class="btn btn-sm" data-slot-nav="1">&rarr;</button>' +
      "</div>";

    if (!dateList.length) {
      html += '<p class="small muted">No published slots this month. Try another month.</p>';
    } else {
      if (!picker.date || !dates[picker.date]) picker.date = dateList[0];
      html += '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;">' +
        dateList.map(function (d) {
          const active = d === picker.date;
          return '<button type="button" class="btn btn-sm" data-slot-date="' + d + '" style="' +
            (active ? "background:#162d4c;color:#fff;border-color:#162d4c;" : "") + '">' +
            escapeHtml(fmtSlotDate(d)) + "</button>";
        }).join("") + "</div>";
      html += '<div style="display:flex;flex-wrap:wrap;gap:6px;">' +
        (dates[picker.date] || []).map(function (s) {
          const sel = slotIdInput && String(slotIdInput.value) === String(s.id);
          return '<button type="button" class="btn btn-sm" data-slot-id="' + s.id + '" data-slot-date="' + s.date +
            '" data-slot-label="' + escapeHtml(s.label) + '" style="' +
            (sel ? "background:#1e7a4f;color:#fff;border-color:#1e7a4f;" : "") + '">' +
            escapeHtml(s.label) + "</button>";
        }).join("") + "</div>";
    }
    slotPicker.innerHTML = html;

    slotPicker.querySelectorAll("[data-slot-nav]").forEach(function (b) {
      b.onclick = function () {
        picker.month = new Date(picker.month.getFullYear(), picker.month.getMonth() + parseInt(b.getAttribute("data-slot-nav"), 10), 1);
        clearSlotSelection();
        loadPickerSlots();
      };
    });
    slotPicker.querySelectorAll("[data-slot-date]").forEach(function (b) {
      b.onclick = function () {
        picker.date = b.getAttribute("data-slot-date");
        renderSlotPicker();
      };
    });
    slotPicker.querySelectorAll("[data-slot-id]").forEach(function (b) {
      b.onclick = function () {
        if (slotIdInput) slotIdInput.value = b.getAttribute("data-slot-id");
        if (prefDateInput) prefDateInput.value = b.getAttribute("data-slot-date");
        if (slotLabelInput) slotLabelInput.value = b.getAttribute("data-slot-label");
        renderSlotPicker();
      };
    });
  }

  async function loadPickerSlots() {
    if (!slotPicker || !picker.advisorId) return;
    const tzEl = document.getElementById("tz");
    const tz = (tzEl && tzEl.value) || "Asia/Kolkata";
    const data = await getJson("/advisors/" + picker.advisorId + "/slots?month=" + pickerMonthKey() + "&tz=" + encodeURIComponent(tz));
    picker.slots = (data && data.slots) || [];
    renderSlotPicker();
  }

  function onAdvisorChanged(advisorId) {
    picker.advisorId = advisorId ? String(advisorId) : null;
    picker.month = new Date();
    picker.date = null;
    clearSlotSelection();
    if (!picker.advisorId) {
      renderSlotPicker();
      return;
    }
    slotPicker.innerHTML = '<p class="small muted">Loading availability...</p>';
    loadPickerSlots();
  }

  // Reschedule modal: pick a new slot for an existing consultation.
  const RESCHED_MODAL_HTML =
    '<div id="resched-modal" class="plan-modal hidden">' +
      '<div class="plan-modal-box" style="max-width:520px;">' +
        "<h2>Reschedule consultation</h2>" +
        '<p class="small muted" id="resched-modal-sub">Choose a new published slot. You get 1 free reschedule at least 48 hours before the meeting; after that, please cancel and book a new slot.</p>' +
        '<div id="resched-slot-picker"></div>' +
        '<div class="button-row" style="margin-top:14px;">' +
          '<button type="button" id="resched-confirm" class="btn btn-primary">Confirm new slot</button>' +
          '<button type="button" id="resched-cancel" class="btn">Cancel</button>' +
        "</div>" +
      "</div>" +
    "</div>";

  function ensureReschedModal() {
    let modal = document.getElementById("resched-modal");
    if (!modal) {
      document.body.insertAdjacentHTML("beforeend", RESCHED_MODAL_HTML);
      modal = document.getElementById("resched-modal");
    }
    return modal;
  }

  // Returns {slot_id, date, label} or null.
  function pickRescheduleSlot(consult) {
    const modal = ensureReschedModal();
    const pickerEl = document.getElementById("resched-slot-picker");
    const sub = document.getElementById("resched-modal-sub");
    const state = { advisorId: consult.advisor_id, month: new Date(), date: null, slots: [], chosen: null };

    function monthKey() { return state.month.getFullYear() + "-" + String(state.month.getMonth() + 1).padStart(2, "0"); }
    function monthLabel() { return state.month.toLocaleDateString("en-IN", { month: "long", year: "numeric" }); }

    function render() {
      const dates = {};
      state.slots.forEach(function (s) { (dates[s.date] = dates[s.date] || []).push(s); });
      const dateList = Object.keys(dates).sort();
      let html =
        '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
          '<button type="button" class="btn btn-sm" data-nav="-1">&larr;</button>' +
          "<strong>" + escapeHtml(monthLabel()) + "</strong>" +
          '<button type="button" class="btn btn-sm" data-nav="1">&rarr;</button>' +
        "</div>";
      if (!dateList.length) {
        html += '<p class="small muted">No available slots this month.</p>';
      } else {
        if (!state.date || !dates[state.date]) state.date = dateList[0];
        html += '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;">' +
          dateList.map(function (d) {
            return '<button type="button" class="btn btn-sm" data-date="' + d + '">' + escapeHtml(fmtSlotDate(d)) + "</button>";
          }).join("") + "</div>";
        html += '<div style="display:flex;flex-wrap:wrap;gap:6px;">' +
          (dates[state.date] || []).map(function (s) {
            const sel = state.chosen && state.chosen.id === s.id;
            return '<button type="button" class="btn btn-sm" data-slot="' + s.id + '" data-date="' + s.date +
              '" data-label="' + escapeHtml(s.label) + '" style="' +
              (sel ? "background:#1e7a4f;color:#fff;border-color:#1e7a4f;" : "") + '">' +
              escapeHtml(s.label) + "</button>";
          }).join("") + "</div>";
      }
      pickerEl.innerHTML = html;
      pickerEl.querySelectorAll("[data-nav]").forEach(function (b) {
        b.onclick = function () {
          state.month = new Date(state.month.getFullYear(), state.month.getMonth() + parseInt(b.getAttribute("data-nav"), 10), 1);
          state.chosen = null;
          load();
        };
      });
      pickerEl.querySelectorAll("[data-date]").forEach(function (b) {
        b.onclick = function () { state.date = b.getAttribute("data-date"); render(); };
      });
      pickerEl.querySelectorAll("[data-slot]").forEach(function (b) {
        b.onclick = function () {
          state.chosen = { id: parseInt(b.getAttribute("data-slot"), 10), date: b.getAttribute("data-date"), label: b.getAttribute("data-label") };
          render();
        };
      });
    }

    async function load() {
      pickerEl.innerHTML = '<p class="small muted">Loading availability...</p>';
      const data = await getJson("/advisors/" + state.advisorId + "/slots?month=" + monthKey());
      state.slots = (data && data.slots) || [];
      render();
    }

    return new Promise(function (resolve) {
      function done(val) {
        modal.classList.add("hidden");
        document.getElementById("resched-confirm").onclick = null;
        document.getElementById("resched-cancel").onclick = null;
        resolve(val);
      }
      document.getElementById("resched-confirm").onclick = function () {
        done(state.chosen);
      };
      document.getElementById("resched-cancel").onclick = function () { done(null); };
      modal.classList.remove("hidden");
      load();
    });
  }

  async function doReschedule(consult) {
    const chosen = await pickRescheduleSlot(consult);
    if (!chosen) return;
    const res = await sendJson("/consultations/" + consult.id + "/reschedule", "POST", { slot_id: chosen.id });
    if (!res || res._unauthorized) return;
    if (res.payment_required) {
      const paid = await payForConsultation(res);
      if (paid) alert("Reschedule fee paid — your consultation has been moved.");
      else alert("Reschedule payment was not completed. Your consultation is unchanged.");
    } else {
      alert(res.message || "Consultation rescheduled.");
    }
    await loadConsultationHistory();
  }

  function selectAdvisor(advisorId) {
    if (advisorSelect) advisorSelect.value = String(advisorId);
    onAdvisorChanged(advisorId);
    const cards = document.querySelectorAll(".advisor[data-advisor-id]");
    for (let i = 0; i < cards.length; i++) {
      const card = cards[i];
      const btn = card.querySelector(".select-advisor-btn");
      if (card.getAttribute("data-advisor-id") === String(advisorId)) {
        card.classList.add("is-selected");
        if (btn) btn.innerHTML = "Selected advisor &#10003;";
      } else {
        card.classList.remove("is-selected");
        if (btn) btn.innerHTML = "View availability &rarr;";
      }
    }
  }

  function statusLabel(c) {
    if (c.status === "awaiting_payment") return "PAYMENT PENDING";
    return String(c.status || "").toUpperCase();
  }

  function paymentBadge(c) {
    if (c.paid_amount > 0) return " · Paid " + formatINR(c.paid_amount);
    if (c.fee_amount > 0) return " · Free (plan)";
    return "";
  }

  function consultationActions(c) {
    const parts = [];
    if (c.status === "awaiting_payment") {
      parts.push('<button type="button" class="btn btn-sm btn-primary" data-pay="' + c.id + '">Complete payment</button>');
      parts.push('<button type="button" class="btn btn-sm" data-cancel="' + c.id + '">Cancel</button>');
    } else if (c.status === "requested") {
      parts.push('<button type="button" class="btn btn-sm" data-cancel="' + c.id + '">Cancel request</button>');
    } else if (c.status === "scheduled") {
      if (c.pending_reschedule && c.pending_reschedule.requested_by === "advisor") {
        const pr = c.pending_reschedule;
        const when = pr.scheduled_at ? new Date(pr.scheduled_at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
        parts.push('<span class="small" style="color:#7a4a00;">Advisor proposes: ' + escapeHtml(when + " " + (pr.time_slot || "")) + "</span>");
        parts.push('<button type="button" class="btn btn-sm btn-primary" data-resched-accept="' + c.id + '">Accept</button>');
        parts.push('<button type="button" class="btn btn-sm" data-resched-decline="' + c.id + '">Decline</button>');
      } else {
        if (c.meeting_link) {
          parts.push('<a class="btn btn-sm btn-primary" href="' + escapeHtml(c.meeting_link) + '" target="_blank" rel="noopener">Join meeting</a>');
        }
        parts.push('<button type="button" class="btn btn-sm" data-reschedule="' + c.id + '">Reschedule</button>');
        const cancelLabel = (c.advisor_reschedule_count || 0) > 1 ? "Cancel (full refund)" : "Cancel";
        parts.push('<button type="button" class="btn btn-sm" data-cancel="' + c.id + '">' + cancelLabel + "</button>");
      }
    }
    if (c.status === "completed") {
      parts.push('<a class="btn btn-sm" href="legal-report.html?id=' + c.id + '">View report</a>');
    }
    return parts.length ? '<div class="button-row" style="margin-top:8px;">' + parts.join("") + "</div>" : "";
  }

  function findConsultation(id) {
    const data = window.__lastConsultations || [];
    return data.find(function (c) { return Number(c.id) === Number(id); }) || null;
  }

  async function loadConsultationHistory() {
    if (!historyList) return;
    const data = await getJson("/consultations");
    if (!data || data._unauthorized) return;

    const rows = data.consultations || [];
    window.__lastConsultations = rows;
    // Point the header button at the most recent completed consultation.
    if (latestReportBtn) {
      const latestDone = rows.find(function (c) { return c.status === "completed"; });
      if (latestDone) {
        latestReportBtn.href = "legal-report.html?id=" + latestDone.id;
        latestReportBtn.classList.remove("hidden");
      } else {
        latestReportBtn.classList.add("hidden");
      }
    }
    if (!rows.length) {
      historyList.innerHTML = '<p class="small muted">No consultation requests yet. Submit your first request on the left.</p>';
      return;
    }

    historyList.innerHTML = rows.map(function (c) {
      const dt = c.created_at ? new Date(c.created_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "";
      const feeText = (c.fee_amount ? (" · ₹" + c.fee_amount) : "") + paymentBadge(c);
      return (
        '<div class="history-item">' +
          "<small>" + escapeHtml(dt) + "</small>" +
          "<strong>" + escapeHtml(c.assessment_name) + "</strong>" +
          "<small>" + escapeHtml(c.advisor_name + feeText) + "</small>" +
          '<div class="done">' + escapeHtml(statusLabel(c)) + (c.time_slot ? " · " + escapeHtml(c.time_slot) : "") +
            ((c.reschedule_count || 0) > 0 ? " · Rescheduled ×" + c.reschedule_count : "") + "</div>" +
          '<p class="small muted">' + escapeHtml(c.query) + "</p>" +
          consultationActions(c) +
        "</div>"
      );
    }).join("");
  }

  async function payForConsultation(order) {
    await loadRazorpayScript();
    const verify = await openRazorpayCheckout({
      key_id: order.key_id,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      description: "Legal consultation" + (order.fee_amount ? " — ₹" + order.fee_amount : "")
    });
    if (verify && verify.payment_id) {
      showPaymentReceipt(verify.payment_id);
      await offerPayerPhone(verify);
      return true;
    }
    return false;
  }

  async function submitConsultationRequest(payload) {
    let res = await sendJson("/consultations", "POST", payload);
    if (!res || res._unauthorized) return;

    if (res.payment_required) {
      const paid = await payForConsultation(res);
      if (paid) {
        alert("Payment received — your consultation request is now with the advisor.");
      }
      await loadConsultationHistory();
      return;
    }
    alert(res.message || "Consultation request submitted!");
    await loadConsultationHistory();
  }

  (async function () {
    if (!requireWorkspaceAuth()) return;

    const advisorData = await getJson("/legal/advisors");
    const advisors = (advisorData && advisorData.advisors ? advisorData.advisors : []).filter(function (a) {
      return a.is_verified;
    });
    if (advisors.length) {
      if (advisorSelect) {
        advisorSelect.innerHTML = advisors.map(function (a) {
          return '<option value="' + a.user_id + '">' + escapeHtml(a.full_name) + "</option>";
        }).join("");
      }
      if (advisorGrid) {
        advisorGrid.innerHTML = advisors.map(function (a, idx) {
          const fee = a.consultation_fee ? ("₹" + a.consultation_fee + " / session") : "Fee confirmed by advisor";
          const expYears = a.experience_years ? a.experience_years + " years' experience" : "";
          return (
            '<section class="card advisor' + (idx === 0 ? " is-selected" : "") + '" data-advisor-id="' + a.user_id + '">' +
              '<div class="eyebrow eyebrow-muted">DRISHTI Legal Counsel</div>' +
              "<h3>" + escapeHtml(a.full_name) + "</h3>" +
              '<div class="meta">' +
                escapeHtml(a.specialization) +
                (expYears ? "<b>" + escapeHtml(expYears) + "</b>" : "") +
                "<b>Bar ID: " + escapeHtml(a.bar_id) + "</b>" +
                '<span class="small">' + escapeHtml(fee) + "</span>" +
              "</div>" +
              '<button type="button" class="select-advisor-btn">' + (idx === 0 ? "Selected advisor &#10003;" : "View availability &rarr;") + "</button>" +
            "</section>"
          );
        }).join("");

        advisorGrid.querySelectorAll(".advisor[data-advisor-id]").forEach(function (card) {
          card.addEventListener("click", function () {
            selectAdvisor(this.getAttribute("data-advisor-id"));
          });
        });
      }
      selectAdvisor(advisors[0].user_id);
    }

    const assessData = await getJson("/assessments");
    if (assessData && assessData.assessments && assessmentSelect) {
      if (assessData.assessments.length) {
        assessmentSelect.innerHTML = assessData.assessments.map(function (a) {
          return '<option value="' + a.id + '">' + escapeHtml(a.name) + "</option>";
        }).join("");
      } else {
        assessmentSelect.innerHTML = '<option value="">General Compliance Query</option>';
      }
    }

    await loadConsultationHistory();
  })();

  if (advisorSelect) {
    advisorSelect.addEventListener("change", function () {
      selectAdvisor(advisorSelect.value);
    });
  }

  consultationForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!requireWorkspaceAuth()) return;

    const submitBtn = consultationForm.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    try {
      const data = getFormValues(consultationForm);
      const advisorId = parseInt(data.advisor_id, 10);
      const assessmentId = parseInt(data.assessment_id, 10);

      if (!data.slot_id) {
        alert("Please pick an available published slot for this advisor.");
        return;
      }

      await submitConsultationRequest({
        advisor_id: isNaN(advisorId) ? null : advisorId,
        assessment_id: isNaN(assessmentId) ? null : assessmentId,
        query: data.query,
        timezone: data.timezone || "Asia/Kolkata",
        slot_id: parseInt(data.slot_id, 10)
      });
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });

  // Delegated actions inside the history list: pay / cancel / reschedule.
  if (historyList) {
    historyList.addEventListener("click", async function (event) {
      const payBtn = event.target.closest("[data-pay]");
      const cancelBtn = event.target.closest("[data-cancel]");
      const reschedBtn = event.target.closest("[data-reschedule]");
      const acceptBtn = event.target.closest("[data-resched-accept]");
      const declineBtn = event.target.closest("[data-resched-decline]");
      if (!payBtn && !cancelBtn && !reschedBtn && !acceptBtn && !declineBtn) return;

      if (reschedBtn) {
        const consult = findConsultation(reschedBtn.getAttribute("data-reschedule"));
        if (consult) await doReschedule(consult);
        return;
      }

      if (acceptBtn || declineBtn) {
        const btn = acceptBtn || declineBtn;
        const id = btn.getAttribute(acceptBtn ? "data-resched-accept" : "data-resched-decline");
        const accept = !!acceptBtn;
        if (!accept && !confirm("Decline the advisor's proposed time? Your consultation will be cancelled with a full refund.")) return;
        btn.disabled = true;
        try {
          const res = await sendJson("/consultations/" + id + "/reschedule-respond", "POST", { accept: accept });
          if (res && !res._unauthorized) {
            alert(res.message || (accept ? "New time accepted." : "Proposal declined."));
            await loadConsultationHistory();
          }
        } finally {
          btn.disabled = false;
        }
        return;
      }

      if (cancelBtn) {
        const id = cancelBtn.getAttribute("data-cancel");
        if (!confirm("Cancel this consultation? Cancellation policy applies — you may receive a partial refund depending on timing.")) return;
        const res = await sendJson("/consultations/" + id + "/cancel", "POST", {});
        if (res && !res._unauthorized) {
          alert(res.message + (res.refund_issued ? " A refund has been initiated." : ""));
          await loadConsultationHistory();
        }
        return;
      }

      const id = payBtn.getAttribute("data-pay");
      payBtn.disabled = true;
      try {
        const order = await sendJson("/consultations/" + id + "/resume-payment", "POST", {});
        if (!order || order._unauthorized) return;
        if (order.already_paid) {
          alert("Payment already received — consultation confirmed.");
          await loadConsultationHistory();
          return;
        }
        if (order.order_id) {
          const paid = await payForConsultation(order);
          if (paid) alert("Payment received — your consultation request is now with the advisor.");
          await loadConsultationHistory();
        }
      } finally {
        payBtn.disabled = false;
      }
    });
  }
}

// Profile & Settings page: load & save live user profile
const profileForm = document.getElementById("profile-settings-form");
if (profileForm) {
  let savedProfile = null;

  // Live-correct name casing while typing; organisation is left as entered.
  function applyProfileNameCase(input) {
    if (!input) return;
    const raw = input.value;
    const lead = (raw.match(/^\s*/) || [""])[0];
    const trail = (raw.match(/\s*$/) || [""])[0];
    const core = raw.trim();
    if (!core) return;
    const next = lead + core.split(/\s+/).map(function (w) {
      if (w === w.toUpperCase() || w === w.toLowerCase()) {
        return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
      }
      return w;
    }).join(" ") + trail;
    if (next !== raw) {
      const start = input.selectionStart;
      const end = input.selectionEnd;
      input.value = next;
      if (start !== null && end !== null) {
        input.setSelectionRange(Math.min(start, next.length), Math.min(end, next.length));
      }
    }
  }
  ["fn", "ln"].forEach(function (id) {
    const field = document.getElementById(id);
    if (!field) return;
    ["input", "blur"].forEach(function (evt) {
      field.addEventListener(evt, function () { applyProfileNameCase(this); });
    });
  });

  (async function () {
    if (!requireWorkspaceAuth()) return;
    const prof = await getJson("/auth/profile");
    if (!prof || prof._unauthorized) {
      if (prof && prof._unauthorized) window.location.href = "index.html";
      return;
    }
    savedProfile = prof;
    const parts = (prof.full_name || "").split(" ");
    const fn = document.getElementById("fn");
    const ln = document.getElementById("ln");
    const em = document.getElementById("em");
    const org = document.getElementById("org");
    const ind = document.getElementById("ind");
    const roleEl = document.getElementById("role");
    if (fn) fn.value = parts[0] || "";
    if (ln) ln.value = parts.slice(1).join(" ");
    if (em) em.value = prof.email || "";
    if (org) org.value = prof.organisation || "";
    if (roleEl) roleEl.value = prof.role || getUserItem("role") || "";
    fillIndustrySelect(ind, prof.industry || getUserItem("industry") || "");
    const phoneInput = document.getElementById("phone");
    if (phoneInput) {
      // Field shows only the 10-digit subscriber number; strip +91/0 prefix
      const digits = (prof.phone || "").replace(/\D/g, "");
      phoneInput.value = digits.length >= 10 ? digits.slice(-10) : digits;
    }
    if (prof.organisation) getUserStorage().setItem("organisation", prof.organisation);
    if (prof.industry) getUserStorage().setItem("industry", prof.industry);
    if (prof.full_name) getUserStorage().setItem("full_name", prof.full_name);
    if (prof.phone) getUserStorage().setItem("phone", prof.phone);

    // Restore saved notification preferences (absent keys keep HTML defaults)
    const prefs = prof.notification_prefs || {};
    ["notify_assessment_completed", "notify_consultations"]
      .forEach(function (id) {
        const el = document.getElementById(id);
        if (el && prefs[id] !== undefined) el.checked = !!prefs[id];
      });
  })();

  // Payment details card: show payer email/phone from the latest paid checkout.
  (async function () {
    const card = document.getElementById("payer-details-card");
    if (!card) return;
    const details = await getJson("/payments/payer-details");
    if (!details || details._unauthorized) return;
    if (!details.payer_email && !details.payer_phone) return;
    if (details.payment_id && localStorage.getItem("payer_details_dismissed_" + details.payment_id)) return;

    const rows = [];
    if (details.payer_email) rows.push("<div><strong>Payment email:</strong> " + escapeHtml(details.payer_email) + "</div>");
    if (details.payer_phone) rows.push("<div><strong>Payment phone:</strong> " + escapeHtml(details.payer_phone) + "</div>");
    const bodyEl = document.getElementById("payer-details-body");
    if (bodyEl) bodyEl.innerHTML = rows.join("");

    const phoneDiffers = details.payer_phone && details.payer_phone !== (details.profile_phone || "");
    const saveBtn = document.getElementById("payer-save-phone");
    const dismissBtn = document.getElementById("payer-dismiss");
    const actions = document.getElementById("payer-details-actions");
    if (!phoneDiffers) {
      if (saveBtn) saveBtn.classList.add("hidden");
      if (dismissBtn) dismissBtn.textContent = "Close";
    }

    if (saveBtn) {
      saveBtn.onclick = async function () {
        saveBtn.disabled = true;
        const res = await sendJson("/payments/use-payer-phone", "POST", {
          payment_id: details.payment_id
        });
        if (res && res.phone) {
          getUserStorage().setItem("phone", res.phone);
          const phoneInput = document.getElementById("phone");
          if (phoneInput) phoneInput.value = res.phone.replace(/\D/g, "").slice(-10);
          card.classList.add("hidden");
        } else {
          saveBtn.disabled = false;
          alert("Could not save the payment number. Please try again.");
        }
      };
    }
    if (dismissBtn) {
      dismissBtn.onclick = function () {
        if (details.payment_id) {
          localStorage.setItem("payer_details_dismissed_" + details.payment_id, "1");
        }
        card.classList.add("hidden");
      };
    }
    card.classList.remove("hidden");
  })();

  profileForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const fn = (document.getElementById("fn")?.value || "").trim();
    const ln = (document.getElementById("ln")?.value || "").trim();
    const org = (document.getElementById("org")?.value || "").trim();
    const ind = (document.getElementById("ind")?.value || "").trim();
    let phone = (document.getElementById("phone")?.value || "").replace(/\D/g, "");
    if (phone && !/^[6-9]\d{9}$/.test(phone)) {
      alert("Please enter a valid 10-digit Indian mobile number (starting with 6-9).");
      return;
    }
    phone = phone ? "+91" + phone : "";
    const fullName = (fn + " " + ln).trim();
    const notificationPrefs = {};
    ["notify_assessment_completed", "notify_consultations"]
      .forEach(function (id) {
        const el = document.getElementById(id);
        if (el) notificationPrefs[id] = el.checked;
      });

    // Show the modal instantly with a saving state instead of waiting for the API
    const modal = document.getElementById("profile-saved-modal");
    const body = document.getElementById("profile-saved-body");
    const titleEl = document.getElementById("profile-saved-title");
    const modalIcon = document.getElementById("profile-saved-icon");
    if (modal && body) {
      if (titleEl) titleEl.textContent = "Saving changes…";
      if (modalIcon) modalIcon.textContent = "…";
      body.innerHTML = '<p class="muted" style="margin:0;">Updating your profile…</p>';
      modal.classList.remove("hidden");
    }
    const submitBtn = this.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;

    const res = await sendJson("/profile", "PUT", {
      full_name: fullName,
      organisation: org,
      industry: ind,
      phone: phone || null,
      notification_prefs: notificationPrefs
    });
    if (submitBtn) submitBtn.disabled = false;
    if (!res) {
      if (modal) modal.classList.add("hidden");
      return;
    }
    if (res && res.user) {
      const storage = getUserStorage();
      storage.setItem("full_name", res.user.full_name);
      storage.setItem("organisation", res.user.organisation || "");
      storage.setItem("industry", res.user.industry || "");
      storage.setItem("phone", res.user.phone || "");

      // Diff against the previously loaded profile for the confirmation modal
      const fieldLabels = {
        full_name: "Full name",
        organisation: "Organisation",
        industry: "Industry",
        phone: "Phone number"
      };
      const newMap = { full_name: fullName, organisation: org, industry: ind, phone: phone };
      const oldMap = savedProfile || {};
      const changed = [];
      for (const key in fieldLabels) {
        if (String(oldMap[key] || "").trim() !== String(newMap[key] || "").trim()) {
          changed.push(fieldLabels[key]);
        }
      }
      // jsonb does not preserve key order — compare with sorted keys
      const sortedJson = function (obj) {
        return JSON.stringify(Object.keys(obj || {}).sort().reduce(function (acc, k) {
          acc[k] = obj[k];
          return acc;
        }, {}));
      };
      if (sortedJson(oldMap.notification_prefs) !== sortedJson(notificationPrefs)) {
        changed.push("Notification preferences");
      }
      savedProfile = res.user;

      if (modal && body) {
        if (titleEl) titleEl.textContent = "Profile updated";
        if (modalIcon) modalIcon.textContent = "✓";
        if (changed.length) {
          body.innerHTML =
            '<p class="muted" style="margin:0 0 10px;">Updated: <strong>' +
            changed.map(escapeHtml).join(", ") + "</strong></p>" +
            '<p class="small muted" style="margin:0;">A confirmation email has been sent to your inbox.</p>';
        } else {
          body.innerHTML = '<p class="muted" style="margin:0;">No changes were detected.</p>';
        }
        modal.classList.remove("hidden");
      } else {
        alert("Profile saved to database!");
      }
    }
  });

  // Modal close handlers (Done button, overlay click, Escape)
  const savedModal = document.getElementById("profile-saved-modal");
  const closeSavedModal = function () {
    if (savedModal) savedModal.classList.add("hidden");
  };
  document.getElementById("profile-saved-close")?.addEventListener("click", closeSavedModal);
  savedModal?.addEventListener("click", function (event) {
    if (event.target === savedModal) closeSavedModal();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeSavedModal();
  });
}

// Contact page
const contactForm = document.getElementById("contact-form");
if (contactForm) {
  contactForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const submitBtn = contactForm.querySelector('button[type="submit"]');
    const fd = new FormData(contactForm);
    const payload = {
      full_name: (fd.get("full_name") || "").toString().trim(),
      email: (fd.get("email") || "").toString().trim(),
      organisation: (fd.get("organisation") || "").toString().trim(),
      enquiry_type: (fd.get("enquiry_type") || "support").toString(),
      subject: (fd.get("subject") || "").toString().trim(),
      message: (fd.get("message") || "").toString().trim()
    };
    submitBtn.disabled = true;
    submitBtn.textContent = "Sending...";
    try {
      const res = await sendJson("/support-tickets", "POST", payload);
      if (res && res.ticket_id !== undefined) {
        contactForm.reset();
        alert("Enquiry submitted! Our team will get back to you within 2 business days.");
      } else {
        alert((res && res.detail) ? formatApiDetail(res.detail) : "Could not submit your enquiry. Please try again.");
      }
    } catch (err) {
      alert("Could not reach the server. Please try again later.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Send enquiry →";
    }
  });
}

// Terms & Privacy tab hash
if (window.location.hash === "#privacy") {
  const privacyTab = document.getElementById("tab-privacy");
  if (privacyTab) {
    privacyTab.checked = true;
  }
}
