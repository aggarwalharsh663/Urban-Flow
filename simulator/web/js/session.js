/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// Sign-in with the one-time code after "#login=". Must load before every other script of this page.
(function () {
  const KEY = "uf-sim-session";
  const HEADER = "X-UF-Sim-Session";
  let token = "";
  try { token = sessionStorage.getItem(KEY) || ""; } catch (_) { /* storage can be blocked in frames */ }

  function keep(value) {
    token = value;
    try { value ? sessionStorage.setItem(KEY, value) : sessionStorage.removeItem(KEY); } catch (_) { /* kept in memory */ }
  }

  function notice(show) {
    let box = document.getElementById("signin-notice");
    if (!show) { if (box) box.remove(); return; }
    if (box) return;
    box = document.createElement("div");
    box.id = "signin-notice";
    box.setAttribute("role", "alert");
    box.style.cssText = "position:fixed;inset:0;z-index:10000;display:grid;place-items:center;padding:24px;background:rgba(6,10,18,.92);color:#fff;font:16px/1.5 system-ui,sans-serif;text-align:center";
    const text = document.createElement("div");
    text.style.maxWidth = "440px";
    const title = document.createElement("h2");
    title.textContent = "Please sign in";
    const hint = document.createElement("p");
    hint.textContent = "Close this tab, then open the simulator with its start file or from Urban Flow. The link they open works once.";
    text.append(title, hint);
    box.append(text);
    document.body.append(box);
  }

  async function login() {
    if (!location.hash.startsWith("#login=")) return;
    const code = new URLSearchParams(location.hash.slice(1)).get("login") || "";
    history.replaceState(null, "", location.pathname + location.search);
    try {
      const res = await fetch("/api/session/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
      const data = await res.json();
      if (res.ok && data.session) keep(data.session);
    } catch (_) { /* the next request shows the notice */ }
  }

  let ready = login();
  window.addEventListener("hashchange", () => { if (location.hash.startsWith("#login=")) ready = login().then(() => location.reload()); });

  /** fetch() for this server, with the session attached. */
  window.simFetch = async function (url, options = {}) {
    await ready;
    const headers = new Headers(options.headers || {});
    if (token) headers.set(HEADER, token);
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401) {
      keep("");
      notice(true);
      throw new Error("Not signed in");
    }
    notice(false);
    return res;
  };
})();
