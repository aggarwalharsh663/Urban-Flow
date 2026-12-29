/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// FM-1: the campus simulation runs in a sandbox, so its messages have no address of their own.
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import VitLive, { readMessage } from "../components/urbanflow/VitLive.jsx";

afterEach(cleanup);

const state = { source: "vit-sim", type: "state", session: "s1", mode: "fixed", active: false, controlled: 0, total: 1, metrics: null, junctions: [] };
const status = () => screen.getByRole("status").textContent;

it("listens to the sandboxed campus frame and to nobody else", async () => {
  vi.stubGlobal("IntersectionObserver", undefined);
  render(<VitLive apiReady />);
  const frame = screen.getByTitle(/campus traffic simulation/) as HTMLIFrameElement;
  const rights = frame.getAttribute("sandbox")!.split(" ");
  expect(rights).toContain("allow-scripts");
  expect(rights).not.toContain("allow-same-origin");
  const send = async (origin: string, source: Window | null, data: object) =>
    act(async () => { window.dispatchEvent(new MessageEvent("message", { origin, source, data })); });

  await send(window.location.origin, frame.contentWindow, { ...state, type: "ready" });
  await send("https://evil.example", frame.contentWindow, { ...state, type: "ready" });
  await send("null", window, { ...state, type: "ready" });
  expect(status()).toBe("Loading the campus…");

  const post = vi.spyOn(frame.contentWindow!, "postMessage");
  await send("null", frame.contentWindow, { ...state, type: "ready" });
  expect(status()).toMatch(/Measuring traffic/);
  expect(post).toHaveBeenCalledWith({ source: "urban-flow", type: "mode", mode: "fixed" }, "*");
});

const road = (camera: string, side: string) => ({
  camera, side, from_deg: 90, vehicles: 3, stopped: 1, wait_seconds: 7, emergency: false, emergency_m: null, red_seconds: 12, demo_fault: null, light: "G",
});
const junction = { id: "J1", name: "Main Gate jn", current: 0, phase: "G", elapsed: 4.5, approaches: [road("J1:0", "North"), road("J1:1", "East")] };
const metrics = { seconds: 40, vehicles: 9, speed_kmh: 21, waiting: 2, wait_seconds: 5, trips_per_min: 3, stuck_per_min: 0 };
const full = { ...state, total: 1, metrics, junctions: [junction], ambulance: { lights: 1, seconds: 4, stopped: 0 } };
const picture = new Blob(["x"], { type: "image/jpeg" });
const camera = { source: "vit-sim", type: "camera", session: "s1", camera: "J1:0", frame_time: 1.5, picture };
const count = { source: "vit-sim", type: "count", request: 1, camera: "J1:0", actual: 2, picture, zone: [[0, 0], [1, 0], [1, 1]] };
const passed = { source: "vit-sim", type: "ambulance", done: true, lights: 3, seconds: 40, stopped: 2 };

it("takes complete messages and only their known fields", () => {
  const read = readMessage({ ...full, extra: "<img>", junctions: [{ ...junction, extra: 1 }] }) as unknown as typeof full;
  expect(read.junctions).toEqual([{ ...junction, approaches: junction.approaches.map(({ light, ...rest }) => rest) }]);
  expect(read).not.toHaveProperty("extra");
  expect(readMessage({ ...full, metrics: null, ambulance: null })).toMatchObject({ metrics: null, ambulance: null });
  expect(readMessage(camera)).toEqual({ type: "camera", session: "s1", camera: "J1:0", frame_time: 1.5, picture });
  expect(readMessage({ ...camera, picture: null })).toMatchObject({ picture: null }); // an unplugged camera
  expect(readMessage(count)).toMatchObject({ request: 1, actual: 2, zone: count.zone });
  expect(readMessage(passed)).toEqual({ type: "ambulance", lights: 3, seconds: 40, stopped: 2 });
});

it.each([
  ["nothing", null], ["text", "state"], ["another sender", { ...full, source: "evil" }], ["an unknown type", { ...full, type: "reload" }],
  ["no junctions", { ...full, junctions: undefined }], ["too many junctions", { ...full, junctions: Array(65).fill(junction) }],
  ["an empty junction", { ...full, junctions: [null] }], ["an object as name", { ...full, junctions: [{ ...junction, name: {} }] }],
  ["a foreign id", { ...full, junctions: [{ ...junction, id: "__proto__" }] }], ["an unknown light", { ...full, junctions: [{ ...junction, phase: "constructor" }] }],
  ["a direction that does not exist", { ...full, junctions: [{ ...junction, current: 2 }] }],
  ["a foreign camera", { ...full, junctions: [{ ...junction, approaches: [{ ...junction.approaches[0], camera: "__proto__" }] }] }],
  ["an unknown side", { ...full, junctions: [{ ...junction, approaches: [{ ...junction.approaches[0], side: "Up" }] }] }],
  ["text as a count", { ...full, junctions: [{ ...junction, approaches: [{ ...junction.approaches[0], vehicles: "3" }] }] }],
  ["text as a number", { ...full, metrics: { ...metrics, speed_kmh: "fast" } }], ["an unknown mode", { ...full, mode: "all-green" }],
  ["a wrong session", { ...full, session: "a b" }], ["a wrong ambulance", { ...full, ambulance: { seconds: {}, stopped: 0 } }],
  ["an address as picture", { ...camera, picture: "https://evil.example/x.jpg" }], ["a wrong camera time", { ...camera, frame_time: NaN }],
  ["a wrong counting area", { ...count, zone: [[0, 0], "x"] }], ["no counted picture", { ...count, picture: null }],
  ["markup as a number", { ...passed, lights: "<b>3</b>" }],
])("ignores %s", async (_, data) => {
  expect(readMessage(data)).toBeNull();
  vi.stubGlobal("IntersectionObserver", undefined);
  const view = render(<VitLive apiReady />);
  const frame = view.container.querySelector("iframe")!;
  const before = view.container.innerHTML;
  await act(async () => { window.dispatchEvent(new MessageEvent("message", { origin: "null", source: frame.contentWindow, data })); });
  expect(view.container.innerHTML).toBe(before);
});

it("says so when the campus page does not start, and recovers if it was only slow", async () => {
  vi.useFakeTimers();
  try {
    vi.stubGlobal("IntersectionObserver", undefined);
    render(<VitLive apiReady />);
    act(() => void vi.advanceTimersByTime(59000));
    expect(screen.queryByRole("alert")).toBeNull();
    act(() => void vi.advanceTimersByTime(2000));
    expect(screen.getByRole("alert").textContent).toMatch(/still loading/);
    const frame = screen.getByTitle(/campus traffic simulation/) as HTMLIFrameElement;
    const ready = { source: "vit-sim", type: "ready" };
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent("message", { origin: "null", source: frame.contentWindow, data: ready }),
      );
    });
    expect(screen.queryByRole("alert")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});
