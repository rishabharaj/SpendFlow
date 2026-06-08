const state = {
  role: "Employee",
  activeTab: "dashboard",
  expenses: [],
  reviewQueue: [],
  selectedReviewId: null,
  samples: [],
  charts: { category: null, status: null },
};

const SPENDFLOW_CATEGORIES = [
  "Meals",
  "Travel",
  "Office Supplies",
  "Software & SaaS",
  "Cloud & Infra",
  "Hardware",
  "Marketing",
  "Professional Services",
  "Other",
];

const ROLE_META = {
  Employee: { actor: "Aarav Mehta (Employee)", hint: "Employee View: Upload receipts & track approval status" },
  Manager: { actor: "Priya Nair (Manager)", hint: "Manager View: Split-pane review, edit fields, approve or reject" },
  Admin: { actor: "Vikram Rao (Admin)", hint: "Admin View: Configure ₹10k policies, category caps & ERP POs" },
};

function fmtINR(val) {
  const num = Number(val || 0);
  return "₹" + num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(msg, kind = "info") {
  const el = document.getElementById("toast");
  const styles = {
    success: "bg-emerald-50 border-emerald-300 text-emerald-800",
    error: "bg-rose-50 border-rose-300 text-rose-800",
    info: "bg-indigo-50 border-indigo-300 text-indigo-800",
  };
  el.className = `fixed bottom-5 right-5 z-50 max-w-md px-4 py-3 rounded-xl shadow-lg border text-sm font-medium ${styles[kind] || styles.info}`;
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 4200);
}

function statusPill(status) {
  const map = {
    AUTO_APPROVED: "bg-emerald-100 text-emerald-800",
    APPROVED: "bg-teal-100 text-teal-800",
    NEEDS_REVIEW: "bg-amber-100 text-amber-800",
    REJECTED: "bg-rose-100 text-rose-800",
    PASS: "bg-emerald-100 text-emerald-800",
    WARN: "bg-amber-100 text-amber-800",
    FAIL: "bg-rose-100 text-rose-800",
    MATCHED: "bg-emerald-100 text-emerald-800",
    NOT_REQUIRED: "bg-slate-100 text-slate-700",
    MISMATCH: "bg-rose-100 text-rose-800",
    MISSING_PO: "bg-amber-100 text-amber-800",
  };
  const cls = map[status] || "bg-slate-100 text-slate-700";
  return `<span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${cls}">${escapeHtml(status)}</span>`;
}

function setRole(role) {
  state.role = role;
  document.querySelectorAll(".role-btn").forEach((b) => {
    const isActive = b.dataset.role === role;
    b.classList.toggle("active", isActive);
    b.classList.toggle("bg-indigo-600", isActive);
    b.classList.toggle("text-white", isActive);
    b.classList.toggle("shadow-sm", isActive);
    b.classList.toggle("text-slate-700", !isActive);
    b.classList.toggle("hover:bg-slate-200", !isActive);
    b.setAttribute("aria-pressed", isActive ? "true" : "false");
  });
  document.getElementById("personaBanner").textContent = `${ROLE_META[role].actor} — ${ROLE_META[role].hint}`;
  if (role === "Manager") setTab("review");
  else if (role === "Admin") setTab("admin");
  else if (role === "Employee" && state.activeTab === "admin") setTab("upload");
  renderReviewDetail();
}

function setTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach((b) => {
    const isActive = b.dataset.tab === tab;
    b.classList.toggle("active", isActive);
    b.classList.toggle("bg-slate-900", isActive);
    b.classList.toggle("text-white", isActive);
    b.classList.toggle("text-slate-700", !isActive);
    b.classList.toggle("hover:bg-slate-100", !isActive);
    b.setAttribute("aria-current", isActive ? "page" : "false");
  });
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `tab-${tab}`));
  if (tab === "dashboard") loadDashboard();
  if (tab === "review") loadReviewQueue();
  if (tab === "admin") loadAdminData();
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let err = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (Array.isArray(body.detail)) {
        err = body.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      } else if (body.detail) {
        err = String(body.detail);
      }
    } catch (_) {}
    throw new Error(err);
  }
  if (res.status === 204) return null;
  return res.json();
}

