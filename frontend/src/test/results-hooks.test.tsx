/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// UF-05: Results called useState after its early return, so its hooks changed when a report arrived.
import fs from "node:fs";
import path from "node:path";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Linter } from "eslint";
import reactHooks from "eslint-plugin-react-hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../components/urbanflow/App.jsx";

const NAMES = ["North", "South", "East", "West"];
const each = <T,>(values: T[]) => Object.fromEntries(NAMES.map((name, i) => [name, values[i]]));

function makeReport(extra = {}) {
  return {
    report_id: "", junction_name: "First Junction", analysed_at: "2026-12-27T00:00:00Z", source: "simulated",
    counts: each([11, 22, 33, 44]), total_vehicle_count: 110,
    green_times: each([20, 25, 30, 33]), red_times: each([97, 92, 87, 84]), red_yellow_times: each([100, 95, 90, 87]),
    yellow_seconds: 3, cycle: { total_green_seconds: 108, estimated_full_cycle_seconds: 120, yellow_seconds_per_phase: 3 },
    detections: [], explanation: "First explanation", ...extra,
  };
}

const picture = makeReport({
  junction_name: "Picture Junction", source: "image", explanation: "Second explanation", total_vehicle_count: 4,
  original_url: "/uploads/in.jpg", annotated_url: "/uploads/whole.jpg", annotated_files: undefined,
});
const videos = makeReport({
  junction_name: "Video Junction", source: "multi_video", explanation: "Third explanation",
  annotated_files: each(["n.jpg", "s.jpg", "e.jpg", "w.jpg"]),
  directional_metrics: each(NAMES.map((_, i) => ({ unique_vehicles: 50 + i, peak_queue: 60 + i, flow_rate_per_min: 70 + i, duration_seconds: 10 }))),
});

let next: object;
let errors: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  Element.prototype.scrollIntoView = vi.fn();
  // The chart needs it, and the test browser does not have it
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const body = String(url).includes("/api/simulate") ? next
      : String(url).includes("/api/health") ? { authenticated: true, auth_method: "session", computer_vision_ready: true, model_available: true }
      : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  errors = vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const results = () => document.getElementById("results") as HTMLElement;

async function openApp() {
  render(<App />);
  await act(async () => {});
  fireEvent.click(screen.getByText("Simulated data"));
}

async function showReport(report: { junction_name: string }) {
  next = report;
  await act(async () => { fireEvent.click(document.querySelector(".simulate-button") as HTMLElement); });
  await waitFor(() => expect(within(results()).getByText(report.junction_name)).toBeInTheDocument());
}

function noHookErrors() {
  const text = errors.mock.calls.map((call: unknown[]) => call.map(String).join(" ")).join("\n");
  expect(text).not.toMatch(/hook|static flag|rendered (more|fewer)/i);
}

describe("Results (UF-05)", { timeout: 30_000 }, () => {  // loading the chart library is slow
  it("shows the waiting message without a report", async () => {
    await openApp();
    expect(within(results()).getByText("AWAITING ANALYSIS")).toBeInTheDocument();
    noHookErrors();
  });

  it("shows a report that arrives after the first render, and further reports", async () => {
    await openApp();
    await showReport(makeReport());
    expect(within(results()).getByText("First explanation")).toBeInTheDocument();
    expect(within(results()).getByText(/no camera feed available/)).toBeInTheDocument();

    await showReport(picture);
    expect(within(results()).queryByText("First explanation")).toBeNull();
    expect(within(results()).getByText("YOLOV8 DETECTIONS")).toBeInTheDocument();
    expect(within(results()).getByText("ORIGINAL UPLOAD")).toBeInTheDocument();

    await showReport(videos);
    for (const [i, name] of NAMES.entries()) {
      expect(within(results()).getByAltText(`${name} approach tracking preview`)).toBeInTheDocument();
      expect(within(results()).getAllByText(String(50 + i)).length).toBeGreaterThan(0);
    }
    await showReport(makeReport());
    expect(within(results()).queryByAltText("North approach tracking preview")).toBeNull();
    noHookErrors();
  });

  it("returns to the waiting message after signing out, and shows a new report again", async () => {
    localStorage.setItem("uf-session-proof", "q".repeat(43));
    await openApp();
    await showReport(makeReport());
    await act(async () => { fireEvent.click(await screen.findByText("Sign out")); });
    await waitFor(() => expect(within(results()).getByText("AWAITING ANALYSIS")).toBeInTheDocument());
    await showReport(picture);
    noHookErrors();
  });

  it("still changes the cycle time from the result card", async () => {
    await openApp();
    await showReport(makeReport());
    const slider = results().querySelector('input[type="range"], input[type="number"]') as HTMLInputElement;
    await act(async () => { fireEvent.change(slider, { target: { value: "180" } }); });
    expect(slider.value).toBe("180");
    noHookErrors();
  });
});

// The project's lint covers only .ts and .tsx, which is why this was not noticed
it("no component calls a hook conditionally", () => {
  const folder = path.resolve(__dirname, "../components/urbanflow");
  const files = fs.readdirSync(folder).filter((name) => name.endsWith(".jsx"));
  expect(files).toContain("App.jsx");
  const found = files.flatMap((name) =>
    new Linter().verify(
      fs.readFileSync(path.join(folder, name), "utf-8"),
      [{
        files: ["**/*.jsx"],
        linterOptions: { reportUnusedDisableDirectives: "off" },
        languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } },
        plugins: { "react-hooks": reactHooks as never },
        rules: { "react-hooks/rules-of-hooks": "error" },
      }],
      name,
    ).map((m) => `${name}:${m.line} ${m.message}`),
  );
  expect(found).toEqual([]);
});
