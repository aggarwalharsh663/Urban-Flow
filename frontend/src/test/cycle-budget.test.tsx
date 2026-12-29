/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// UF-06: every run wrote its green total (cycle minus yellow) back as the budget of the next run: 120, 108, 96, 84, 72
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../components/urbanflow/App.jsx";

const NAMES = ["North", "South", "East", "West"] as const;
type Times = Record<(typeof NAMES)[number], number>;
const sum = (times: Times) => NAMES.reduce((total, name) => total + times[name], 0);
const split = (value: (name: (typeof NAMES)[number]) => number) => Object.fromEntries(NAMES.map((n) => [n, value(n)])) as Times;

let sent: number[]; // budgets that the page sent with its runs
let saved: number[]; // budgets that the page sent to change a saved report
let change: (report: any) => any;

/** Answers like the backend: green_budget is the full cycle, and yellow is taken out of it. */
function plan({ counts, green_budget, yellow_seconds = 3, all_red_seconds = 0 }: any, id = "") {
  const clearance = 4 * (yellow_seconds + all_red_seconds);
  const green = green_budget - clearance;
  const total = sum(counts);
  const green_times = split((n) => 5 + Math.floor(((green - 20) * counts[n]) / total));
  green_times.North += green - sum(green_times);
  return {
    report_id: id, junction_name: "Test Junction", analysed_at: "2026-12-27T00:00:00Z", source: "simulated",
    counts, total_vehicle_count: total, green_times, yellow_seconds, all_red_seconds, detections: [], explanation: "why",
    red_times: split((n) => green_budget - green_times[n] - yellow_seconds - all_red_seconds),
    cycle: {
      total_green_seconds: green, yellow_seconds_per_phase: yellow_seconds,
      all_red_seconds_per_phase: all_red_seconds, estimated_full_cycle_seconds: green_budget,
    },
  };
}

beforeEach(async () => {
  sent = [];
  saved = [];
  change = (report) => report;
  let last: any;
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  Element.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: any) => {
    let body: unknown = {};
    if (String(url).includes("/api/simulate")) {
      last = JSON.parse(options.body);
      sent.push(last.green_budget);
      body = change(plan(last, "abc1"));
    } else if (String(url).includes("/cycle")) {
      const { green_budget } = JSON.parse(options.body);
      saved.push(green_budget);
      body = plan({ ...last, green_budget }, "abc1");
    } else if (String(url).includes("/api/health")) {
      body = { authenticated: true, computer_vision_ready: true, model_available: true };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  render(<App />);
  await act(async () => {});
  fireEvent.click(screen.getByText("Simulated data"));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const setting = () => screen.getByLabelText("Green budget seconds", { selector: "#analysis input" }) as HTMLInputElement;
const resultSetting = () => screen.getByLabelText("Green budget seconds", { selector: "#results input" }) as HTMLInputElement;
const cycleShown = () => parseInt(document.querySelector(".cycle-total")!.textContent!, 10);
const greens = () => [...document.querySelectorAll(".result-counts em:first-child")].map((e) => parseInt(e.textContent!.slice(3), 10));
const type = async (input: HTMLInputElement, value: string) => act(async () => { fireEvent.change(input, { target: { value } }); });
async function run(times = 1) {
  for (let i = 0; i < times; i++) await act(async () => { fireEvent.click(document.querySelector(".simulate-button")!); });
}

describe("signal cycle budget (UF-06)", { timeout: 30_000 }, () => {
  it("stays the same over repeated runs, with the same allocation each time", async () => {
    await run();
    const first = greens();
    expect(first).toHaveLength(4);
    await run(4);
    expect(sent).toEqual([120, 120, 120, 120, 120]);
    expect(setting().value).toBe("120");
    expect(cycleShown()).toBe(120);
    expect(greens()).toEqual(first);
    expect(first.reduce((a, b) => a + b, 0)).toBe(108); // the phases share the cycle minus 4 x 3 s of yellow
  });

  it("follows the setting, also when it is changed in the result", async () => {
    await type(setting(), "180");
    await run(3);
    expect(sent).toEqual([180, 180, 180]);
    expect(cycleShown()).toBe(180);

    vi.useFakeTimers();
    await type(resultSetting(), "200");
    expect([setting().value, cycleShown(), greens().reduce((a, b) => a + b, 0)]).toEqual(["200", 200, 188]);
    await act(async () => { await vi.advanceTimersByTimeAsync(400); }); // saving waits a moment
    vi.useRealTimers();
    expect(saved).toEqual([200]);
    expect([setting().value, cycleShown()]).toEqual(["200", 200]);
    await run(2);
    expect(sent.slice(3)).toEqual([200, 200]);
  });

  it("gives more green to more traffic within the same budget", async () => {
    await run();
    const before = greens();
    await type(document.querySelector("#analysis .count-input input, #analysis input[type=number]") as HTMLInputElement, "77");
    await run();
    expect(greens()[0]).toBeGreaterThan(before[0]);
    expect(greens().reduce((a, b) => a + b, 0)).toBe(108);
    expect(sent).toEqual([120, 120]);
  });

  it("does not move when a preset of the setting is applied again and again", async () => {
    await run();
    for (const value of ["150", "120", "150", "120"]) await type(setting(), value);
    expect([setting().value, cycleShown()]).toEqual(["120", 120]);
    expect(greens().reduce((a, b) => a + b, 0)).toBe(108);
  });

  it.each([
    ["missing", undefined], ["zero", 0], ["negative", -50], ["not a number", "abc"], ["empty", null],
  ])("ignores a green total that is %s in an answer", async (_, value) => {
    change = (report) => ({ ...report, cycle: { ...report.cycle, total_green_seconds: value } });
    await type(setting(), "90");
    await run(3);
    expect(sent).toEqual([90, 90, 90]);
  });

  it.each([["-30", 40], ["0", 120], ["", 120], ["9999", 600], ["100.4", 100]])(
    "turns the typed value %j into a cycle the backend accepts", async (typed, expected) => {
      await run();
      for (const field of [setting, resultSetting]) {
        await type(field(), "150");
        await type(field(), typed);
        expect(setting().value).toBe(String(expected));
        expect(cycleShown()).toBe(expected);
        expect(Math.min(...greens())).toBeGreaterThanOrEqual(5);
      }
      await run();
      expect(sent.at(-1)).toBe(expected);
    });

  it("keeps the budget with other yellow and all-red times", async () => {
    change = (report) => plan({ ...report, green_budget: 150, yellow_seconds: 4, all_red_seconds: 2 });
    await type(setting(), "150");
    await run(3);
    expect(sent).toEqual([150, 150, 150]);
    expect(greens().reduce((a, b) => a + b, 0)).toBe(126);
    await type(resultSetting(), "160");
    expect([cycleShown(), greens().reduce((a, b) => a + b, 0)]).toEqual([160, 136]);
  });
});
