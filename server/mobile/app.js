(() => {
  const TOKEN_KEY = "cthulu_mobile_token";
  const USER_KEY = "cthulu_mobile_user";

  const state = {
    token: sessionStorage.getItem(TOKEN_KEY) || "",
    user: null,
    mode: "IN",
    reason: "Selling",
    item: null,
  };

  try {
    state.user = JSON.parse(sessionStorage.getItem(USER_KEY) || "null");
  } catch {
    state.user = null;
  }

  const $ = (id) => document.getElementById(id);
  const viewLogin = $("view-login");
  const viewScan = $("view-scan");
  const loginForm = $("login-form");
  const loginError = $("login-error");
  const scanForm = $("scan-form");
  const codeInput = $("code");
  const itemCard = $("item-card");
  const scanFlash = $("scan-flash");
  const outReasons = $("out-reasons");
  const inInvoiceWrap = $("in-invoice-wrap");
  const qtyInput = $("qty");

  function showFlash(msg, isError) {
    scanFlash.hidden = false;
    scanFlash.textContent = msg;
    scanFlash.classList.toggle("flash--err", !!isError);
  }

  function hideFlash() {
    scanFlash.hidden = true;
    scanFlash.textContent = "";
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(path, { ...options, headers });
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await res.json();
    } else {
      data = { detail: await res.text() };
    }
    if (!res.ok) {
      const detail = data && data.detail;
      const msg =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail.map((d) => d.msg || d).join(", ")
            : res.statusText || "Request failed";
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function setSession(token, user) {
    state.token = token;
    state.user = user;
    sessionStorage.setItem(TOKEN_KEY, token);
    sessionStorage.setItem(USER_KEY, JSON.stringify(user));
  }

  function clearSession() {
    state.token = "";
    state.user = null;
    state.item = null;
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
  }

  function showLogin() {
    viewLogin.hidden = false;
    viewScan.hidden = true;
  }

  function showScan() {
    viewLogin.hidden = true;
    viewScan.hidden = false;
    $("who").textContent = state.user
      ? `${state.user.username} · ${state.user.role}`
      : "";
    syncModeUi();
    clearItem(false);
    codeInput.focus();
  }

  function syncModeUi() {
    document.querySelectorAll(".mode__btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.mode === state.mode);
    });
    const isOut = state.mode === "OUT";
    outReasons.hidden = !isOut;
    inInvoiceWrap.hidden = isOut;
  }

  function clearItem(focusCode = true) {
    state.item = null;
    itemCard.hidden = true;
    qtyInput.value = "1";
    $("invoice").value = "";
    if (focusCode) {
      codeInput.value = "";
      codeInput.focus();
    }
  }

  function renderItem(item) {
    state.item = item;
    itemCard.hidden = false;
    $("item-sku").textContent = `Sys ${item.sys_sku} · ${item.sku || ""}`.trim();
    $("item-desc").textContent =
      item.description || item.description_ar || "(no description)";
    const loc = item.location || "no location";
    $("item-meta").textContent = `On hand ${item.qty_on_hand} · ${loc}`;
    qtyInput.value = "1";
    syncModeUi();
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    loginError.hidden = true;
    const username = $("login-user").value.trim();
    const password = $("login-pass").value;
    try {
      const data = await api("/api/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      setSession(data.token, data.user);
      showScan();
    } catch (err) {
      loginError.hidden = false;
      loginError.textContent = err.message || "Login failed";
    }
  });

  $("btn-logout").addEventListener("click", async () => {
    try {
      if (state.token) await api("/api/logout", { method: "POST", body: "{}" });
    } catch {
      /* ignore */
    }
    clearSession();
    showLogin();
  });

  document.querySelectorAll(".mode__btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mode = btn.dataset.mode;
      syncModeUi();
    });
  });

  document.querySelectorAll(".reason").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.reason = btn.dataset.reason;
      document.querySelectorAll(".reason").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
    });
  });

  $("qty-minus").addEventListener("click", () => {
    const n = Math.max(1, (parseInt(qtyInput.value, 10) || 1) - 1);
    qtyInput.value = String(n);
  });
  $("qty-plus").addEventListener("click", () => {
    const n = Math.max(1, (parseInt(qtyInput.value, 10) || 1) + 1);
    qtyInput.value = String(n);
  });

  scanForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideFlash();
    const code = codeInput.value.trim();
    if (!code) return;
    try {
      const item = await api(`/api/items/lookup?code=${encodeURIComponent(code)}`);
      renderItem(item);
    } catch (err) {
      clearItem(false);
      showFlash(err.message || "Lookup failed", true);
      codeInput.select();
    }
  });

  $("btn-clear").addEventListener("click", () => {
    hideFlash();
    clearItem(true);
  });

  $("btn-submit").addEventListener("click", async () => {
    hideFlash();
    if (!state.item) {
      showFlash("Look up a code first.", true);
      return;
    }
    const qty = parseInt(qtyInput.value, 10);
    if (!qty || qty < 1) {
      showFlash("Qty must be at least 1.", true);
      return;
    }
    if (state.mode === "OUT" && qty > state.item.qty_on_hand) {
      showFlash(`Not enough stock (on hand ${state.item.qty_on_hand}).`, true);
      return;
    }
    const body = {
      sku: state.item.sys_sku,
      direction: state.mode,
      reason: state.mode === "OUT" ? state.reason : "Receiving",
      qty,
      invoice_no: state.mode === "IN" ? $("invoice").value.trim() : "",
      note: "",
      supplier: "",
    };
    try {
      const result = await api("/api/move", {
        method: "POST",
        body: JSON.stringify(body),
      });
      showFlash(
        `${result.direction} ×${result.qty} · ${result.item.sku || result.item.sys_sku} · now ${result.qty_after}`,
        false
      );
      clearItem(true);
    } catch (err) {
      if (err.status === 401) {
        clearSession();
        showLogin();
        loginError.hidden = false;
        loginError.textContent = "Session expired. Sign in again.";
        return;
      }
      showFlash(err.message || "Move failed", true);
    }
  });

  if (state.token && state.user) {
    showScan();
  } else {
    showLogin();
  }
})();
