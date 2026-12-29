// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";

// UF-01: the page exchanges a one-time code for a cookie it cannot read, and never holds a token.

const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const PUBLIC_HEALTH = { app: "urban_flow", status: "ok" };
const SIGNED_IN = { ...PUBLIC_HEALTH, computer_vision_ready: true, model_available: true, missing_dependencies: [], auth_method: "session" };

async function load() {
  vi.resetModules();
  return import("../lib/session.js");
}

beforeEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
  Element.prototype.scrollIntoView = vi.fn();
});

describe("login link", () => {
  it("removes the code from the address bar before anything else happens", async () => {
    window.history.replaceState(null, "", "/#login=uflc1.1.abc.def&section=vit-live");
    const { takeLoginLink } = await load();
    expect(takeLoginLink()).toEqual({ code: "uflc1.1.abc.def", section: "vit-live" });
    expect(window.location.hash).toBe("#vit-live");
    expect(takeLoginLink()).toBeNull();
  });

  it("ignores ordinary links and strange section names", async () => {
    const { takeLoginLink } = await load();
    window.history.replaceState(null, "", "/#analysis");
    expect(takeLoginLink()).toBeNull();
    window.history.replaceState(null, "", "/#login=c&section=<img>");
    expect(takeLoginLink()).toEqual({ code: "c", section: "" });
  });

  it("uses the one-time code once, even when the page starts twice", async () => {
    window.history.replaceState(null, "", "/#login=code1");
    const fetchMock = vi.fn(async () => answer({ authenticated: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { signInFromLink } = await load();
    const [a, b] = await Promise.all([signInFromLink(), signInFromLink()]);
    expect(a).toEqual({ error: "", section: "" });
    expect(b).toEqual(a);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ code: "code1" });
  });
});

describe("proof", () => {
  it("is sent to this server only, and no longer after signing out", async () => {
    window.history.replaceState(null, "", "/#login=code3");
    const fetchMock = vi.fn(async (url: string) => answer(url.includes("login") ? { authenticated: true, proof: "p".repeat(43) } : {}));
    vi.stubGlobal("fetch", fetchMock);
    const { signInFromLink, authFetch, signOut, usesSession } = await load();
    expect(usesSession()).toBe(false);
    await signInFromLink();
    expect(usesSession()).toBe(true);
    const sent = () => new Headers(fetchMock.mock.lastCall?.[1]?.headers).get("X-UF-Session");
    await authFetch("/api/directions");
    expect(sent()).toBe("p".repeat(43));
    await authFetch("http://127.0.0.1:9999/steal");
    expect(sent()).toBeNull();
    await authFetch("//evil.example/x");
    expect(sent()).toBeNull();
    await signOut();
    expect(sent()).toBe("p".repeat(43));
    expect(usesSession()).toBe(false);
    await authFetch("/api/directions");
    expect(sent()).toBeNull();
  });
});

describe("private media", () => {
  it("is fetched with the proof and shown from memory", async () => {
    localStorage.setItem("uf-session-proof", "q".repeat(43));
    vi.resetModules();
    const fetchMock = vi.fn(async () => new Response("jpg"));
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:here");
    URL.revokeObjectURL = vi.fn();
    const { default: Media } = await import("../components/urbanflow/Media.jsx");
    let view: ReturnType<typeof render>;
    await act(async () => { view = render(<Media src="/uploads/a.jpg" alt="frame" />); await new Promise((r) => setTimeout(r, 30)); });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/uploads/a.jpg"); // the session cookie only goes to /api (FM-2)
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("X-UF-Session")).toBe("q".repeat(43));
    expect(screen.getByAltText("frame").getAttribute("src")).toBe("blob:here");
    view!.unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:here");
  });

  it("uses the plain address in the desktop app, which has no session", async () => {
    vi.resetModules();
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { default: Media } = await import("../components/urbanflow/Media.jsx");
    await act(async () => { render(<Media as="video" src="/uploads/a.mp4" title="clip" />); });
    expect(screen.getByTitle("clip").getAttribute("src")).toBe("/uploads/a.mp4");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("app", () => {
  async function renderApp(respond: (url: string) => Response) {
    vi.resetModules();
    const calls: { url: string; headers: Headers }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
      calls.push({ url, headers: new Headers(options.headers) });
      return respond(url);
    }));
    const { default: App } = await import("../components/urbanflow/App.jsx");
    await act(async () => { render(<App />); await new Promise((r) => setTimeout(r, 50)); });
    return calls;
  }

  it("asks a stranger to sign in and stores no token", async () => {
    const calls = await renderApp((url) => (url.includes("/api/health") ? answer(PUBLIC_HEALTH) : answer({ detail: "Unauthorized" }, 401)));
    expect(screen.getByText("Please sign in")).toBeTruthy();
    expect(screen.queryByText("Sign out")).toBeNull();
    expect(calls.every((c) => !c.headers.has("X-API-Token") && !c.headers.has("Authorization"))).toBe(true);
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toMatch(/token/i);
  });

  it("signs in through the link, then offers to sign out", async () => {
    window.history.replaceState(null, "", "/#login=code2");
    const calls = await renderApp((url) => (url.includes("/api/health") ? answer(SIGNED_IN) : answer({ authenticated: true })));
    expect(calls.filter((c) => c.url.startsWith("/api/"))[0].url).toBe("/api/session/login");
    expect(window.location.hash).toBe("");
    expect(screen.queryByText("Please sign in")).toBeNull();
    await act(async () => { screen.getByText("Sign out").click(); await new Promise((r) => setTimeout(r, 20)); });
    expect(calls.some((c) => c.url === "/api/session/logout")).toBe(true);
  });

  it("explains a link that has expired", async () => {
    window.history.replaceState(null, "", "/#login=old");
    await renderApp((url) => (url.includes("/api/health") ? answer(PUBLIC_HEALTH) : answer({ detail: "This sign-in link has expired or was already used. Start Urban Flow again." }, 401)));
    expect(screen.getByRole("alert").textContent).toMatch(/expired|sign in/i);
  });
});
