/* Liveon Pharmaceutical GST Billing Frontend */
(() => {
  "use strict";

  const state = {
    currentUser: null,
    users: [],
    backups: [],
    settings: null,
    customers: [],
    manufacturers: [],
    medicines: [],
    invoices: [],
    purchases: [],
    stock: [],
    stockMovements: [],
    gstReport: null,
    activeGstSubtab: "invoices",
    activeStockSubtab: "batches",
    recLines: [],
    lastRates: {},
    editingInvoiceId: null,
    lines: [],
    activePdfBlobUrl: null,
    quickContext: null,
  };

  // --- Helpers ---
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg, isError = false) {
    const el = $("#toast");
    el.textContent = msg;
    el.className = isError ? "toast error" : "toast";
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  async function api(url, options = {}) {
    const opts = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, opts);
    if (!res.ok) {
      if (res.status === 401 && !url.startsWith("/api/auth/")) {
        showLoginScreen(false);
      }
      let errMsg = `Request failed (${res.status})`;
      try {
        const data = await res.json();
        if (data && data.error) errMsg = data.error;
      } catch (_) {}
      throw new Error(errMsg);
    }
    const ct = res.headers.get("Content-Type") || "";
    if (ct.includes("application/json")) return res.json();
    return res;
  }

  function todayIso() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function isoToDmy(iso) {
    if (!iso || !iso.includes("-")) return iso || "";
    const parts = iso.split("-");
    if (parts[0].length === 4) return `${parts[2]}-${parts[1]}-${parts[0]}`;
    return iso;
  }

  function dmyToIso(dmy) {
    if (!dmy || !dmy.includes("-")) return todayIso();
    const parts = dmy.split("-");
    if (parts[0].length === 2 && parts[2].length === 4) {
      return `${parts[2]}-${parts[1]}-${parts[0]}`;
    }
    return dmy;
  }

  function roundTo(num, decimals) {
    const f = Math.pow(10, decimals);
    return Math.round((Number(num || 0) + Number.EPSILON) * f) / f;
  }

  function fmtNum(num, maxDec = 3) {
    const n = roundTo(num, maxDec);
    if (Object.is(n, -0) || n === 0) return "0";
    return String(n);
  }

  // Indian number to words (matches backend calculator.py)
  const ONES = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
  ];
  const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

  function twoDigits(n) {
    if (n === 0) return "";
    if (n < 20) return ONES[n];
    const t = Math.floor(n / 10);
    const o = n % 10;
    return `${TENS[t]} ${ONES[o]}`.trim();
  }

  function threeDigits(n) {
    if (n === 0) return "";
    const h = Math.floor(n / 100);
    const rem = n % 100;
    const parts = [];
    if (h) parts.push(`${ONES[h]} Hundred`);
    if (rem) parts.push(twoDigits(rem));
    return parts.join(" ");
  }

  function numberToWordsInr(amount) {
    let n = Math.round(Number(amount || 0));
    if (n === 0) return "Rupees Zero Only";
    if (n < 0) return "Minus " + numberToWordsInr(Math.abs(n));
    const parts = [];
    const crore = Math.floor(n / 10000000);
    n %= 10000000;
    if (crore) parts.push(`${threeDigits(crore)} Crore`);
    const lakh = Math.floor(n / 100000);
    n %= 100000;
    if (lakh) parts.push(`${twoDigits(lakh)} Lakh`);
    const thousand = Math.floor(n / 1000);
    n %= 1000;
    if (thousand) parts.push(`${twoDigits(thousand)} Thousand`);
    if (n) parts.push(threeDigits(n));
    return `Rupees ${parts.join(" ")} Only`;
  }

  // --- Calculations ---
  function computeLine(line) {
    const qty = Number(line.qty || 0);
    const rate = Number(line.rate || 0);
    const sgstRate = Number(line.sgst_rate ?? 2.5);
    const cgstRate = Number(line.cgst_rate ?? 2.5);

    const lineTotal = roundTo(qty * rate, 3);
    const sgstAmt = roundTo((lineTotal * sgstRate) / 100, 3);
    const cgstAmt = roundTo((lineTotal * cgstRate) / 100, 3);
    const totalAmt = roundTo(lineTotal + sgstAmt + cgstAmt, 3);
    return { lineTotal, sgstAmt, cgstAmt, totalAmt };
  }

  function updateSummaryUI() {
    let subtotal = 0;
    let totalCgst = 0;
    let totalSgst = 0;

    state.lines.forEach((line, idx) => {
      const c = computeLine(line);
      subtotal += c.lineTotal;
      totalCgst += c.cgstAmt;
      totalSgst += c.sgstAmt;

      const tr = $(`#invoiceLinesBody tr[data-idx="${idx}"]`);
      if (tr) {
        tr.querySelector(".cell-line-total").textContent = fmtNum(c.lineTotal);
        tr.querySelector(".cell-sgst-amt").textContent = fmtNum(c.sgstAmt);
        tr.querySelector(".cell-cgst-amt").textContent = fmtNum(c.cgstAmt);
        tr.querySelector(".cell-total-amt").textContent = fmtNum(c.totalAmt);
      }
    });

    subtotal = roundTo(subtotal, 2);
    totalCgst = roundTo(totalCgst, 2);
    totalSgst = roundTo(totalSgst, 2);
    const totalValue = Math.round(subtotal + totalCgst + totalSgst);

    $("#summarySubtotal").textContent = fmtNum(subtotal, 2);
    $("#summaryCgst").textContent = fmtNum(totalCgst, 2);
    $("#summarySgst").textContent = fmtNum(totalSgst, 2);
    $("#summaryTotalValue").textContent = String(totalValue);
    $("#summaryWords").textContent = numberToWordsInr(totalValue);

    // Check batch stock warnings across invoice lines
    const warnBox = $("#invoiceStockWarn");
    if (warnBox) {
      const warnings = [];
      state.lines.forEach((line) => {
        if (!line.batch_id) return;
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        const batch = med ? (med.batches || []).find((b) => String(b.id) === String(line.batch_id)) : null;
        if (!batch) return;
        const avail = Number(batch.stock_qty || 0);
        const need = Number(line.qty || 0) + Number(line.bonus || 0);
        if (need > avail) {
          warnings.push(`${med.name} (${batch.batch_no}): need ${fmtNum(need)} (Qty+Bonus), available ${fmtNum(avail)}`);
        }
      });
      if (warnings.length) {
        warnBox.textContent = "Low Stock Notice: " + warnings.join(" | ");
        warnBox.classList.remove("hidden");
      } else {
        warnBox.classList.add("hidden");
      }
    }
  }

  // --- Tabs & Modals ---
  function switchTab(tabName) {
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    if (tabName === "gst-reports") {
      loadGstReport();
    } else if (tabName === "stock") {
      loadStockData();
    }
  }

  function openModal(id) {
    $(`#${id}`).classList.remove("hidden");
  }

  function closeModal(id) {
    $(`#${id}`).classList.add("hidden");
    if (id === "modalPdf" && state.activePdfBlobUrl) {
      URL.revokeObjectURL(state.activePdfBlobUrl);
      state.activePdfBlobUrl = null;
      $("#pdfPreviewFrame").src = "about:blank";
    }
  }

  // --- Auth & Users ---
  function showLoginScreen(hasDefaultAdmin = false) {
    state.currentUser = null;
    $("#appShell").classList.add("hidden");
    $("#loginOverlay").classList.remove("hidden");
    $("#loginError").classList.add("hidden");
    $("#loginDefaultHint").classList.toggle("hidden", !hasDefaultAdmin);
    $("#loginPassword").value = "";
    $("#loginUsername").focus();
  }

  function showAppShell(user) {
    state.currentUser = user;
    $("#loginOverlay").classList.add("hidden");
    $("#appShell").classList.remove("hidden");
    $("#sidebarUserName").textContent = user.full_name || user.username;
    $("#sidebarUserRole").textContent = user.role;
    const isAdmin = user.role === "admin";
    $("#usersAdminCard").classList.toggle("hidden", !isAdmin);
    $("#backupAdminCard").classList.toggle("hidden", !isAdmin);
    $("#btnSaveSettings").style.display = isAdmin ? "" : "none";
    $("#defaultPwBanner").classList.toggle("hidden", !user.must_change_password);
  }

  function renderUsersTable() {
    const tbody = $("#usersTableBody");
    if (!tbody) return;
    const rows = state.users || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:#64748b;padding:18px;">No users found.</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (u) => `
      <tr>
        <td><strong>${esc(u.username)}</strong></td>
        <td>${esc(u.full_name)}</td>
        <td><span class="badge ${u.role === "admin" ? "badge-info" : "badge-ok"}">${esc(u.role)}</span></td>
        <td><span class="badge ${u.is_active ? "badge-ok" : "badge-danger"}">${u.is_active ? "Active" : "Disabled"}</span></td>
        <td>
          <div class="actions-cell">
            <button type="button" class="btn btn-sm btn-ghost usr-edit" data-id="${u.id}">Edit / Password</button>
            ${
              state.currentUser && u.id !== state.currentUser.id
                ? `<button type="button" class="btn btn-sm btn-danger usr-del" data-id="${u.id}" data-name="${esc(u.username)}">Delete</button>`
                : ""
            }
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function openUserModal(u = null) {
    $("#modalUserTitle").textContent = u ? `Edit User: ${u.username}` : "Add User Account";
    $("#usrId").value = u ? u.id : "";
    $("#usrUsername").value = u ? u.username : "";
    $("#usrUsername").disabled = Boolean(u);
    $("#usrFullName").value = u ? u.full_name : "";
    $("#usrRole").value = u ? u.role : "staff";
    $("#usrPassword").value = "";
    $("#usrPassword").required = !u;
    $("#usrPasswordLabel").textContent = u ? "New Password (leave blank to keep)" : "Password * (min 4 chars)";
    $("#usrActive").checked = u ? Boolean(u.is_active) : true;
    openModal("modalUser");
    (u ? $("#usrFullName") : $("#usrUsername")).focus();
  }

  function fmtBytes(bytes) {
    const b = Number(bytes || 0);
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function renderBackupsTable() {
    const tbody = $("#backupsTableBody");
    if (!tbody) return;
    const rows = state.backups || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;color:#64748b;padding:18px;">No server backups yet.</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (b) => `
      <tr>
        <td><strong>${esc(b.filename)}</strong></td>
        <td>${esc(b.created_at)}</td>
        <td class="num">${fmtBytes(b.size_bytes)}</td>
        <td>
          <div class="actions-cell">
            <a class="btn btn-sm btn-primary" href="/api/backups/download/${encodeURIComponent(b.filename)}">Download</a>
            <button type="button" class="btn btn-sm btn-secondary bkp-restore" data-fn="${esc(b.filename)}">Restore</button>
            <button type="button" class="btn btn-sm btn-danger bkp-del" data-fn="${esc(b.filename)}">Delete</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  // --- Data Loaders ---
  async function loadAll() {
    const reqs = [
      api("/api/settings"),
      api("/api/customers"),
      api("/api/manufacturers"),
      api("/api/medicines"),
      api("/api/invoices"),
      api("/api/purchases"),
      api("/api/stock"),
      api("/api/stock/movements?limit=100"),
    ];
    if (state.currentUser && state.currentUser.role === "admin") {
      reqs.push(api("/api/users"));
      reqs.push(api("/api/backups"));
    }
    const results = await Promise.all(reqs);
    const [settings, customers, manufacturers, medicines, invoices, purchases, stock, movements] = results;
    state.users = results[8] || [];
    state.backups = results[9] ? results[9].backups || [] : [];
    state.settings = settings;
    state.customers = customers;
    state.manufacturers = manufacturers;
    state.medicines = medicines;
    state.invoices = invoices;
    state.purchases = purchases;
    state.stock = stock;
    state.stockMovements = movements;

    renderSidebarAndSettings();
    renderUsersTable();
    renderBackupsTable();
    renderCustomersTable();
    renderCustomerSelect();
    renderManufacturerDatalist();
    renderGstCustomerFilter();
    renderMedicinesGrid();
    renderInvoicesHistory();
    renderInvoiceLines();
    renderStockView();
    renderPurchasesTable();
    renderManufacturersTable();
    await loadGstReport();
  }

  async function loadStockData(batchId = null) {
    try {
      const [stock, movements, purchases, manufacturers] = await Promise.all([
        api("/api/stock"),
        api(batchId ? `/api/stock/movements?batch_id=${batchId}&limit=100` : "/api/stock/movements?limit=100"),
        api("/api/purchases"),
        api("/api/manufacturers"),
      ]);
      state.stock = stock;
      state.stockMovements = movements;
      state.purchases = purchases;
      state.manufacturers = manufacturers;
      renderStockView();
      renderPurchasesTable();
      renderManufacturersTable();
      if (batchId) switchStockSubtab("movements");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderSidebarAndSettings() {
    const s = state.settings;
    if (!s) return;
    $("#sidebarCompanyName").textContent = s.company_name;
    $("#sidebarNextInv").textContent = s.next_invoice_number;
    $("#sidebarInvCount").textContent = String(state.invoices.length);

    $("#setCompanyName").value = s.company_name || "";
    $("#setCompanySubtitle").value = s.company_subtitle || "";
    $("#setAddress1").value = s.address_line1 || "";
    $("#setAddress2").value = s.address_line2 || "";
    $("#setPhone").value = s.phone || "";
    $("#setDlNo").value = s.dl_no || "";
    $("#setGstin").value = s.gstin || "";
    $("#setNextInv").value = s.next_invoice_number || 524;
    $("#setSignFor").value = s.signatory_for || "";
    $("#setSignLabel").value = s.signatory_label || "";
    $("#setAllowNegStock").checked = s.allow_negative_stock !== false;

    if (!state.editingInvoiceId && !$("#invNumber").value) {
      $("#invNumber").value = String(s.next_invoice_number || "");
    }
  }

  // --- Customer Select & Preview ---
  function renderCustomerSelect(selectedId = null) {
    const sel = $("#invCustomerSelect");
    const prevVal = selectedId !== null ? String(selectedId) : sel.value;
    const opts = ['<option value="">-- Select Customer / Distributor --</option>'];
    state.customers.forEach((c) => {
      opts.push(`<option value="${c.id}">${esc(c.name)}${c.gstin ? ` (${esc(c.gstin)})` : ""}</option>`);
    });
    sel.innerHTML = opts.join("");
    if (prevVal && state.customers.some((c) => String(c.id) === String(prevVal))) {
      sel.value = String(prevVal);
    } else if (!prevVal && state.customers.length === 1) {
      sel.value = String(state.customers[0].id);
    }
    onCustomerSelected();
  }

  async function onCustomerSelected() {
    const cid = $("#invCustomerSelect").value;
    const cust = state.customers.find((c) => String(c.id) === String(cid));
    const box = $("#invCustomerPreview");
    if (!cust) {
      box.textContent = "Select a customer / distributor...";
      state.lastRates = {};
      return;
    }
    const lines = [
      `<strong>${esc(cust.name)}</strong>`,
      [cust.address_line1, cust.address_line2].filter(Boolean).map(esc).join(", "),
      [cust.phone ? `Phone: ${esc(cust.phone)}` : "", cust.dl_no ? `DL: ${esc(cust.dl_no)}` : "", cust.gstin ? `GSTIN: ${esc(cust.gstin)}` : ""]
        .filter(Boolean)
        .join(" | "),
    ].filter(Boolean);
    box.innerHTML = lines.join("<br>");

    try {
      state.lastRates = await api(`/api/customers/${cust.id}/last-rates`);
    } catch (_) {
      state.lastRates = {};
    }
  }

  // --- Invoice Builder Lines ---
  function createEmptyLine() {
    return {
      medicine_id: "",
      batch_id: "",
      particular: "",
      batch_no: "",
      hsn_code: "",
      qty: 1,
      unit: "BOX",
      bonus: 0,
      mrp: 0,
      rev_mrp: "",
      expiry_date: "",
      rate: 0,
      sgst_rate: 2.5,
      cgst_rate: 2.5,
    };
  }

  function resetInvoiceBuilder() {
    state.editingInvoiceId = null;
    $("#builderTitle").textContent = "Create GST Invoice";
    $("#invNumber").value = state.settings ? String(state.settings.next_invoice_number) : "";
    $("#invDate").value = todayIso();
    if (state.customers.length > 0 && !$("#invCustomerSelect").value) {
      $("#invCustomerSelect").value = String(state.customers[0].id);
    }
    onCustomerSelected();
    state.lines = [createEmptyLine()];
    renderInvoiceLines();
  }

  function applyBatchToLine(line, med, batch, overwriteRate = true) {
    line.particular = med ? med.name : line.particular;
    line.hsn_code = med ? med.hsn_code : line.hsn_code;
    line.unit = med ? med.unit || "BOX" : line.unit;
    line.sgst_rate = med ? med.default_sgst : line.sgst_rate;
    line.cgst_rate = med ? med.default_cgst : line.cgst_rate;

    if (batch) {
      line.batch_id = batch.id;
      line.batch_no = batch.batch_no;
      line.mrp = batch.mrp ?? 0;
      line.rev_mrp = batch.rev_mrp ?? "";
      line.expiry_date = batch.expiry_date || "";
    }

    if (overwriteRate && med) {
      const custPrev = state.lastRates[String(med.id)];
      if (batch && batch.default_rate !== null && batch.default_rate !== undefined) {
        line.rate = batch.default_rate;
        if (custPrev && custPrev.rate !== undefined && Number(custPrev.rate) !== Number(batch.default_rate)) {
          $("#lastRateHint").textContent =
            `Loaded batch ${batch.batch_no} rate ₹${batch.default_rate} (previous customer rate was ₹${custPrev.rate} on #${custPrev.invoice_number} — edit Rate freely).`;
        } else {
          $("#lastRateHint").textContent =
            `Loaded batch ${batch.batch_no} rate ₹${batch.default_rate} — edit Rate, QTY & Bonus freely.`;
        }
      } else if (custPrev && custPrev.rate !== undefined) {
        line.rate = custPrev.rate;
        $("#lastRateHint").textContent =
          `Suggested rate ₹${custPrev.rate} from previous invoice #${custPrev.invoice_number} for this customer — edit Rate, QTY & Bonus freely.`;
      } else {
        line.rate = med.default_rate ?? 0;
      }
    }
  }

  function renderInvoiceLines() {
    const tbody = $("#invoiceLinesBody");
    if (!state.lines.length) state.lines.push(createEmptyLine());

    tbody.innerHTML = state.lines
      .map((line, idx) => {
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        const batches = med ? med.batches || [] : [];
        const medOpts = ['<option value="">-- Select Medicine --</option>'].concat(
          state.medicines.map(
            (m) =>
              `<option value="${m.id}" ${String(m.id) === String(line.medicine_id) ? "selected" : ""}>${esc(m.name)}</option>`
          )
        );
        const batchOpts = ['<option value="">-- Select Batch --</option>'].concat(
          batches.map(
            (b) => {
              const rateTxt = b.default_rate !== null && b.default_rate !== undefined ? ` | Rate ${fmtNum(b.default_rate, 2)}` : "";
              return `<option value="${b.id}" ${String(b.id) === String(line.batch_id) ? "selected" : ""}>${esc(b.batch_no)} (MRP ${fmtNum(b.mrp)}${rateTxt} | ${esc(b.expiry_date)} | Stk: ${fmtNum(b.stock_qty ?? 0)})</option>`;
            }
          )
        );

        return `
          <tr data-idx="${idx}">
            <td class="sno-cell">${idx + 1}</td>
            <td>
              <select class="line-med-select" data-idx="${idx}">
                ${medOpts.join("")}
              </select>
            </td>
            <td>
              <select class="line-batch-select" data-idx="${idx}">
                ${batchOpts.join("")}
              </select>
            </td>
            <td><input type="text" class="line-field" data-idx="${idx}" data-field="hsn_code" value="${esc(line.hsn_code)}" /></td>
            <td><input type="number" step="any" min="0" class="line-field num-input" data-idx="${idx}" data-field="qty" value="${esc(line.qty)}" /></td>
            <td><input type="text" class="line-field" data-idx="${idx}" data-field="unit" value="${esc(line.unit || "BOX")}" /></td>
            <td><input type="number" step="any" min="0" class="line-field num-input" data-idx="${idx}" data-field="bonus" value="${esc(line.bonus ?? 0)}" /></td>
            <td><input type="number" step="any" min="0" class="line-field num-input" data-idx="${idx}" data-field="mrp" value="${esc(line.mrp ?? 0)}" /></td>
            <td><input type="number" step="any" min="0" class="line-field num-input" data-idx="${idx}" data-field="rev_mrp" value="${esc(line.rev_mrp ?? "")}" placeholder="-" /></td>
            <td><input type="text" class="line-field" data-idx="${idx}" data-field="expiry_date" value="${esc(line.expiry_date)}" placeholder="Feb-28" /></td>
            <td><input type="number" step="0.01" min="0" class="line-field num-input" data-idx="${idx}" data-field="rate" value="${esc(line.rate ?? 0)}" /></td>
            <td class="calc-cell cell-line-total">0</td>
            <td><input type="number" step="0.01" min="0" class="line-field num-input" data-idx="${idx}" data-field="sgst_rate" value="${esc(line.sgst_rate ?? 2.5)}" /></td>
            <td class="calc-cell cell-sgst-amt">0</td>
            <td><input type="number" step="0.01" min="0" class="line-field num-input" data-idx="${idx}" data-field="cgst_rate" value="${esc(line.cgst_rate ?? 2.5)}" /></td>
            <td class="calc-cell cell-cgst-amt">0</td>
            <td class="calc-cell cell-total-amt">0</td>
            <td style="text-align:center;">
              <button type="button" class="row-del-btn" data-idx="${idx}" title="Remove row">&times;</button>
            </td>
          </tr>
        `;
      })
      .join("");

    updateSummaryUI();
  }

  function buildInvoicePayload() {
    const customerId = $("#invCustomerSelect").value;
    const cust = state.customers.find((c) => String(c.id) === String(customerId));
    if (!cust) {
      throw new Error("Please select a Customer / Distributor.");
    }
    const invoiceNumber = $("#invNumber").value.trim();
    if (!invoiceNumber) {
      throw new Error("Please enter an Invoice #.");
    }
    const invoiceDate = isoToDmy($("#invDate").value);
    if (!invoiceDate) {
      throw new Error("Please select an Invoice Date.");
    }

    const validItems = state.lines
      .filter((l) => l.particular && String(l.particular).trim() !== "")
      .map((l) => ({
        medicine_id: l.medicine_id ? Number(l.medicine_id) : null,
        batch_id: l.batch_id ? Number(l.batch_id) : null,
        particular: String(l.particular).trim(),
        batch_no: String(l.batch_no || "").trim(),
        hsn_code: String(l.hsn_code || "").trim(),
        qty: Number(l.qty || 0),
        unit: String(l.unit || "BOX").trim(),
        bonus: Number(l.bonus || 0),
        mrp: Number(l.mrp || 0),
        rev_mrp: l.rev_mrp !== "" && l.rev_mrp !== null && l.rev_mrp !== undefined ? Number(l.rev_mrp) : null,
        expiry_date: String(l.expiry_date || "").trim(),
        rate: Number(l.rate || 0),
        sgst_rate: Number(l.sgst_rate ?? 2.5),
        cgst_rate: Number(l.cgst_rate ?? 2.5),
      }));

    if (!validItems.length) {
      throw new Error("Please add at least one medicine line item.");
    }

    return {
      invoice_number: invoiceNumber,
      invoice_date: invoiceDate,
      customer_id: cust.id,
      customer_name: cust.name,
      customer_address1: cust.address_line1,
      customer_address2: cust.address_line2,
      customer_phone: cust.phone,
      customer_dl_no: cust.dl_no,
      customer_gstin: cust.gstin,
      items: validItems,
    };
  }

  async function saveInvoice(andDownloadPdf = false) {
    try {
      const payload = buildInvoicePayload();
      let saved;
      if (state.editingInvoiceId) {
        saved = await api(`/api/invoices/${state.editingInvoiceId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast(`Invoice #${saved.invoice_number} updated.`);
      } else {
        saved = await api("/api/invoices", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        state.editingInvoiceId = saved.id;
        $("#builderTitle").textContent = `Editing Invoice #${saved.invoice_number}`;
        showToast(`Invoice #${saved.invoice_number} saved.`);
      }
      await loadAll();
      if (andDownloadPdf) {
        window.location.href = `/api/invoices/${saved.id}/pdf?download=1`;
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function previewDraftPdf() {
    try {
      const payload = buildInvoicePayload();
      const res = await fetch("/api/invoices/preview-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error("Failed to generate PDF preview.");
      const blob = await res.blob();
      openPdfBlobModal(blob, `Invoice_${payload.invoice_number}.pdf`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function openPdfBlobModal(blob, filename) {
    if (state.activePdfBlobUrl) URL.revokeObjectURL(state.activePdfBlobUrl);
    const url = URL.createObjectURL(blob);
    state.activePdfBlobUrl = url;
    $("#modalPdfTitle").textContent = filename;
    $("#pdfPreviewFrame").src = url;
    $("#btnPdfDownloadLink").href = url;
    $("#btnPdfDownloadLink").download = filename;
    openModal("modalPdf");
  }

  async function openSavedInvoicePdfModal(id, invNum) {
    try {
      const res = await fetch(`/api/invoices/${id}/pdf`);
      if (!res.ok) throw new Error("Failed to load PDF.");
      const blob = await res.blob();
      openPdfBlobModal(blob, `Invoice_${invNum}.pdf`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // --- Invoices History ---
  function renderInvoicesHistory() {
    const q = ($("#searchInvoices").value || "").trim().toLowerCase();
    const rows = state.invoices.filter((inv) => {
      if (!q) return true;
      return (
        String(inv.invoice_number).toLowerCase().includes(q) ||
        String(inv.customer_name).toLowerCase().includes(q) ||
        String(inv.invoice_date).toLowerCase().includes(q)
      );
    });

    const tbody = $("#invoicesHistoryBody");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;color:#64748b;padding:24px;">No invoices found.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map(
        (inv) => `
        <tr>
          <td><strong>#${esc(inv.invoice_number)}</strong></td>
          <td>${esc(inv.invoice_date)}</td>
          <td>
            <strong>${esc(inv.customer_name)}</strong>
            ${inv.customer_gstin ? `<div style="font-size:11.5px;color:#64748b;">GSTIN: ${esc(inv.customer_gstin)}</div>` : ""}
          </td>
          <td>${inv.item_count ?? "-"}</td>
          <td class="num">${fmtNum(inv.subtotal, 2)}</td>
          <td class="num">${fmtNum(inv.total_cgst, 2)}</td>
          <td class="num">${fmtNum(inv.total_sgst, 2)}</td>
          <td class="num"><strong>&#8377; ${inv.total_value}</strong></td>
          <td>
            <div class="actions-cell">
              <button type="button" class="btn btn-sm btn-secondary inv-act-view" data-id="${inv.id}" data-num="${esc(inv.invoice_number)}">View PDF</button>
              <a class="btn btn-sm btn-primary" href="/api/invoices/${inv.id}/pdf?download=1">Download</a>
              <button type="button" class="btn btn-sm btn-ghost inv-act-edit" data-id="${inv.id}">Edit</button>
              <button type="button" class="btn btn-sm btn-ghost inv-act-dup" data-id="${inv.id}">Duplicate</button>
              <button type="button" class="btn btn-sm btn-danger inv-act-del" data-id="${inv.id}" data-num="${esc(inv.invoice_number)}">Delete</button>
            </div>
          </td>
        </tr>
      `
      )
      .join("");
  }

  async function loadInvoiceIntoBuilder(invoiceId, duplicate = false) {
    try {
      const inv = await api(`/api/invoices/${invoiceId}`);
      if (duplicate) {
        state.editingInvoiceId = null;
        $("#builderTitle").textContent = "Create GST Invoice (Duplicated)";
        $("#invNumber").value = state.settings ? String(state.settings.next_invoice_number) : "";
        $("#invDate").value = todayIso();
      } else {
        state.editingInvoiceId = inv.id;
        $("#builderTitle").textContent = `Editing Invoice #${inv.invoice_number}`;
        $("#invNumber").value = inv.invoice_number;
        $("#invDate").value = dmyToIso(inv.invoice_date);
      }
      if (inv.customer_id) {
        $("#invCustomerSelect").value = String(inv.customer_id);
      }
      await onCustomerSelected();

      state.lines = (inv.items || []).map((it) => ({
        medicine_id: it.medicine_id || "",
        batch_id: it.batch_id || "",
        particular: it.particular || "",
        batch_no: it.batch_no || "",
        hsn_code: it.hsn_code || "",
        qty: it.qty ?? 1,
        unit: it.unit || "BOX",
        bonus: it.bonus ?? 0,
        mrp: it.mrp ?? 0,
        rev_mrp: it.rev_mrp ?? "",
        expiry_date: it.expiry_date || "",
        rate: it.rate ?? 0,
        sgst_rate: it.sgst_rate ?? 2.5,
        cgst_rate: it.cgst_rate ?? 2.5,
      }));
      renderInvoiceLines();
      switchTab("invoice-builder");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // --- Customers CRUD ---
  function renderCustomersTable() {
    const q = ($("#searchCustomers").value || "").trim().toLowerCase();
    const rows = state.customers.filter((c) => {
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        (c.gstin || "").toLowerCase().includes(q) ||
        (c.dl_no || "").toLowerCase().includes(q) ||
        (c.phone || "").toLowerCase().includes(q)
      );
    });

    const tbody = $("#customersTableBody");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#64748b;padding:24px;">No customers found.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map(
        (c) => `
        <tr>
          <td><strong>${esc(c.name)}</strong></td>
          <td>${esc([c.address_line1, c.address_line2].filter(Boolean).join(", "))}</td>
          <td>${esc(c.phone)}</td>
          <td>${esc(c.dl_no)}</td>
          <td>${esc(c.gstin)}</td>
          <td>
            <div class="actions-cell">
              <button type="button" class="btn btn-sm btn-ghost cust-edit" data-id="${c.id}">Edit</button>
              <button type="button" class="btn btn-sm btn-danger cust-del" data-id="${c.id}" data-name="${esc(c.name)}">Delete</button>
            </div>
          </td>
        </tr>
      `
      )
      .join("");
  }

  function openCustomerModal(cust = null, quickSelectOnSave = false) {
    state.quickContext = quickSelectOnSave ? "selectCustomer" : null;
    $("#modalCustomerTitle").textContent = cust ? "Edit Customer / Distributor" : "Add Customer / Distributor";
    $("#custId").value = cust ? cust.id : "";
    $("#custName").value = cust ? cust.name : "";
    $("#custAddr1").value = cust ? cust.address_line1 : "";
    $("#custAddr2").value = cust ? cust.address_line2 : "";
    $("#custPhone").value = cust ? cust.phone : "";
    $("#custDlNo").value = cust ? cust.dl_no : "";
    $("#custGstin").value = cust ? cust.gstin : "";
    openModal("modalCustomer");
    $("#custName").focus();
  }

  // --- Medicines & Batches CRUD ---
  function renderMedicinesGrid() {
    const q = ($("#searchMedicines").value || "").trim().toLowerCase();
    const meds = state.medicines.filter((m) => {
      if (!q) return true;
      const batchMatch = (m.batches || []).some((b) => b.batch_no.toLowerCase().includes(q));
      return m.name.toLowerCase().includes(q) || (m.hsn_code || "").toLowerCase().includes(q) || batchMatch;
    });

    const container = $("#medicinesContainer");
    if (!meds.length) {
      container.innerHTML = '<div class="card" style="color:#64748b;">No medicines found. Click "+ Add Medicine" to add one.</div>';
      return;
    }

    container.innerHTML = meds
      .map((m) => {
        const batches = m.batches || [];
        const batchRows = batches.length
          ? batches
              .map(
                (b) => `
              <tr>
                <td><strong>${esc(b.batch_no)}</strong></td>
                <td>&#8377; ${fmtNum(b.mrp)}</td>
                <td>${b.rev_mrp !== null && b.rev_mrp !== undefined ? `&#8377; ${fmtNum(b.rev_mrp)}` : "-"}</td>
                <td>${b.default_rate !== null && b.default_rate !== undefined ? `&#8377; ${fmtNum(b.default_rate, 2)}` : "-"}</td>
                <td>${esc(b.expiry_date)}</td>
                <td><strong>${fmtNum(b.stock_qty ?? 0)}</strong> ${esc(m.unit)}</td>
                <td style="text-align:right;">
                  <button type="button" class="btn btn-sm btn-secondary batch-stock-in" data-batch-id="${b.id}">+ Stock</button>
                  <button type="button" class="btn btn-sm btn-ghost batch-edit" data-med-id="${m.id}" data-batch-id="${b.id}">Edit</button>
                  <button type="button" class="btn btn-sm btn-danger batch-del" data-batch-id="${b.id}" data-no="${esc(b.batch_no)}">&times;</button>
                </td>
              </tr>
            `
              )
              .join("")
          : '<tr><td colspan="7" style="color:#64748b;">No batches yet. Add a batch for this medicine.</td></tr>';

        return `
          <div class="med-card">
            <div class="med-card-header">
              <div>
                <div class="med-title">${esc(m.name)}</div>
                <div class="med-meta">
                  HSN: <strong>${esc(m.hsn_code || "-")}</strong> &bull;
                  Unit: <strong>${esc(m.unit)}</strong> &bull;
                  GST: <strong>${fmtNum(m.default_sgst)}% + ${fmtNum(m.default_cgst)}%</strong> &bull;
                  Total Stock: <strong>${fmtNum(m.total_stock ?? 0)} ${esc(m.unit)}</strong>
                  ${m.manufacturer_name ? `&bull; Mfg: <strong>${esc(m.manufacturer_name)}</strong>` : ""}
                </div>
              </div>
              <div class="actions-cell">
                <button type="button" class="btn btn-sm btn-secondary med-add-batch" data-med-id="${m.id}">+ Batch</button>
                <button type="button" class="btn btn-sm btn-ghost med-edit" data-med-id="${m.id}">Edit</button>
                <button type="button" class="btn btn-sm btn-danger med-del" data-med-id="${m.id}" data-name="${esc(m.name)}">&times;</button>
              </div>
            </div>
            <table class="batch-table">
              <thead>
                <tr>
                  <th>Batch No</th>
                  <th>MRP</th>
                  <th>Rev MRP</th>
                  <th>Sale Rate</th>
                  <th>Expiry</th>
                  <th>Stock</th>
                  <th style="text-align:right;">Actions</th>
                </tr>
              </thead>
              <tbody>${batchRows}</tbody>
            </table>
          </div>
        `;
      })
      .join("");
  }

  function openMedicineModal(med = null) {
    $("#modalMedicineTitle").textContent = med ? "Edit Medicine" : "Add Medicine";
    $("#medId").value = med ? med.id : "";
    $("#medName").value = med ? med.name : "";
    $("#medHsn").value = med ? med.hsn_code : "";
    $("#medUnit").value = med ? med.unit : "BOX";
    $("#medSgst").value = med ? med.default_sgst : 2.5;
    $("#medCgst").value = med ? med.default_cgst : 2.5;
    $("#medRate").value = med ? med.default_rate : 0;
    $("#medManufacturer").value = med ? med.manufacturer_name || "" : "";

    $("#initialBatchSection").style.display = med ? "none" : "block";
    $("#medInitBatch").value = "";
    $("#medInitExpiry").value = "";
    $("#medInitMrp").value = "";
    $("#medInitRevMrp").value = "";
    $("#medInitStock").value = "0";
    $("#medInitThreshold").value = "10";
    openModal("modalMedicine");
    $("#medName").focus();
  }

  function openBatchModal(medicineId = null, batch = null) {
    $("#modalBatchTitle").textContent = batch ? "Edit Batch" : "Add Batch";
    $("#batchId").value = batch ? batch.id : "";
    const sel = $("#batchMedSelect");
    sel.innerHTML = state.medicines
      .map((m) => `<option value="${m.id}">${esc(m.name)}</option>`)
      .join("");
    if (medicineId) sel.value = String(medicineId);
    sel.disabled = Boolean(batch);

    $("#batchNo").value = batch ? batch.batch_no : "";
    $("#batchExpiry").value = batch ? batch.expiry_date : "";
    $("#batchMrp").value = batch ? batch.mrp : "";
    $("#batchRevMrp").value = batch && batch.rev_mrp !== null ? batch.rev_mrp : "";
    $("#batchDefRate").value = batch && batch.default_rate !== null ? batch.default_rate : "";
    $("#batchManufacturer").value = batch ? batch.manufacturer_name || "" : "";
    $("#batchStockQty").value = batch && batch.stock_qty !== undefined ? batch.stock_qty : "0";
    $("#batchLowThreshold").value = batch && batch.low_stock_threshold !== undefined ? batch.low_stock_threshold : "10";
    openModal("modalBatch");
    $("#batchNo").focus();
  }

  // --- Stock & Inventory Views ---
  const MONTH_MAP = {
    jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5,
    jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11,
  };

  function parseExpiryEndDate(expStr) {
    if (!expStr) return null;
    const s = String(expStr).trim();
    const m1 = /^([A-Za-z]{3})[-/\s](\d{2,4})$/.exec(s);
    if (m1) {
      const mo = MONTH_MAP[m1[1].toLowerCase()];
      if (mo !== undefined) {
        const yr = m1[2].length === 2 ? 2000 + Number(m1[2]) : Number(m1[2]);
        return new Date(yr, mo + 1, 0);
      }
    }
    const m2 = /^(\d{1,2})[-/](\d{2,4})$/.exec(s);
    if (m2) {
      const mo = Number(m2[1]) - 1;
      const yr = m2[2].length === 2 ? 2000 + Number(m2[2]) : Number(m2[2]);
      if (mo >= 0 && mo <= 11) return new Date(yr, mo + 1, 0);
    }
    return null;
  }

  function isExpiringSoonOrExpired(expStr) {
    const expDate = parseExpiryEndDate(expStr);
    if (!expDate) return { flag: false, expired: false };
    const now = new Date();
    const diffDays = (expDate - now) / (1000 * 60 * 60 * 24);
    return { flag: diffDays <= 90, expired: diffDays < 0 };
  }

  function renderStockView() {
    const rows = state.stock || [];
    const totalBatches = rows.length;
    const totalUnits = roundTo(rows.reduce((acc, r) => acc + Math.max(0, Number(r.stock_qty || 0)), 0), 2);
    let lowCount = 0;
    let outCount = 0;
    let expCount = 0;

    rows.forEach((r) => {
      const stk = Number(r.stock_qty || 0);
      const thr = Number(r.low_stock_threshold ?? 10);
      if (stk <= 0) outCount += 1;
      else if (stk <= thr) lowCount += 1;
      if (isExpiringSoonOrExpired(r.expiry_date).flag) expCount += 1;
    });

    $("#kpiBatches").textContent = String(totalBatches);
    $("#kpiTotalUnits").textContent = fmtNum(totalUnits);
    $("#kpiLowStock").textContent = String(lowCount);
    $("#kpiOutStock").textContent = String(outCount);
    $("#kpiExpiring").textContent = String(expCount);

    const q = ($("#searchStock").value || "").trim().toLowerCase();
    const statusFilter = $("#filterStockStatus").value || "all";

    const filtered = rows.filter((r) => {
      const stk = Number(r.stock_qty || 0);
      const thr = Number(r.low_stock_threshold ?? 10);
      const exp = isExpiringSoonOrExpired(r.expiry_date);
      if (statusFilter === "low" && !(stk > 0 && stk <= thr)) return false;
      if (statusFilter === "out" && !(stk <= 0)) return false;
      if (statusFilter === "expiring" && !exp.flag) return false;
      if (!q) return true;
      return (
        r.particular.toLowerCase().includes(q) ||
        r.batch_no.toLowerCase().includes(q) ||
        (r.manufacturer_name || "").toLowerCase().includes(q) ||
        (r.hsn_code || "").toLowerCase().includes(q)
      );
    });

    const tbody = $("#stockTableBody");
    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;color:#64748b;padding:20px;">No batches match filter.</td></tr>';
    } else {
      tbody.innerHTML = filtered
        .map((r) => {
          const stk = Number(r.stock_qty || 0);
          const thr = Number(r.low_stock_threshold ?? 10);
          const exp = isExpiringSoonOrExpired(r.expiry_date);
          let badge = '<span class="badge badge-ok">In Stock</span>';
          if (stk < 0) badge = '<span class="badge badge-danger">Negative</span>';
          else if (stk === 0) badge = '<span class="badge badge-danger">Out of Stock</span>';
          else if (stk <= thr) badge = '<span class="badge badge-warn">Low Stock</span>';

          const expBadge = exp.expired
            ? ' <span class="badge badge-danger">Expired</span>'
            : exp.flag
              ? ' <span class="badge badge-warn">Expiring</span>'
              : "";

          return `
            <tr>
              <td><strong>${esc(r.particular)}</strong></td>
              <td>${esc(r.manufacturer_name || "-")}</td>
              <td>${esc(r.batch_no)}</td>
              <td>${esc(r.hsn_code)}</td>
              <td class="num">&#8377; ${fmtNum(r.mrp)}</td>
              <td>${esc(r.expiry_date)}${expBadge}</td>
              <td class="num"><strong>${fmtNum(stk)}</strong> ${esc(r.unit)}</td>
              <td class="num">${fmtNum(thr)}</td>
              <td>${badge}</td>
              <td>
                <div class="actions-cell">
                  <button type="button" class="btn btn-sm btn-primary stk-in-btn" data-batch-id="${r.batch_id}">+ Stock In</button>
                  <button type="button" class="btn btn-sm btn-ghost stk-hist-btn" data-batch-id="${r.batch_id}">History</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("");
    }

    const mvBody = $("#stockMovementsBody");
    const mvs = state.stockMovements || [];
    if (!mvs.length) {
      mvBody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:#64748b;padding:18px;">No stock movements recorded yet.</td></tr>';
    } else {
      mvBody.innerHTML = mvs
        .map((m) => {
          const chg = Number(m.change_qty || 0);
          const cls = chg >= 0 ? "badge-ok" : "badge-warn";
          const sign = chg > 0 ? `+${fmtNum(chg)}` : fmtNum(chg);
          return `
            <tr>
              <td>${esc(m.created_at)}</td>
              <td><span class="badge badge-info">${esc(m.movement_type)}</span></td>
              <td><strong>${esc(m.particular)}</strong></td>
              <td>${esc(m.batch_no)}</td>
              <td class="num"><span class="badge ${cls}">${sign}</span></td>
              <td class="num"><strong>${fmtNum(m.balance_after)}</strong></td>
              <td>${esc(m.reference)}</td>
              <td>${esc(m.notes)}</td>
            </tr>
          `;
        })
        .join("");
    }
  }

  function openStockAdjustModal(batchId = null) {
    const sel = $("#stockBatchSelect");
    const rows = state.stock || [];
    if (!rows.length) {
      showToast("Add a medicine & batch first.", true);
      return;
    }
    sel.innerHTML = rows
      .map(
        (r) =>
          `<option value="${r.batch_id}">${esc(r.particular)} — Batch ${esc(r.batch_no)} (Current: ${fmtNum(r.stock_qty)} ${esc(r.unit)})</option>`
      )
      .join("");
    if (batchId) sel.value = String(batchId);
    $("#stockMoveType").value = "PURCHASE";
    $("#stockChangeQty").value = "";
    $("#stockReference").value = "";
    $("#stockNotes").value = "";
    openModal("modalStockAdjust");
    $("#stockChangeQty").focus();
  }

  // --- Manufacturers & Stock-In (New Batch Arrivals) ---
  function switchStockSubtab(subtab) {
    state.activeStockSubtab = subtab;
    $$(".stock-subtab").forEach((b) => b.classList.toggle("active", b.dataset.stockSubtab === subtab));
    $$(".stock-subpanel").forEach((p) => p.classList.toggle("hidden", p.id !== `stock-panel-${subtab}`));
  }

  function renderManufacturerDatalist() {
    const dl = $("#manufacturerDatalist");
    if (!dl) return;
    dl.innerHTML = state.manufacturers.map((m) => `<option value="${esc(m.name)}">`).join("");
  }

  function renderManufacturersTable() {
    const tbody = $("#manufacturersTableBody");
    if (!tbody) return;
    const rows = state.manufacturers || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#64748b;padding:22px;">No manufacturing companies added yet.</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (m) => `
      <tr>
        <td><strong>${esc(m.name)}</strong></td>
        <td>${esc(m.address)}</td>
        <td>${esc(m.phone)}</td>
        <td>${esc(m.dl_no)}</td>
        <td>${esc(m.gstin)}</td>
        <td>
          <div class="actions-cell">
            <button type="button" class="btn btn-sm btn-ghost mfg-edit" data-id="${m.id}">Edit</button>
            <button type="button" class="btn btn-sm btn-danger mfg-del" data-id="${m.id}" data-name="${esc(m.name)}">Delete</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function openManufacturerModal(mfg = null, quickFillReceive = false) {
    state.quickContext = quickFillReceive ? "fillReceiveMfg" : null;
    $("#modalMfgTitle").textContent = mfg ? "Edit Manufacturing Company" : "Add Manufacturing Company";
    $("#mfgId").value = mfg ? mfg.id : "";
    $("#mfgName").value = mfg ? mfg.name : "";
    $("#mfgAddress").value = mfg ? mfg.address : "";
    $("#mfgPhone").value = mfg ? mfg.phone : "";
    $("#mfgDlNo").value = mfg ? mfg.dl_no : "";
    $("#mfgGstin").value = mfg ? mfg.gstin : "";
    openModal("modalManufacturer");
    $("#mfgName").focus();
  }

  function renderPurchasesTable() {
    const tbody = $("#purchasesTableBody");
    if (!tbody) return;
    const rows = state.purchases || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;color:#64748b;padding:22px;">No manufacturer stock-in receipts yet.</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (p) => `
      <tr>
        <td>${esc(p.receipt_date)}</td>
        <td><strong>${esc(p.bill_number)}</strong></td>
        <td><strong>${esc(p.manufacturer_name)}</strong></td>
        <td>${p.item_count}</td>
        <td class="num"><strong>+${fmtNum(p.total_units)}</strong></td>
        <td class="num">${fmtNum(p.subtotal, 2)}</td>
        <td class="num">${fmtNum(p.total_gst, 2)}</td>
        <td class="num"><strong>&#8377; ${fmtNum(p.total_amount, 2)}</strong></td>
        <td>
          <div class="actions-cell">
            <button type="button" class="btn btn-sm btn-secondary pur-view" data-id="${p.id}">View Batches</button>
            <button type="button" class="btn btn-sm btn-danger pur-del" data-id="${p.id}" data-bill="${esc(p.bill_number)}">Delete &amp; Reverse</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function createEmptyRecLine() {
    return {
      medicine_id: "",
      mode: "new",
      batch_id: "",
      batch_no: "",
      mrp: "",
      rev_mrp: "",
      expiry_date: "",
      qty: 10,
      free_qty: 0,
      purchase_rate: 0,
      sale_rate: "",
      gst_rate: 5,
    };
  }

  function openReceiveStockModal() {
    $("#recMfgName").value = state.manufacturers.length === 1 ? state.manufacturers[0].name : "";
    $("#recBillNo").value = "";
    $("#recDate").value = todayIso();
    $("#recNotes").value = "";
    state.recLines = [createEmptyRecLine()];
    renderRecLines();
    openModal("modalReceiveStock");
  }

  function updateRecSummary() {
    let units = 0;
    let sub = 0;
    let gst = 0;
    state.recLines.forEach((l, idx) => {
      const q = Number(l.qty || 0);
      const f = Number(l.free_qty || 0);
      const r = Number(l.purchase_rate || 0);
      const g = Number(l.gst_rate ?? 5);
      const lt = roundTo(q * r, 2);
      const ga = roundTo((lt * g) / 100, 2);
      units += q + f;
      sub += lt;
      gst += ga;
      const tr = $(`#recLinesBody tr[data-idx="${idx}"]`);
      if (tr) tr.querySelector(".rec-line-tot").textContent = fmtNum(lt + ga, 2);
    });
    $("#recSumUnits").textContent = fmtNum(units);
    $("#recSumSubtotal").textContent = fmtNum(sub, 2);
    $("#recSumGst").textContent = fmtNum(gst, 2);
    $("#recSumTotal").textContent = fmtNum(sub + gst, 2);
  }

  function renderRecLines() {
    const tbody = $("#recLinesBody");
    if (!tbody) return;
    if (!state.recLines.length) state.recLines = [createEmptyRecLine()];

    tbody.innerHTML = state.recLines
      .map((l, idx) => {
        const med = state.medicines.find((m) => String(m.id) === String(l.medicine_id));
        const batches = med ? med.batches || [] : [];
        const medOpts = ['<option value="">-- Select Medicine --</option>'].concat(
          state.medicines.map(
            (m) => `<option value="${m.id}" ${String(m.id) === String(l.medicine_id) ? "selected" : ""}>${esc(m.name)}</option>`
          )
        );
        const isExisting = l.mode === "existing";
        const batchCell = isExisting
          ? `<select class="rec-batch-select" data-idx="${idx}">
              <option value="">-- Select Batch --</option>
              ${batches
                .map(
                  (b) =>
                    `<option value="${b.id}" ${String(b.id) === String(l.batch_id) ? "selected" : ""}>${esc(b.batch_no)} (Stk: ${fmtNum(b.stock_qty ?? 0)} | ${esc(b.expiry_date)})</option>`
                )
                .join("")}
            </select>`
          : `<input type="text" class="rec-field" data-idx="${idx}" data-field="batch_no" value="${esc(l.batch_no)}" placeholder="New Batch No" />`;

        return `
          <tr data-idx="${idx}">
            <td><select class="rec-med-select" data-idx="${idx}">${medOpts.join("")}</select></td>
            <td>
              <select class="rec-mode-select" data-idx="${idx}">
                <option value="new" ${!isExisting ? "selected" : ""}>New Batch</option>
                <option value="existing" ${isExisting ? "selected" : ""}>Existing Batch</option>
              </select>
            </td>
            <td>${batchCell}</td>
            <td><input type="number" step="0.01" class="rec-field num-input" data-idx="${idx}" data-field="mrp" value="${esc(l.mrp)}" ${isExisting ? "disabled" : ""} placeholder="MRP" /></td>
            <td><input type="number" step="0.01" class="rec-field num-input" data-idx="${idx}" data-field="rev_mrp" value="${esc(l.rev_mrp)}" ${isExisting ? "disabled" : ""} placeholder="-" /></td>
            <td><input type="text" class="rec-field" data-idx="${idx}" data-field="expiry_date" value="${esc(l.expiry_date)}" ${isExisting ? "disabled" : ""} placeholder="Mar-29" /></td>
            <td><input type="number" step="any" min="0" class="rec-field num-input" data-idx="${idx}" data-field="qty" value="${esc(l.qty)}" /></td>
            <td><input type="number" step="any" min="0" class="rec-field num-input" data-idx="${idx}" data-field="free_qty" value="${esc(l.free_qty)}" /></td>
            <td><input type="number" step="0.01" min="0" class="rec-field num-input" data-idx="${idx}" data-field="purchase_rate" value="${esc(l.purchase_rate)}" /></td>
            <td><input type="number" step="0.01" min="0" class="rec-field num-input" data-idx="${idx}" data-field="sale_rate" value="${esc(l.sale_rate)}" ${isExisting ? "disabled" : ""} placeholder="Sale Rate" /></td>
            <td><input type="number" step="0.01" min="0" class="rec-field num-input" data-idx="${idx}" data-field="gst_rate" value="${esc(l.gst_rate)}" /></td>
            <td class="calc-cell rec-line-tot">0</td>
            <td style="text-align:center;"><button type="button" class="row-del-btn rec-del-row" data-idx="${idx}">&times;</button></td>
          </tr>
        `;
      })
      .join("");
    updateRecSummary();
  }

  // --- GST Reports Views ---
  function renderGstCustomerFilter() {
    const sel = $("#gstCustomerFilter");
    if (!sel) return;
    const prev = sel.value;
    const opts = ['<option value="">All Customers</option>'].concat(
      state.customers.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`)
    );
    sel.innerHTML = opts.join("");
    if (prev) sel.value = prev;
  }

  function getGstQueryString(extra = {}) {
    const params = new URLSearchParams();
    const fromVal = $("#gstFromDate").value;
    const toVal = $("#gstToDate").value;
    const custVal = $("#gstCustomerFilter").value;
    if (fromVal) params.set("from", isoToDmy(fromVal));
    if (toVal) params.set("to", isoToDmy(toVal));
    if (custVal) params.set("customer_id", custVal);
    Object.entries(extra).forEach(([k, v]) => params.set(k, String(v)));
    return params.toString();
  }

  async function loadGstReport() {
    try {
      const qs = getGstQueryString();
      state.gstReport = await api(`/api/reports/gst${qs ? `?${qs}` : ""}`);
      renderGstReport();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderGstReport() {
    const rep = state.gstReport;
    if (!rep) return;
    const s = rep.summary;
    $("#gstKpiInvoices").textContent = String(s.invoice_count);
    $("#gstKpiTaxable").textContent = `₹ ${fmtNum(s.taxable_total, 2)}`;
    $("#gstKpiCgst").textContent = `₹ ${fmtNum(s.total_cgst, 2)}`;
    $("#gstKpiSgst").textContent = `₹ ${fmtNum(s.total_sgst, 2)}`;
    $("#gstKpiTotalGst").textContent = `₹ ${fmtNum(s.total_gst, 2)}`;
    $("#gstKpiGrand").textContent = `₹ ${fmtNum(s.grand_total, 2)}`;

    const thead = $("#gstReportHead");
    const tbody = $("#gstReportBody");
    const sub = state.activeGstSubtab;

    if (sub === "hsn") {
      thead.innerHTML = `
        <tr>
          <th>HSN Code</th>
          <th>Particulars</th>
          <th>Unit</th>
          <th class="num">GST %</th>
          <th class="num">Qty</th>
          <th class="num">Bonus</th>
          <th class="num">Taxable Value</th>
          <th class="num">CGST</th>
          <th class="num">SGST</th>
          <th class="num">Total GST</th>
          <th class="num">Total Amount</th>
        </tr>`;
      const rows = rep.hsn_summary || [];
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
            <tr>
              <td><strong>${esc(r.hsn_code)}</strong></td>
              <td>${esc(r.description)}</td>
              <td>${esc(r.unit)}</td>
              <td class="num">${fmtNum(r.gst_rate)}%</td>
              <td class="num">${fmtNum(r.total_qty)}</td>
              <td class="num">${fmtNum(r.total_bonus)}</td>
              <td class="num">${fmtNum(r.taxable_value, 2)}</td>
              <td class="num">${fmtNum(r.cgst_amount, 2)}</td>
              <td class="num">${fmtNum(r.sgst_amount, 2)}</td>
              <td class="num">${fmtNum(r.total_gst, 2)}</td>
              <td class="num"><strong>${fmtNum(r.total_amount, 2)}</strong></td>
            </tr>`
            )
            .join("")
        : '<tr><td colspan="11" style="text-align:center;color:#64748b;padding:22px;">No HSN records for selected filter.</td></tr>';
    } else if (sub === "rates") {
      thead.innerHTML = `
        <tr>
          <th>GST Slab</th>
          <th class="num">Line Items</th>
          <th class="num">Taxable Value</th>
          <th class="num">CGST</th>
          <th class="num">SGST</th>
          <th class="num">Total GST</th>
          <th class="num">Total Amount</th>
        </tr>`;
      const rows = rep.rate_summary || [];
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
            <tr>
              <td><strong>${esc(r.gst_label)}</strong></td>
              <td class="num">${r.line_count}</td>
              <td class="num">${fmtNum(r.taxable_value, 2)}</td>
              <td class="num">${fmtNum(r.cgst_amount, 2)}</td>
              <td class="num">${fmtNum(r.sgst_amount, 2)}</td>
              <td class="num">${fmtNum(r.total_gst, 2)}</td>
              <td class="num"><strong>${fmtNum(r.total_amount, 2)}</strong></td>
            </tr>`
            )
            .join("")
        : '<tr><td colspan="7" style="text-align:center;color:#64748b;padding:22px;">No tax rate records for selected filter.</td></tr>';
    } else if (sub === "customers") {
      thead.innerHTML = `
        <tr>
          <th>Customer / Distributor</th>
          <th>GSTIN</th>
          <th class="num">Invoices</th>
          <th class="num">Taxable Value</th>
          <th class="num">CGST</th>
          <th class="num">SGST</th>
          <th class="num">Total GST</th>
          <th class="num">Total Value</th>
        </tr>`;
      const rows = rep.customer_summary || [];
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
            <tr>
              <td><strong>${esc(r.customer_name)}</strong></td>
              <td>${esc(r.customer_gstin || "-")}</td>
              <td class="num">${r.invoice_count}</td>
              <td class="num">${fmtNum(r.taxable_value, 2)}</td>
              <td class="num">${fmtNum(r.total_cgst, 2)}</td>
              <td class="num">${fmtNum(r.total_sgst, 2)}</td>
              <td class="num">${fmtNum(r.total_gst, 2)}</td>
              <td class="num"><strong>&#8377; ${r.total_value}</strong></td>
            </tr>`
            )
            .join("")
        : '<tr><td colspan="8" style="text-align:center;color:#64748b;padding:22px;">No customer records for selected filter.</td></tr>';
    } else {
      thead.innerHTML = `
        <tr>
          <th>Invoice #</th>
          <th>Date</th>
          <th>Customer / Distributor</th>
          <th>Customer GSTIN</th>
          <th class="num">Taxable Total</th>
          <th class="num">CGST</th>
          <th class="num">SGST</th>
          <th class="num">Total GST</th>
          <th class="num">Round Off</th>
          <th class="num">Total Value</th>
        </tr>`;
      const rows = rep.invoices_register || [];
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
            <tr>
              <td><strong>#${esc(r.invoice_number)}</strong></td>
              <td>${esc(r.invoice_date)}</td>
              <td><strong>${esc(r.customer_name)}</strong></td>
              <td>${esc(r.customer_gstin || "-")}</td>
              <td class="num">${fmtNum(r.taxable_total, 2)}</td>
              <td class="num">${fmtNum(r.total_cgst, 2)}</td>
              <td class="num">${fmtNum(r.total_sgst, 2)}</td>
              <td class="num">${fmtNum(r.total_gst, 2)}</td>
              <td class="num">${fmtNum(r.round_off, 2)}</td>
              <td class="num"><strong>&#8377; ${r.total_value}</strong></td>
            </tr>`
            )
            .join("")
        : '<tr><td colspan="10" style="text-align:center;color:#64748b;padding:22px;">No invoices match selected filter.</td></tr>';
    }
  }

  function applyGstPreset(preset) {
    $$(".gst-preset").forEach((b) => b.classList.toggle("active", b.dataset.preset === preset));
    const now = new Date();
    const y = now.getFullYear();
    const m = now.getMonth();
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

    if (preset === "all") {
      $("#gstFromDate").value = "";
      $("#gstToDate").value = "";
    } else if (preset === "this_month") {
      $("#gstFromDate").value = iso(new Date(y, m, 1));
      $("#gstToDate").value = iso(new Date(y, m + 1, 0));
    } else if (preset === "last_month") {
      $("#gstFromDate").value = iso(new Date(y, m - 1, 1));
      $("#gstToDate").value = iso(new Date(y, m, 0));
    } else if (preset === "fy") {
      const fyStartYear = m >= 3 ? y : y - 1;
      $("#gstFromDate").value = iso(new Date(fyStartYear, 3, 1));
      $("#gstToDate").value = iso(new Date(fyStartYear + 1, 2, 31));
    }
    loadGstReport();
  }

  // --- Event Wiring ---
  function bindEvents() {
    $$(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    $$("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.close));
    });

    $$(".modal-backdrop").forEach((bd) => {
      bd.addEventListener("click", () => {
        const modal = bd.closest(".modal");
        if (modal) closeModal(modal.id);
      });
    });

    $("#invCustomerSelect").addEventListener("change", onCustomerSelected);
    $("#btnAddLineItem").addEventListener("click", () => {
      state.lines.push(createEmptyLine());
      renderInvoiceLines();
    });

    $("#invoiceLinesBody").addEventListener("change", (e) => {
      const idx = Number(e.target.dataset.idx);
      if (Number.isNaN(idx)) return;
      const line = state.lines[idx];
      if (!line) return;

      if (e.target.classList.contains("line-med-select")) {
        const medId = e.target.value;
        line.medicine_id = medId;
        const med = state.medicines.find((m) => String(m.id) === String(medId));
        if (med) {
          const firstBatch = (med.batches || [])[0] || null;
          line.batch_id = firstBatch ? firstBatch.id : "";
          applyBatchToLine(line, med, firstBatch, true);
        } else {
          line.particular = "";
          line.batch_id = "";
        }
        renderInvoiceLines();
      } else if (e.target.classList.contains("line-batch-select")) {
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        const batch = med ? (med.batches || []).find((b) => String(b.id) === String(e.target.value)) : null;
        if (batch) {
          applyBatchToLine(line, med, batch, true);
        } else {
          line.batch_id = "";
        }
        renderInvoiceLines();
      }
    });

    $("#invoiceLinesBody").addEventListener("input", (e) => {
      if (!e.target.classList.contains("line-field")) return;
      const idx = Number(e.target.dataset.idx);
      const field = e.target.dataset.field;
      const line = state.lines[idx];
      if (!line || !field) return;
      line[field] = e.target.value;
      updateSummaryUI();
    });

    $("#invoiceLinesBody").addEventListener("click", (e) => {
      if (!e.target.classList.contains("row-del-btn")) return;
      const idx = Number(e.target.dataset.idx);
      if (state.lines.length <= 1) {
        state.lines = [createEmptyLine()];
      } else {
        state.lines.splice(idx, 1);
      }
      renderInvoiceLines();
    });

    $("#btnResetInvoice").addEventListener("click", resetInvoiceBuilder);
    $("#btnSaveInvoice").addEventListener("click", () => saveInvoice(false));
    $("#btnSaveAndPdf").addEventListener("click", () => saveInvoice(true));
    $("#btnPreviewDraftPdf").addEventListener("click", previewDraftPdf);
    $("#btnGoNewInvoice").addEventListener("click", () => {
      resetInvoiceBuilder();
      switchTab("invoice-builder");
    });

    $("#btnQuickAddCustomer").addEventListener("click", () => openCustomerModal(null, true));
    $("#btnAddCustomer").addEventListener("click", () => openCustomerModal(null, false));
    $("#btnQuickAddMedicine").addEventListener("click", () => openMedicineModal(null));
    $("#btnAddMedicine").addEventListener("click", () => openMedicineModal(null));
    $("#btnQuickAddBatch").addEventListener("click", () => {
      if (!state.medicines.length) {
        showToast("Please add a medicine first.", true);
        return;
      }
      const lastMedLine = [...state.lines].reverse().find((l) => l.medicine_id);
      openBatchModal(lastMedLine ? lastMedLine.medicine_id : state.medicines[0].id, null);
    });

    $("#btnPdfPrint").addEventListener("click", () => {
      const frame = $("#pdfPreviewFrame");
      if (frame && frame.contentWindow) {
        frame.contentWindow.focus();
        frame.contentWindow.print();
      }
    });

    // Search filters
    $("#searchInvoices").addEventListener("input", renderInvoicesHistory);
    $("#searchCustomers").addEventListener("input", renderCustomersTable);
    $("#searchMedicines").addEventListener("input", renderMedicinesGrid);

    // Invoices history actions
    $("#invoicesHistoryBody").addEventListener("click", async (e) => {
      const id = e.target.dataset.id;
      if (!id) return;
      if (e.target.classList.contains("inv-act-view")) {
        openSavedInvoicePdfModal(id, e.target.dataset.num);
      } else if (e.target.classList.contains("inv-act-edit")) {
        loadInvoiceIntoBuilder(id, false);
      } else if (e.target.classList.contains("inv-act-dup")) {
        loadInvoiceIntoBuilder(id, true);
      } else if (e.target.classList.contains("inv-act-del")) {
        if (!confirm(`Delete Invoice #${e.target.dataset.num}?`)) return;
        try {
          await api(`/api/invoices/${id}`, { method: "DELETE" });
          showToast(`Deleted Invoice #${e.target.dataset.num}.`);
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    // Customer table actions
    $("#customersTableBody").addEventListener("click", async (e) => {
      const id = e.target.dataset.id;
      if (!id) return;
      if (e.target.classList.contains("cust-edit")) {
        const cust = state.customers.find((c) => String(c.id) === String(id));
        if (cust) openCustomerModal(cust, false);
      } else if (e.target.classList.contains("cust-del")) {
        if (!confirm(`Delete customer "${e.target.dataset.name}"?`)) return;
        try {
          await api(`/api/customers/${id}`, { method: "DELETE" });
          showToast("Customer deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    // Medicines & batches actions
    $("#medicinesContainer").addEventListener("click", async (e) => {
      const medId = e.target.dataset.medId;
      const batchId = e.target.dataset.batchId;

      if (e.target.classList.contains("med-add-batch")) {
        openBatchModal(medId, null);
      } else if (e.target.classList.contains("med-edit")) {
        const med = state.medicines.find((m) => String(m.id) === String(medId));
        if (med) openMedicineModal(med);
      } else if (e.target.classList.contains("med-del")) {
        if (!confirm(`Delete medicine "${e.target.dataset.name}" and all its batches?`)) return;
        try {
          await api(`/api/medicines/${medId}`, { method: "DELETE" });
          showToast("Medicine deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      } else if (e.target.classList.contains("batch-stock-in")) {
        openStockAdjustModal(batchId);
      } else if (e.target.classList.contains("batch-edit")) {
        const med = state.medicines.find((m) => String(m.id) === String(medId));
        const batch = med ? (med.batches || []).find((b) => String(b.id) === String(batchId)) : null;
        if (batch) openBatchModal(medId, batch);
      } else if (e.target.classList.contains("batch-del")) {
        if (!confirm(`Delete batch "${e.target.dataset.no}"?`)) return;
        try {
          await api(`/api/batches/${batchId}`, { method: "DELETE" });
          showToast("Batch deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    // Customer modal submit
    $("#customerForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const cid = $("#custId").value;
      const payload = {
        name: $("#custName").value.trim(),
        address_line1: $("#custAddr1").value.trim(),
        address_line2: $("#custAddr2").value.trim(),
        phone: $("#custPhone").value.trim(),
        dl_no: $("#custDlNo").value.trim(),
        gstin: $("#custGstin").value.trim(),
      };
      try {
        let saved;
        if (cid) {
          saved = await api(`/api/customers/${cid}`, { method: "PUT", body: JSON.stringify(payload) });
          showToast("Customer updated.");
        } else {
          saved = await api("/api/customers", { method: "POST", body: JSON.stringify(payload) });
          showToast("Customer added.");
        }
        closeModal("modalCustomer");
        await loadAll();
        if (state.quickContext === "selectCustomer" && saved) {
          renderCustomerSelect(saved.id);
        }
        state.quickContext = null;
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Medicine modal submit
    $("#medicineForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const mid = $("#medId").value;
      const payload = {
        name: $("#medName").value.trim(),
        hsn_code: $("#medHsn").value.trim(),
        unit: $("#medUnit").value.trim() || "BOX",
        default_sgst: Number($("#medSgst").value || 2.5),
        default_cgst: Number($("#medCgst").value || 2.5),
        default_rate: Number($("#medRate").value || 0),
        manufacturer_name: $("#medManufacturer").value.trim(),
      };
      if (!mid && $("#medInitBatch").value.trim()) {
        payload.batch_no = $("#medInitBatch").value.trim();
        payload.expiry_date = $("#medInitExpiry").value.trim();
        payload.mrp = Number($("#medInitMrp").value || 0);
        const rev = $("#medInitRevMrp").value.trim();
        payload.rev_mrp = rev !== "" ? Number(rev) : null;
        payload.stock_qty = Number($("#medInitStock").value || 0);
        payload.low_stock_threshold = Number($("#medInitThreshold").value || 10);
      }
      try {
        if (mid) {
          await api(`/api/medicines/${mid}`, { method: "PUT", body: JSON.stringify(payload) });
          showToast("Medicine updated.");
        } else {
          await api("/api/medicines", { method: "POST", body: JSON.stringify(payload) });
          showToast("Medicine added.");
        }
        closeModal("modalMedicine");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Batch modal submit
    $("#batchForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const bid = $("#batchId").value;
      const payload = {
        medicine_id: Number($("#batchMedSelect").value),
        batch_no: $("#batchNo").value.trim(),
        expiry_date: $("#batchExpiry").value.trim(),
        mrp: Number($("#batchMrp").value || 0),
        rev_mrp: $("#batchRevMrp").value.trim() !== "" ? Number($("#batchRevMrp").value) : null,
        default_rate: $("#batchDefRate").value.trim() !== "" ? Number($("#batchDefRate").value) : null,
        manufacturer_name: $("#batchManufacturer").value.trim(),
        stock_qty: $("#batchStockQty").value.trim() !== "" ? Number($("#batchStockQty").value) : 0,
        low_stock_threshold: $("#batchLowThreshold").value.trim() !== "" ? Number($("#batchLowThreshold").value) : 10,
      };
      try {
        if (bid) {
          await api(`/api/batches/${bid}`, { method: "PUT", body: JSON.stringify(payload) });
          showToast("Batch updated.");
        } else {
          await api("/api/batches", { method: "POST", body: JSON.stringify(payload) });
          showToast("Batch added.");
        }
        closeModal("modalBatch");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Settings save
    $("#btnSaveSettings").addEventListener("click", async () => {
      const payload = {
        company_name: $("#setCompanyName").value.trim(),
        company_subtitle: $("#setCompanySubtitle").value.trim(),
        address_line1: $("#setAddress1").value.trim(),
        address_line2: $("#setAddress2").value.trim(),
        phone: $("#setPhone").value.trim(),
        dl_no: $("#setDlNo").value.trim(),
        gstin: $("#setGstin").value.trim(),
        next_invoice_number: Number($("#setNextInv").value || 1),
        signatory_for: $("#setSignFor").value.trim(),
        signatory_label: $("#setSignLabel").value.trim(),
        allow_negative_stock: $("#setAllowNegStock").checked,
      };
      try {
        await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
        showToast("Company settings saved.");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Stock & Inventory bindings
    $("#searchStock").addEventListener("input", renderStockView);
    $("#filterStockStatus").addEventListener("change", renderStockView);
    $("#btnOpenStockIn").addEventListener("click", () => openStockAdjustModal(null));
    $("#btnReceiveStock").addEventListener("click", openReceiveStockModal);
    $("#btnReceiveStockSub").addEventListener("click", openReceiveStockModal);
    $("#btnMedReceiveStock").addEventListener("click", openReceiveStockModal);
    $("#btnAddManufacturer").addEventListener("click", () => openManufacturerModal(null, false));
    $("#btnQuickAddMfg").addEventListener("click", () => openManufacturerModal(null, true));
    $("#btnRecQuickMed").addEventListener("click", () => openMedicineModal(null));
    $("#btnAddRecRow").addEventListener("click", () => {
      state.recLines.push(createEmptyRecLine());
      renderRecLines();
    });
    $("#btnShowAllMovements").addEventListener("click", () => loadStockData(null));

    $$(".stock-subtab").forEach((btn) => {
      btn.addEventListener("click", () => switchStockSubtab(btn.dataset.stockSubtab));
    });

    $("#recLinesBody").addEventListener("change", (e) => {
      const idx = Number(e.target.dataset.idx);
      if (Number.isNaN(idx)) return;
      const line = state.recLines[idx];
      if (!line) return;

      if (e.target.classList.contains("rec-med-select")) {
        line.medicine_id = e.target.value;
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        if (med) {
          line.gst_rate = Number(med.default_sgst || 0) + Number(med.default_cgst || 0);
          if (line.sale_rate === "" || line.sale_rate === undefined) {
            line.sale_rate = med.default_rate ?? "";
          }
          if (!$("#recMfgName").value.trim() && med.manufacturer_name) {
            $("#recMfgName").value = med.manufacturer_name;
          }
          if (line.mode === "existing") {
            const firstB = (med.batches || [])[0] || null;
            line.batch_id = firstB ? firstB.id : "";
            if (firstB) {
              line.mrp = firstB.mrp;
              line.rev_mrp = firstB.rev_mrp ?? "";
              line.expiry_date = firstB.expiry_date;
            }
          }
        }
        renderRecLines();
      } else if (e.target.classList.contains("rec-mode-select")) {
        line.mode = e.target.value;
        line.batch_id = "";
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        if (line.mode === "existing" && med && (med.batches || []).length) {
          const b = med.batches[0];
          line.batch_id = b.id;
          line.mrp = b.mrp;
          line.rev_mrp = b.rev_mrp ?? "";
          line.expiry_date = b.expiry_date;
        }
        renderRecLines();
      } else if (e.target.classList.contains("rec-batch-select")) {
        line.batch_id = e.target.value;
        const med = state.medicines.find((m) => String(m.id) === String(line.medicine_id));
        const b = med ? (med.batches || []).find((x) => String(x.id) === String(line.batch_id)) : null;
        if (b) {
          line.mrp = b.mrp;
          line.rev_mrp = b.rev_mrp ?? "";
          line.expiry_date = b.expiry_date;
        }
        renderRecLines();
      }
    });

    $("#recLinesBody").addEventListener("input", (e) => {
      if (!e.target.classList.contains("rec-field")) return;
      const idx = Number(e.target.dataset.idx);
      const field = e.target.dataset.field;
      if (state.recLines[idx] && field) {
        state.recLines[idx][field] = e.target.value;
        updateRecSummary();
      }
    });

    $("#recLinesBody").addEventListener("click", (e) => {
      if (!e.target.classList.contains("rec-del-row")) return;
      const idx = Number(e.target.dataset.idx);
      if (state.recLines.length <= 1) state.recLines = [createEmptyRecLine()];
      else state.recLines.splice(idx, 1);
      renderRecLines();
    });

    $("#receiveStockForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const mfgName = $("#recMfgName").value.trim();
        if (!mfgName) throw new Error("Please select or enter a Manufacturing Company.");
        const valid = state.recLines
          .filter((l) => l.medicine_id)
          .map((l) => ({
            medicine_id: Number(l.medicine_id),
            batch_id: l.mode === "existing" && l.batch_id ? Number(l.batch_id) : null,
            batch_no: l.mode === "new" ? String(l.batch_no || "").trim() : "",
            mrp: Number(l.mrp || 0),
            rev_mrp: l.rev_mrp !== "" && l.rev_mrp !== null ? Number(l.rev_mrp) : null,
            expiry_date: String(l.expiry_date || "").trim(),
            qty: Number(l.qty || 0),
            free_qty: Number(l.free_qty || 0),
            purchase_rate: Number(l.purchase_rate || 0),
            default_rate: l.sale_rate !== "" && l.sale_rate !== null && l.sale_rate !== undefined ? Number(l.sale_rate) : null,
            gst_rate: Number(l.gst_rate ?? 5),
          }));
        if (!valid.length) throw new Error("Please select at least one medicine batch row.");

        const matchedMfg = state.manufacturers.find((m) => m.name.toLowerCase() === mfgName.toLowerCase());
        const saved = await api("/api/purchases", {
          method: "POST",
          body: JSON.stringify({
            manufacturer_id: matchedMfg ? matchedMfg.id : null,
            manufacturer_name: mfgName,
            bill_number: $("#recBillNo").value.trim(),
            receipt_date: isoToDmy($("#recDate").value),
            notes: $("#recNotes").value.trim(),
            items: valid,
          }),
        });
        showToast(`Received ${saved.items.length} batch(es) from ${saved.manufacturer_name}.`);
        closeModal("modalReceiveStock");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#manufacturerForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const mid = $("#mfgId").value;
      const payload = {
        name: $("#mfgName").value.trim(),
        address: $("#mfgAddress").value.trim(),
        phone: $("#mfgPhone").value.trim(),
        dl_no: $("#mfgDlNo").value.trim(),
        gstin: $("#mfgGstin").value.trim(),
      };
      try {
        const saved = mid
          ? await api(`/api/manufacturers/${mid}`, { method: "PUT", body: JSON.stringify(payload) })
          : await api("/api/manufacturers", { method: "POST", body: JSON.stringify(payload) });
        showToast(mid ? "Manufacturer updated." : "Manufacturer added.");
        closeModal("modalManufacturer");
        await loadAll();
        if (state.quickContext === "fillReceiveMfg" && saved) {
          $("#recMfgName").value = saved.name;
        }
        state.quickContext = null;
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#manufacturersTableBody").addEventListener("click", async (e) => {
      const id = e.target.dataset.id;
      if (!id) return;
      if (e.target.classList.contains("mfg-edit")) {
        const m = state.manufacturers.find((x) => String(x.id) === String(id));
        if (m) openManufacturerModal(m, false);
      } else if (e.target.classList.contains("mfg-del")) {
        if (!confirm(`Delete manufacturer "${e.target.dataset.name}"?`)) return;
        try {
          await api(`/api/manufacturers/${id}`, { method: "DELETE" });
          showToast("Manufacturer deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    $("#purchasesTableBody").addEventListener("click", async (e) => {
      const id = e.target.dataset.id;
      if (!id) return;
      if (e.target.classList.contains("pur-view")) {
        try {
          const rec = await api(`/api/purchases/${id}`);
          $("#modalPurchaseTitle").textContent = `Stock-In Receipt #${rec.bill_number} — ${rec.manufacturer_name}`;
          $("#purchaseDetailBody").innerHTML = `
            <p style="margin-top:0;color:#475569;">
              Date: <strong>${esc(rec.receipt_date)}</strong> &bull;
              Company: <strong>${esc(rec.manufacturer_name)}</strong>
              ${rec.notes ? ` &bull; Notes: ${esc(rec.notes)}` : ""}
            </p>
            <table class="data-table">
              <thead>
                <tr>
                  <th>Particular</th>
                  <th>Batch No</th>
                  <th class="num">MRP</th>
                  <th>Expiry</th>
                  <th class="num">Qty In</th>
                  <th class="num">Free</th>
                  <th class="num">Pur. Rate</th>
                  <th class="num">GST %</th>
                  <th class="num">Total</th>
                </tr>
              </thead>
              <tbody>
                ${rec.items
                  .map(
                    (it) => `
                  <tr>
                    <td><strong>${esc(it.particular)}</strong></td>
                    <td>${esc(it.batch_no)}</td>
                    <td class="num">&#8377; ${fmtNum(it.mrp)}</td>
                    <td>${esc(it.expiry_date)}</td>
                    <td class="num">${fmtNum(it.qty)} ${esc(it.unit)}</td>
                    <td class="num">${fmtNum(it.free_qty)}</td>
                    <td class="num">${fmtNum(it.purchase_rate, 2)}</td>
                    <td class="num">${fmtNum(it.gst_rate)}%</td>
                    <td class="num"><strong>&#8377; ${fmtNum(it.total_amount, 2)}</strong></td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          `;
          openModal("modalPurchaseDetail");
        } catch (err) {
          showToast(err.message, true);
        }
      } else if (e.target.classList.contains("pur-del")) {
        if (!confirm(`Delete receipt #${e.target.dataset.bill} and reverse its added stock?`)) return;
        try {
          await api(`/api/purchases/${id}`, { method: "DELETE" });
          showToast("Purchase receipt deleted and stock reversed.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    $("#stockTableBody").addEventListener("click", (e) => {
      const bid = e.target.dataset.batchId;
      if (!bid) return;
      if (e.target.classList.contains("stk-in-btn")) {
        openStockAdjustModal(bid);
      } else if (e.target.classList.contains("stk-hist-btn")) {
        loadStockData(bid);
      }
    });

    $("#stockAdjustForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        batch_id: Number($("#stockBatchSelect").value),
        movement_type: $("#stockMoveType").value,
        change_qty: Number($("#stockChangeQty").value),
        reference: $("#stockReference").value.trim(),
        notes: $("#stockNotes").value.trim(),
      };
      try {
        await api("/api/stock/adjust", { method: "POST", body: JSON.stringify(payload) });
        showToast("Stock updated.");
        closeModal("modalStockAdjust");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // GST Reports bindings
    $$(".gst-preset").forEach((btn) => {
      btn.addEventListener("click", () => applyGstPreset(btn.dataset.preset));
    });
    $("#btnRunGstReport").addEventListener("click", () => {
      $$(".gst-preset").forEach((b) => b.classList.remove("active"));
      loadGstReport();
    });
    $("#gstCustomerFilter").addEventListener("change", loadGstReport);
    $$(".subtab-btn[data-gst-subtab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".subtab-btn[data-gst-subtab]").forEach((b) => b.classList.toggle("active", b === btn));
        state.activeGstSubtab = btn.dataset.gstSubtab;
        renderGstReport();
      });
    });

    $("#btnPreviewGstPdf").addEventListener("click", async () => {
      try {
        const qs = getGstQueryString();
        const res = await fetch(`/api/reports/gst/pdf${qs ? `?${qs}` : ""}`);
        if (!res.ok) throw new Error("Failed to generate GST Report PDF.");
        const blob = await res.blob();
        openPdfBlobModal(blob, "GST_Sales_Report.pdf");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#btnDownloadGstPdf").addEventListener("click", () => {
      const qs = getGstQueryString({ download: 1 });
      window.location.href = `/api/reports/gst/pdf?${qs}`;
    });

    $("#btnDownloadGstCsv").addEventListener("click", () => {
      const qs = getGstQueryString({ section: state.activeGstSubtab });
      window.location.href = `/api/reports/gst/csv?${qs}`;
    });

    // Auth & User Management bindings
    $("#loginForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#loginError").classList.add("hidden");
      try {
        const res = await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({
            username: $("#loginUsername").value.trim(),
            password: $("#loginPassword").value,
          }),
        });
        showAppShell(res.user);
        await loadAll();
      } catch (err) {
        $("#loginError").textContent = err.message;
        $("#loginError").classList.remove("hidden");
      }
    });

    $("#btnLogout").addEventListener("click", async () => {
      try {
        await api("/api/auth/logout", { method: "POST", body: "{}" });
      } catch (_) {}
      const me = await api("/api/auth/me").catch(() => ({ has_default_admin: false }));
      showLoginScreen(Boolean(me.has_default_admin));
    });

    $("#changePasswordForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const cur = $("#cpCurrent").value;
      const npw = $("#cpNew").value;
      const conf = $("#cpConfirm").value;
      if (npw !== conf) {
        showToast("New password and confirmation do not match.", true);
        return;
      }
      try {
        const res = await api("/api/auth/change-password", {
          method: "POST",
          body: JSON.stringify({ current_password: cur, new_password: npw }),
        });
        state.currentUser = res.user;
        $("#defaultPwBanner").classList.add("hidden");
        $("#cpCurrent").value = "";
        $("#cpNew").value = "";
        $("#cpConfirm").value = "";
        showToast("Password updated successfully.");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#btnAddUser").addEventListener("click", () => openUserModal(null));
    $("#usersTableBody").addEventListener("click", async (e) => {
      const id = e.target.dataset.id;
      if (!id) return;
      if (e.target.classList.contains("usr-edit")) {
        const u = state.users.find((x) => String(x.id) === String(id));
        if (u) openUserModal(u);
      } else if (e.target.classList.contains("usr-del")) {
        if (!confirm(`Delete user "${e.target.dataset.name}"?`)) return;
        try {
          await api(`/api/users/${id}`, { method: "DELETE" });
          showToast("User deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    $("#userForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const uid = $("#usrId").value;
      const payload = {
        username: $("#usrUsername").value.trim(),
        full_name: $("#usrFullName").value.trim(),
        role: $("#usrRole").value,
        is_active: $("#usrActive").checked,
      };
      const pw = $("#usrPassword").value;
      if (pw) payload.password = pw;
      try {
        if (uid) {
          await api(`/api/users/${uid}`, { method: "PUT", body: JSON.stringify(payload) });
          showToast("User updated.");
        } else {
          await api("/api/users", { method: "POST", body: JSON.stringify(payload) });
          showToast("User created.");
        }
        closeModal("modalUser");
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Backup & Restore bindings
    $("#btnCreateBackup").addEventListener("click", async () => {
      try {
        const res = await api("/api/backups", { method: "POST", body: JSON.stringify({ label: "manual" }) });
        showToast(`Backup created: ${res.filename}`);
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("#backupsTableBody").addEventListener("click", async (e) => {
      const fn = e.target.dataset.fn;
      if (!fn) return;
      if (e.target.classList.contains("bkp-restore")) {
        if (!confirm(`Restore database from "${fn}"? A safety backup of your current data will be saved first.`)) return;
        try {
          const res = await api("/api/backups/restore", { method: "POST", body: JSON.stringify({ filename: fn }) });
          showToast(`Restored "${fn}". Safety backup: ${res.safety_backup || "none"}`);
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      } else if (e.target.classList.contains("bkp-del")) {
        if (!confirm(`Delete backup "${fn}"?`)) return;
        try {
          await api(`/api/backups/${encodeURIComponent(fn)}`, { method: "DELETE" });
          showToast("Backup deleted.");
          await loadAll();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    $("#btnRestoreFromFile").addEventListener("click", async () => {
      const input = $("#backupRestoreFile");
      const file = input && input.files && input.files[0];
      if (!file) {
        showToast("Please choose a .db backup file first.", true);
        return;
      }
      if (!confirm(`Restore database from uploaded file "${file.name}"? A safety backup of your current data will be created first.`)) {
        return;
      }
      try {
        const buf = await file.arrayBuffer();
        const b64 = arrayBufferToBase64(buf);
        const res = await api("/api/backups/restore", { method: "POST", body: JSON.stringify({ content_base64: b64 }) });
        input.value = "";
        showToast(`Database restored! Safety backup: ${res.safety_backup || "none"}`);
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  async function init() {
    $("#invDate").value = todayIso();
    state.lines = [createEmptyLine()];
    bindEvents();
    try {
      const me = await api("/api/auth/me");
      if (!me.authenticated) {
        showLoginScreen(Boolean(me.has_default_admin));
        return;
      }
      showAppShell(me.user);
      await loadAll();
    } catch (err) {
      showToast(`Startup error: ${err.message}`, true);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
