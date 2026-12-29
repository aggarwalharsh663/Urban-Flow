// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
// FM-1: the frame of the corridor simulator is limited, and only the simulator can be in it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import UnifiedCorridorDashboard, { simulatorAddress } from "../components/urbanflow/UnifiedCorridorDashboard.jsx";

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
const state = { simulator: { connected: true, url: "javascript:alert(1)", state: { sim_time: 1 } } };

describe("frame of the corridor simulator", () => {
  it("accepts only the simulator", () => {
    const good = "http://127.0.0.1:8765/#login=abc";
    expect(simulatorAddress(good)).toBe(good);
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "https://evil.example/", "http://127.0.0.1:8000/", "http://127.0.0.1:8765.evil.example/",
      "http://127.0.0.1:8765@evil.example/", "https://127.0.0.1:8765/", "/", "", undefined, null, {}]) {
      expect(simulatorAddress(bad)).toBe("http://127.0.0.1:8765");
    }
  });

  it.each([["http://127.0.0.1:8765/#login=abc", "http://127.0.0.1:8765/#login=abc"], ["javascript:alert(1)", "http://127.0.0.1:8765"]])(
    "is limited and shows %s as %s", async (answer, shown) => {
      vi.stubGlobal("fetch", vi.fn(async (url) => ({ ok: true, status: 200, json: async () => (String(url).includes("link") ? { url: answer } : state) })));
      render(<UnifiedCorridorDashboard initialDashboardState={state} />);
      const frame = screen.getByTitle("3D Traffic Simulation Viewport");
      const rules = frame.getAttribute("sandbox").split(" ");
      expect(rules).toContain("allow-scripts");
      for (const no of ["allow-top-navigation", "allow-top-navigation-by-user-activation", "allow-popups", "allow-forms", "allow-modals"]) expect(rules).not.toContain(no);
      await waitFor(() => expect(frame.getAttribute("src")).toBe(shown));
      expect(document.body.innerHTML).not.toContain("javascript:");
    });
});