async function loadDashboard() {
  try {
    const [summary, expenses] = await Promise.all([
      apiJson("/api/dashboard/summary"),
      loadExpensesList(),
    ]);
    document.getElementById("kpiTotalSpend").textContent = fmtINR(summary.total_spend);
    document.getElementById("kpiExpenseCounts").textContent =
      `${summary.total_expenses_count} total • ${summary.needs_review_count} pending review`;
    document.getElementById("kpiAutoApproveRate").textContent = `${summary.auto_approve_rate_pct}%`;
    document.getElementById("kpiGstCredit").textContent = fmtINR(summary.total_gst_input_credit);
    document.getElementById("kpiGstBreakdown").textContent =
      `CGST ${fmtINR(summary.total_cgst)} • SGST ${fmtINR(summary.total_sgst)} • IGST ${fmtINR(summary.total_igst)}`;
    document.getElementById("kpiPoUtil").textContent = `${summary.po_utilization_pct}%`;
    document.getElementById("kpiPoAmounts").textContent =
      `${fmtINR(summary.total_po_billed)} / ${fmtINR(summary.total_po_budget)}`;
    document.getElementById("reviewBadge").textContent = String(summary.needs_review_count);

    renderCharts(summary);
    renderTopVendors(summary.top_vendors || []);
    renderExpensesTable(expenses);
  } catch (e) {
    showToast(e.message, "error");
  }
}

async function loadExpensesList() {
  const s = document.getElementById("filterStatus").value;
  const c = document.getElementById("filterCategory").value;
  const q = document.getElementById("filterSearch").value;
  const params = new URLSearchParams();
  if (s && s !== "ALL") params.set("status", s);
  if (c && c !== "ALL") params.set("category", c);
  if (q) params.set("search", q);
  const rows = await apiJson(`/api/expenses?${params.toString()}`);
  state.expenses = rows;
  return rows;
}

