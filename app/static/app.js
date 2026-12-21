// QA Device Lab: small helpers. Every button calls the JSON API, then reloads the page.

async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    credentials: "same-origin",
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && !url.startsWith("/auth/login")) { location.href = "/login"; return; }
    const err = data.error || { message: "Something went wrong" };
    const e = new Error(err.message);
    Object.assign(e, err, { status: res.status });
    throw e;
  }
  return data;
}

function toast(message, { error = false, rule = null } = {}) {
  const el = document.getElementById("toast");
  el.innerHTML = "";
  el.textContent = message;
  if (rule) { const r = document.createElement("span"); r.className = "rule"; r.textContent = `(${rule})`; el.appendChild(r); }
  el.className = "toast show" + (error ? " error" : "");
  el.dataset.testid = error ? "toast-error" : "toast-ok";
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.className = "toast"), error ? 6000 : 2500);
}

function showError(e) {
  const fields = e.details && e.details.fields;
  const extra = fields && fields.length ? ": " + fields.map(f => `${f.field} ${f.message}`).join("; ") : "";
  toast(e.message + extra, { error: true, rule: e.rule });
}

// Run an API call; on success show a message and reload, on error show a red toast.
async function act(method, url, body, okMessage) {
  try {
    await api(method, url, body);
    sessionStorage.setItem("flash", okMessage || "Done");
    location.reload();
  } catch (e) { showError(e); }
}

// datetime-local value (user's local time) -> ISO UTC string
function localToIso(value) { return value ? new Date(value).toISOString() : null; }

// ISO UTC -> value for <input type="datetime-local">
function isoToLocalInput(date) {
  const pad = n => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// Show every <time data-utc="..."> in the user's local time
function renderTimes() {
  const fmt = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  document.querySelectorAll("time[data-utc]").forEach(t => { t.textContent = fmt.format(new Date(t.dataset.utc)); });
}

function openModal(id) { document.getElementById(id).classList.add("open"); }
function closeModal(id) { document.getElementById(id).classList.remove("open"); }

function formJson(form) {
  const out = {};
  new FormData(form).forEach((v, k) => { out[k] = typeof v === "string" ? v.trim() : v; });
  return out;
}

async function logout() { await api("POST", "/auth/logout"); location.href = "/login"; }

document.addEventListener("DOMContentLoaded", () => {
  renderTimes();
  const flash = sessionStorage.getItem("flash");
  if (flash) { sessionStorage.removeItem("flash"); toast(flash); }
  document.querySelectorAll(".modal-back").forEach(m => m.addEventListener("click", e => { if (e.target === m) m.classList.remove("open"); }));
  document.addEventListener("keydown", e => { if (e.key === "Escape") document.querySelectorAll(".modal-back.open").forEach(m => m.classList.remove("open")); });
  // default times for date inputs marked data-default-hours="48"
  document.querySelectorAll("input[data-default-hours]").forEach(i => {
    const d = new Date(Date.now() + Number(i.dataset.defaultHours) * 3600e3); d.setMinutes(0, 0, 0);
    if (!i.value) i.value = isoToLocalInput(d);
  });
});

// ---------- FR-5: Audit Report dialog ----------
function localDate(d) {            // YYYY-MM-DD in the browser's time zone
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function openAudit() {
  const today = new Date(), yesterday = new Date(today.getTime() - 86400000);
  const from = document.getElementById("audit-from"), to = document.getElementById("audit-to");
  from.value = localDate(yesterday);      // default: yesterday -> today
  to.value = localDate(today);
  from.max = to.max = localDate(today);   // no future dates
  document.getElementById("audit-error").textContent = "";
  openModal("audit-modal");
}
function auditRangeError(from, to) {
  if (!from || !to) return "Choose both dates";
  if (to < from) return "'To' can't be earlier than 'From'";
  const today = localDate(new Date());
  if (from > today || to > today) return "Dates can't be in the future";
  if ((new Date(to) - new Date(from)) / 86400000 + 1 > 366) return "The range can be at most 366 days";
  return "";
}
function generateAudit(event) {
  event.preventDefault();
  const from = document.getElementById("audit-from").value, to = document.getElementById("audit-to").value;
  const error = auditRangeError(from, to);
  document.getElementById("audit-error").textContent = error;
  if (error) return false;
  let tz = "";
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { tz = ""; }
  const query = new URLSearchParams({ date_from: from, date_to: to, tz });
  window.open(`/audit/report?${query}`, "_blank");
  closeModal("audit-modal");
  return false;
}
