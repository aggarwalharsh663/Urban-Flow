/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// Browser sign-in (UF-01). The launcher opens "/#login=<one-time code>". The page exchanges the code for an
// HttpOnly session cookie, which JavaScript can never read, plus a proof that only this page can read.
// The server wants both. Cookies reach every port of this computer, page storage does not, so neither half is
// of any use to another local server. The master token never comes here.

import { parseErrorMessage } from "./error-parser";

const PROOF_KEY = "uf-session-proof";
const PROOF_HEADER = "X-UF-Session";
let proof = null;

function readProof() {
  if (proof === null) {
    try { proof = window.localStorage.getItem(PROOF_KEY) || ""; } catch { proof = ""; }
  }
  return proof;
}

function keepProof(value) {
  proof = value;
  try {
    if (value) window.localStorage.setItem(PROOF_KEY, value);
    else window.localStorage.removeItem(PROOF_KEY);
  } catch { /* storage is blocked: signed in until this page closes */ }
}

// Signing in or out in one tab applies to the others as well
if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => { if (event.key === PROOF_KEY || event.key === null) proof = null; });
}

/** True in a signed-in browser, false in the desktop app, which needs no session. */
export const usesSession = () => typeof window !== "undefined" && Boolean(readProof());

/** fetch() for the app's own API. The proof is only ever added to addresses of this same server. */
export function authFetch(url, options = {}) {
  const own = typeof window !== "undefined" && new URL(url, window.location.href).origin === window.location.origin;
  if (!own || !readProof()) return fetch(url, options);
  const headers = new Headers(options.headers || {});
  headers.set(PROOF_HEADER, readProof());
  return fetch(url, { credentials: "same-origin", ...options, headers });
}

/** Read the one-time code and remove it from the address bar and history at once. */
export function takeLoginLink() {
  if (typeof window === "undefined" || !window.location.hash.startsWith("#login=")) return null;
  const values = new URLSearchParams(window.location.hash.slice(1));
  const section = /^[a-z-]{1,30}$/.test(values.get("section") || "") ? values.get("section") : "";
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${section ? `#${section}` : ""}`);
  return { code: values.get("login") || "", section };
}

async function send(url, body) {
  const response = await authFetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(15000) : undefined,
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(parseErrorMessage(answer, response.status, "Signing in was not possible."));
  return answer;
}

let pending = null;

/**
 * Sign in if the page was opened through a login link. Resolves to { error, section }.
 * Calls made while a sign-in is running share it, because the code works only once.
 */
export function signInFromLink() {
  const link = takeLoginLink();
  if (link) {
    pending = send("/api/session/login", { code: link.code })
      .then((answer) => { keepProof(answer.proof || ""); return { error: "", section: link.section }; })
      .catch((problem) => ({ error: problem.message, section: "" }));
  }
  return pending ?? Promise.resolve({ error: "", section: "" });
}

/** Ends the session on the server as well as in this browser. */
export function signOut() {
  pending = null;
  return send("/api/session/logout", {}).then((answer) => { keepProof(""); return answer; });
}