function renderCharts(summary) {
  const catCtx = document.getElementById("categoryChart").getContext("2d");
  const cats = Object.keys(summary.spend_by_category || {});
  const catVals = Object.values(summary.spend_by_category || {});
  if (state.charts.category) state.charts.category.destroy();
  state.charts.category = new Chart(catCtx, {
    type: "doughnut",
    data: {
      labels: cats.length ? cats : ["No Data"],
      datasets: [{
        data: catVals.length ? catVals : [1],
        backgroundColor: ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6", "#64748b", "#94a3b8"],
      }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom", labels: { boxWidth: 10, font: { size: 11 } } } } },
  });

  const stCtx = document.getElementById("statusChart").getContext("2d");
  const st = summary.spend_by_status || {};
  if (state.charts.status) state.charts.status.destroy();
  state.charts.status = new Chart(stCtx, {
    type: "bar",
    data: {
      labels: ["Auto-Approved", "Approved", "Needs Review", "Rejected"],
      datasets: [{
        label: "Invoices",
        data: [st.AUTO_APPROVED || 0, st.APPROVED || 0, st.NEEDS_REVIEW || 0, st.REJECTED || 0],
        backgroundColor: ["#10b981", "#14b8a6", "#f59e0b", "#f43f5e"],
        borderRadius: 8,
      }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
  });
}

function renderTopVendors(vendors) {
  const box = document.getElementById("topVendorsList");
  if (!vendors.length) {
    box.innerHTML = `<div class="text-slate-400 text-xs">No active vendors yet.</div>`;
    return;
  }
  box.innerHTML = vendors.map((v) => `
    <div class="flex items-center justify-between py-1.5 border-b border-slate-100 last:border-0">
      <div>
        <div class="font-medium text-slate-800 text-xs">${escapeHtml(v.vendor)}</div>
        <div class="text-[11px] text-slate-400">${v.count} invoice(s)</div>
      </div>
      <div class="font-semibold text-slate-900 text-xs">${fmtINR(v.amount)}</div>
    </div>
  `).join("");
}

function renderExpensesTable(rows) {
  const body = document.getElementById("expenseTableBody");
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="7" class="px-4 py-8 text-center text-slate-400">No matching expenses found.</td></tr>`;
    return;
  }
  body.innerHTML = rows.map((e) => `
    <tr class="hover:bg-slate-50 transition">
      <td class="px-4 py-3">
        <div class="font-semibold text-slate-900">${escapeHtml(e.vendor_name)}</div>
        <div class="text-xs text-slate-500">${escapeHtml(e.invoice_number || e.file_name)} • ${escapeHtml(e.invoice_date || "No date")}</div>
      </td>
      <td class="px-4 py-3">
        <span class="font-medium text-slate-800">${escapeHtml(e.category)}</span>
        <div class="text-[11px] text-slate-400">${Math.round((e.category_confidence || 0) * 100)}% conf • ${escapeHtml(e.extraction_method)}</div>
      </td>
      <td class="px-4 py-3">
        <div class="font-mono text-xs text-slate-700">${escapeHtml(e.vendor_gstin || "No GSTIN")}</div>
        <div class="text-[11px] text-slate-500">Tax ${fmtINR(e.tax_amount)} ${e.gst_valid ? "✓" : "⚠"}</div>
      </td>
      <td class="px-4 py-3">
        ${statusPill(e.po_match_status)}
        <div class="text-[11px] text-slate-400 mt-0.5">${escapeHtml(e.po_number || "—")}</div>
      </td>
      <td class="px-4 py-3 text-right font-semibold text-slate-900">${fmtINR(e.total_amount)}</td>
      <td class="px-4 py-3">${statusPill(e.status)}</td>
      <td class="px-4 py-3 text-right">
        <button type="button" onclick="openExpenseModal(${e.id})" class="px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-xs font-medium">Inspect</button>
      </td>
    </tr>
  `).join("");
}

function renderPipelineResultHtml(exp) {
  let trace = [];
  try { trace = JSON.parse(exp.agent_trace_json || "[]"); } catch (_) {}
  return `
    <div class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
      <div>
        <div class="text-xs text-slate-500">Processed Expense #${exp.id} • ${escapeHtml(exp.file_name)}</div>
        <h3 class="text-lg font-bold text-slate-900">${escapeHtml(exp.vendor_name)}</h3>
      </div>
      <div class="text-right">
        <div class="text-xl font-bold text-slate-900">${fmtINR(exp.total_amount)}</div>
        <div class="mt-1">${statusPill(exp.status)}</div>
      </div>
    </div>

    <!-- 3-Agent Trace Pills -->
    <div class="space-y-2">
      <div class="text-xs font-semibold uppercase tracking-wider text-slate-400">3-Agent Execution Trace</div>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-2.5">
        ${trace.map((step) => `
          <div class="p-3 rounded-xl border border-slate-200 bg-slate-50">
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-bold text-indigo-700">${escapeHtml(step.agent_name)}</span>
              ${statusPill(step.status)}
            </div>
            <div class="text-[11px] text-slate-600">${escapeHtml(step.summary)}</div>
          </div>
        `).join("")}
      </div>
    </div>

    <!-- GST & Field Grid -->
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs bg-slate-50 p-4 rounded-xl border border-slate-200">
      <div><span class="text-slate-400 block">GSTIN</span><span class="font-mono font-semibold">${escapeHtml(exp.vendor_gstin || "Not Provided")}</span></div>
      <div><span class="text-slate-400 block">Invoice #</span><span class="font-semibold">${escapeHtml(exp.invoice_number || "—")}</span></div>
      <div><span class="text-slate-400 block">Category (ML)</span><span class="font-semibold">${escapeHtml(exp.category)} (${Math.round((exp.category_confidence||0)*100)}%)</span></div>
      <div><span class="text-slate-400 block">PO Match</span><span class="font-semibold">${escapeHtml(exp.po_number || "None")} (${escapeHtml(exp.po_match_status)})</span></div>
      <div><span class="text-slate-400 block">Subtotal</span><span class="font-semibold">${fmtINR(exp.subtotal_amount)}</span></div>
      <div><span class="text-slate-400 block">CGST / SGST</span><span class="font-semibold">${fmtINR(exp.cgst_amount)} / ${fmtINR(exp.sgst_amount)}</span></div>
      <div><span class="text-slate-400 block">IGST</span><span class="font-semibold">${fmtINR(exp.igst_amount)}</span></div>
      <div><span class="text-slate-400 block">Method / Conf</span><span class="font-semibold">${escapeHtml(exp.extraction_method)} (${Math.round((exp.ocr_confidence||0)*100)}%)</span></div>
    </div>

    <div class="p-3 rounded-xl text-xs font-medium ${exp.status === "AUTO_APPROVED" || exp.status === "APPROVED" ? "bg-emerald-50 text-emerald-800 border border-emerald-200" : exp.status === "REJECTED" ? "bg-rose-50 text-rose-800 border border-rose-200" : "bg-amber-50 text-amber-800 border border-amber-200"}">
      ${escapeHtml(exp.decision_summary)}
    </div>

    <div class="space-y-2">
      <div class="text-xs font-semibold uppercase tracking-wider text-slate-400">Audit Checks (${(exp.checks || []).length})</div>
      <div class="space-y-1.5">
        ${(exp.checks || []).map((c) => `
          <div class="flex items-start justify-between gap-2 p-2.5 rounded-lg border border-slate-200 text-xs">
            <div>
              <span class="font-semibold text-slate-800">${escapeHtml(c.check_type)}</span>
              <span class="text-slate-600 ml-2">${escapeHtml(c.message)}</span>
            </div>
            ${statusPill(c.status)}
          </div>
        `).join("")}
      </div>
    </div>
  `;
}

async function openExpenseModal(id) {
  try {
    const exp = await apiJson(`/api/expenses/${id}`);
    document.getElementById("modalTitle").textContent = `Expense #${exp.id} — ${exp.vendor_name}`;
    document.getElementById("modalBody").innerHTML = `
      <div class="grid grid-cols-1 md:grid-cols-12 gap-5">
        <div class="md:col-span-5 space-y-2">
          <img src="/api/expenses/${exp.id}/preview" alt="Receipt Preview" class="w-full rounded-xl border border-slate-200 object-contain max-h-[420px] bg-slate-100" />
          <details class="text-xs bg-slate-50 p-2.5 rounded-lg border border-slate-200">
            <summary class="cursor-pointer font-semibold text-slate-600">Raw OCR / Extracted Text</summary>
            <pre class="mt-2 whitespace-pre-wrap text-[11px] text-slate-600 max-h-48 overflow-y-auto">${escapeHtml(exp.raw_ocr_text)}</pre>
          </details>
        </div>
        <div class="md:col-span-7 space-y-4">
          ${renderPipelineResultHtml(exp)}
        </div>
      </div>
    `;
    document.getElementById("expenseModal").classList.remove("hidden");
  } catch (e) {
    showToast(e.message, "error");
  }
}

async function loadSamples() {
  const samples = await apiJson("/api/expenses/samples");
  state.samples = samples;
  const container = document.getElementById("sampleFixturesContainer");
  container.innerHTML = samples.map((s) => `
    <button type="button" onclick="runSample('${s.id}')" class="w-full text-left p-3 rounded-xl border border-slate-200 hover:border-indigo-400 hover:bg-indigo-50/40 transition flex items-center justify-between gap-3">
      <div>
        <div class="text-xs font-semibold text-slate-900">${escapeHtml(s.title)}</div>
        <div class="text-[11px] text-slate-500">${escapeHtml(s.subtitle)}</div>
      </div>
      ${statusPill(s.expected_outcome)}
    </button>
  `).join("");
}

async function runSample(sampleId) {
  try {
    showToast("Running 3-agent pipeline on sample fixture...", "info");
    const actor = encodeURIComponent(ROLE_META[state.role].actor);
    const exp = await apiJson(`/api/expenses/sample/${sampleId}?submitted_by=${actor}`, { method: "POST" });
    displayUploadResult(exp);
    showToast(`Processed ${exp.vendor_name}: ${exp.status}`, exp.status === "AUTO_APPROVED" ? "success" : "info");
    loadDashboard();
  } catch (e) {
    showToast(e.message, "error");
  }
}

function displayUploadResult(exp) {
  document.getElementById("uploadPlaceholder").classList.add("hidden");
  const body = document.getElementById("uploadResultBody");
  body.classList.remove("hidden");
  body.innerHTML = renderPipelineResultHtml(exp);
}

async function handleFileUpload() {
  const input = document.getElementById("fileInput");
  if (!input.files || !input.files[0]) {
    showToast("Please select a receipt or invoice file first.", "error");
    return;
  }
  const form = new FormData();
  form.append("file", input.files[0]);
  form.append("submitted_by", ROLE_META[state.role].actor);
  form.append("extraction_mode", document.getElementById("extractionMode").value);

  const btn = document.getElementById("uploadSubmitBtn");
  btn.disabled = true;
  btn.textContent = "Processing 3-Agent Pipeline...";
  try {
    const exp = await apiJson("/api/expenses/upload", { method: "POST", body: form });
    displayUploadResult(exp);
    showToast(`Processed ${exp.vendor_name} -> ${exp.status}`, exp.status === "AUTO_APPROVED" ? "success" : "info");
    loadDashboard();
  } catch (e) {
    showToast(e.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Run 3-Agent SpendFlow Pipeline";
  }
}

async function loadReviewQueue() {
  const items = await apiJson("/api/reviews/queue");
  state.reviewQueue = items;
  document.getElementById("reviewBadge").textContent = String(items.length);
  document.getElementById("queueCountLabel").textContent = `${items.length} item(s)`;

  const list = document.getElementById("reviewQueueList");
  if (!items.length) {
    list.innerHTML = `<div class="text-xs text-slate-400 py-8 text-center">No flagged expenses awaiting manager review.</div>`;
    state.selectedReviewId = null;
    renderReviewDetail();
    return;
  }

  if (!items.some((x) => x.id === state.selectedReviewId)) {
    state.selectedReviewId = items[0].id;
  }

  list.innerHTML = items.map((e) => `
    <button type="button" onclick="selectReview(${e.id})" class="w-full text-left p-3 rounded-xl border transition ${e.id === state.selectedReviewId ? "border-indigo-500 bg-indigo-50/50" : "border-slate-200 hover:bg-slate-50"}">
      <div class="flex items-center justify-between">
        <span class="text-xs font-bold text-slate-900">${escapeHtml(e.vendor_name)}</span>
        <span class="text-xs font-bold text-slate-800">${fmtINR(e.total_amount)}</span>
      </div>
      <div class="text-[11px] text-slate-500 mt-0.5">${escapeHtml(e.category)} • ${escapeHtml(e.invoice_number || e.file_name)}</div>
      <div class="text-[11px] text-amber-700 mt-1 line-clamp-2">${escapeHtml(e.decision_summary)}</div>
    </button>
  `).join("");

  renderReviewDetail();
}

function selectReview(id) {
  state.selectedReviewId = id;
  loadReviewQueue();
}

function renderReviewDetail() {
  const empty = document.getElementById("reviewEmptyState");
  const pane = document.getElementById("reviewDetailPane");
  const exp = state.reviewQueue.find((x) => x.id === state.selectedReviewId);
  if (!exp) {
    empty.classList.remove("hidden");
    pane.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");
  pane.classList.remove("hidden");

  const isManagerOrAdmin = state.role === "Manager" || state.role === "Admin";
  pane.innerHTML = `
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
      <div>
        <div class="text-xs text-slate-500">Reviewing Expense #${exp.id} • Submitted by ${escapeHtml(exp.submitted_by)}</div>
        <h3 class="text-lg font-bold text-slate-900">${escapeHtml(exp.vendor_name)}</h3>
      </div>
      ${statusPill(exp.status)}
    </div>

    <div class="grid grid-cols-1 md:grid-cols-12 gap-5">
      <div class="md:col-span-5 space-y-3">
        <img src="/api/expenses/${exp.id}/preview" alt="Invoice Preview" class="w-full rounded-xl border border-slate-200 max-h-[380px] object-contain bg-slate-100" />
        <details class="text-xs bg-slate-50 p-2.5 rounded-lg border border-slate-200">
          <summary class="cursor-pointer font-semibold text-slate-600">Raw Extracted OCR Text</summary>
          <pre class="mt-2 whitespace-pre-wrap text-[11px] text-slate-600 max-h-44 overflow-y-auto">${escapeHtml(exp.raw_ocr_text)}</pre>
        </details>
      </div>

      <div class="md:col-span-7 space-y-4">
        <form id="editReviewForm" class="grid grid-cols-2 gap-2.5 text-xs">
          <div class="col-span-2">
            <label class="font-medium text-slate-500">Vendor Name</label>
            <input id="revVendor" type="text" value="${escapeHtml(exp.vendor_name)}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">GSTIN</label>
            <input id="revGstin" type="text" value="${escapeHtml(exp.vendor_gstin || "")}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg font-mono" />
          </div>
          <div>
            <label class="font-medium text-slate-500">PO Number</label>
            <input id="revPo" type="text" value="${escapeHtml(exp.po_number || "")}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg font-mono" />
          </div>
          <div>
            <label class="font-medium text-slate-500">Invoice #</label>
            <input id="revInvNo" type="text" value="${escapeHtml(exp.invoice_number || "")}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">Invoice Date</label>
            <input id="revDate" type="date" value="${escapeHtml(exp.invoice_date || "")}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">Category</label>
            <select id="revCategory" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white">
              ${(SPENDFLOW_CATEGORIES.includes(exp.category) ? SPENDFLOW_CATEGORIES : [exp.category, ...SPENDFLOW_CATEGORIES]).map((c) => `
                <option value="${escapeHtml(c)}" ${c === exp.category ? "selected" : ""}>${escapeHtml(c)}</option>
              `).join("")}
            </select>
          </div>
          <div>
            <label class="font-medium text-slate-500">Subtotal (₹)</label>
            <input id="revSubtotal" type="number" step="0.01" value="${Number(exp.subtotal_amount)}" oninput="syncReviewTaxFields('subtotal')" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">Tax Total (₹)</label>
            <input id="revTax" type="number" step="0.01" value="${Number(exp.tax_amount)}" oninput="syncReviewTaxFields('tax')" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">CGST (₹)</label>
            <input id="revCgst" type="number" step="0.01" value="${Number(exp.cgst_amount)}" oninput="syncReviewTaxFields('components')" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">SGST (₹)</label>
            <input id="revSgst" type="number" step="0.01" value="${Number(exp.sgst_amount)}" oninput="syncReviewTaxFields('components')" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">IGST (₹)</label>
            <input id="revIgst" type="number" step="0.01" value="${Number(exp.igst_amount)}" oninput="syncReviewTaxFields('components')" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg" />
          </div>
          <div>
            <label class="font-medium text-slate-500">Total (₹)</label>
            <input id="revTotal" type="number" step="0.01" value="${Number(exp.total_amount)}" class="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 rounded-lg font-bold" />
          </div>
          <div class="col-span-2 flex items-end">
            <button type="button" onclick="saveAndRevalidate(${exp.id})" class="w-full py-2 px-3 rounded-lg bg-slate-800 hover:bg-slate-900 text-white font-semibold">
              Save & Re-Validate
            </button>
          </div>
        </form>

        <div class="space-y-1.5">
          <div class="text-xs font-semibold uppercase tracking-wider text-slate-400">Policy & Compliance Checks</div>
          ${(exp.checks || []).map((c) => `
            <div class="flex items-start justify-between gap-2 p-2 rounded-lg border border-slate-200 text-xs">
              <div><span class="font-semibold">${escapeHtml(c.check_type)}:</span> ${escapeHtml(c.message)}</div>
              ${statusPill(c.status)}
            </div>
          `).join("")}
        </div>

        <div class="border-t border-slate-200 pt-3 space-y-2.5">
          <input id="revNotes" type="text" placeholder="Manager decision notes..." class="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg" />
          <div class="flex flex-wrap gap-2">
            <button type="button" onclick="decideReview(${exp.id}, 'approve')" ${isManagerOrAdmin ? "" : "title='Switch Role to Manager or Admin'"} class="flex-1 py-2 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold">
              Approve Expense
            </button>
            <button type="button" onclick="decideReview(${exp.id}, 'reject')" ${isManagerOrAdmin ? "" : "title='Switch Role to Manager or Admin'"} class="flex-1 py-2 px-4 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold">
              Reject Expense
            </button>
          </div>
          ${!isManagerOrAdmin ? `<div class="text-[11px] text-amber-700">Tip: Switch Role to <strong>Manager</strong> in the top bar for full Manager persona demo.</div>` : ""}
        </div>
      </div>
    </div>
  `;
}

function syncReviewTaxFields(source) {
  const subEl = document.getElementById("revSubtotal");
  const taxEl = document.getElementById("revTax");
  const cgstEl = document.getElementById("revCgst");
  const sgstEl = document.getElementById("revSgst");
  const igstEl = document.getElementById("revIgst");
  const totEl = document.getElementById("revTotal");
  if (!subEl || !taxEl || !cgstEl || !sgstEl || !igstEl || !totEl) return;

  const sub = Number(subEl.value || 0);
  if (source === "components") {
    const sum = Number(cgstEl.value || 0) + Number(sgstEl.value || 0) + Number(igstEl.value || 0);
    taxEl.value = sum.toFixed(2);
    totEl.value = (sub + sum).toFixed(2);
  } else if (source === "tax") {
    const tax = Number(taxEl.value || 0);
    const curIgst = Number(igstEl.value || 0);
    const curCgst = Number(cgstEl.value || 0);
    const curSgst = Number(sgstEl.value || 0);
    if (curIgst > 0 && curCgst === 0 && curSgst === 0) {
      igstEl.value = tax.toFixed(2);
    } else if (curCgst > 0 || curSgst > 0) {
      const half = Math.round((tax / 2) * 100) / 100;
      cgstEl.value = half.toFixed(2);
      sgstEl.value = (tax - half).toFixed(2);
    }
    totEl.value = (sub + tax).toFixed(2);
  } else if (source === "subtotal") {
    totEl.value = (sub + Number(taxEl.value || 0)).toFixed(2);
  }
}

async function saveAndRevalidate(id) {
  try {
    const dateVal = document.getElementById("revDate").value;
    const payload = {
      vendor_name: document.getElementById("revVendor").value,
      vendor_gstin: document.getElementById("revGstin").value,
      po_number: document.getElementById("revPo").value,
      invoice_number: document.getElementById("revInvNo").value,
      invoice_date: dateVal ? dateVal : null,
      category: document.getElementById("revCategory").value,
      subtotal_amount: Number(document.getElementById("revSubtotal").value),
      cgst_amount: Number(document.getElementById("revCgst").value),
      sgst_amount: Number(document.getElementById("revSgst").value),
      igst_amount: Number(document.getElementById("revIgst").value),
      tax_amount: Number(document.getElementById("revTax").value),
      total_amount: Number(document.getElementById("revTotal").value),
      reviewer_name: ROLE_META[state.role].actor,
    };
    const updated = await apiJson(`/api/reviews/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    showToast(`Re-validated: ${updated.status}`, updated.status === "AUTO_APPROVED" ? "success" : "info");
    await Promise.all([loadReviewQueue(), loadDashboard()]);
  } catch (e) {
    showToast(e.message, "error");
  }
}

async function decideReview(id, action) {
  try {
    const notes = document.getElementById("revNotes").value;
    const res = await apiJson(`/api/reviews/${id}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer_name: ROLE_META[state.role].actor, notes }),
    });
    showToast(`Expense #${id} ${res.status}`, action === "approve" ? "success" : "info");
    await Promise.all([loadReviewQueue(), loadDashboard()]);
  } catch (e) {
    showToast(e.message, "error");
  }
}

async function loadAdminData() {
  const [pol, pos, ml] = await Promise.all([
    apiJson("/api/policies"),
    apiJson("/api/pos"),
    apiJson("/api/dashboard/ml-status"),
  ]);
  document.getElementById("polAutoCap").value = Number(pol.auto_approve_max_amount);
  document.getElementById("polPoAbove").value = Number(pol.po_required_above_amount);
  document.getElementById("polGstinAbove").value = Number(pol.gstin_required_above_amount);
  document.getElementById("polMaxAge").value = Number(pol.max_receipt_age_days);
  document.getElementById("polCategoryLimits").value = JSON.stringify(pol.category_limits, null, 2);
  document.getElementById("polRestricted").value = (pol.restricted_keywords || []).join(", ");

  if (ml.model_loaded && ml.metrics.val_accuracy !== undefined) {
    document.getElementById("mlAccuracyPill").textContent =
      `ML Val Acc: ${(ml.metrics.val_accuracy * 100).toFixed(1)}%`;
  }

  const box = document.getElementById("poTableContainer");
  box.innerHTML = pos.map((po) => {
    const tot = Number(po.total_amount || 1);
    const billed = Number(po.billed_amount || 0);
    const pct = Math.min(100, Math.round((billed / tot) * 100));
    return `
      <div class="p-3.5 rounded-xl border border-slate-200 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <span class="font-mono font-bold text-xs text-indigo-700">${escapeHtml(po.po_number)}</span>
            <span class="font-semibold text-sm text-slate-900 ml-2">${escapeHtml(po.vendor_name)}</span>
          </div>
          <div class="text-xs text-slate-600">
            Billed <strong>${fmtINR(po.billed_amount)}</strong> / ${fmtINR(po.total_amount)} (Rem: ${fmtINR(po.remaining_amount)})
          </div>
        </div>
        <div class="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
          <div class="h-full bg-indigo-600 rounded-full" style="width:${pct}%"></div>
        </div>
      </div>
    `;
  }).join("");
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".role-btn").forEach((b) =>
    b.addEventListener("click", () => setRole(b.dataset.role))
  );
  document.querySelectorAll(".tab-btn").forEach((b) =>
    b.addEventListener("click", () => setTab(b.dataset.tab))
  );

  ["filterStatus", "filterCategory"].forEach((id) =>
    document.getElementById(id).addEventListener("change", loadDashboard)
  );
  document.getElementById("filterSearch").addEventListener("input", loadDashboard);

  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  dropZone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    document.getElementById("selectedFileName").textContent =
      fileInput.files[0] ? `Selected: ${fileInput.files[0].name}` : "";
  });
  dropZone.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropZone.classList.add("dropzone-active");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dropzone-active"));
  dropZone.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropZone.classList.remove("dropzone-active");
    if (ev.dataTransfer.files.length) {
      fileInput.files = ev.dataTransfer.files;
      document.getElementById("selectedFileName").textContent = `Selected: ${ev.dataTransfer.files[0].name}`;
    }
  });

  document.getElementById("uploadSubmitBtn").addEventListener("click", handleFileUpload);
  document.getElementById("closeModalBtn").addEventListener("click", () =>
    document.getElementById("expenseModal").classList.add("hidden")
  );

  document.getElementById("policyForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const catLimits = JSON.parse(document.getElementById("polCategoryLimits").value);
      const restricted = document.getElementById("polRestricted").value
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      await apiJson("/api/policies", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          auto_approve_max_amount: Number(document.getElementById("polAutoCap").value),
          po_required_above_amount: Number(document.getElementById("polPoAbove").value),
          gstin_required_above_amount: Number(document.getElementById("polGstinAbove").value),
          max_receipt_age_days: Number(document.getElementById("polMaxAge").value),
          category_limits: catLimits,
          restricted_keywords: restricted,
        }),
      });
      showToast("Policy configuration updated.", "success");
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  document.getElementById("createPoForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await apiJson("/api/pos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          po_number: document.getElementById("newPoNum").value,
          vendor_name: document.getElementById("newPoVendor").value,
          vendor_gstin: document.getElementById("newPoGstin").value || null,
          total_amount: Number(document.getElementById("newPoAmount").value),
        }),
      });
      ev.target.reset();
      showToast("Purchase Order created.", "success");
      loadAdminData();
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  setRole("Employee");
  setTab("dashboard");
  loadSamples();
});
