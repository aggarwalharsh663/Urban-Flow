// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProofReport from "../components/urbanflow/ProofReport.jsx";
import VitLive from "../components/urbanflow/VitLive.jsx";
import ZonePanel from "../components/urbanflow/ZonePanel.jsx";

const json = (body: unknown, ok = true) => ({ ok, status: ok ? 200 : 500, json: async () => body });
let replies: Record<string, (options?: RequestInit) => unknown>;
let calls: { path: string; options?: RequestInit }[];

beforeEach(() => {
  calls = [];
  replies = {};
  vi.stubGlobal("fetch", vi.fn(async (path: string, options?: RequestInit) => {
    calls.push({ path, options });
    const reply = replies[path];
    return reply ? reply(options) : json({ detail: "none" }, false);
  }));
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

describe("counting area of a real camera", () => {
  const none = { North: null, South: null, East: null, West: null };

  it("draws, tests and saves an area", async () => {
    vi.stubGlobal("createImageBitmap", async () => ({ width: 800, height: 400, close() {} }));
    HTMLCanvasElement.prototype.getContext = vi.fn(() => ({ drawImage() {} })) as never;
    HTMLCanvasElement.prototype.toBlob = function (done) { done(new Blob(["x"], { type: "image/jpeg" })); };
    replies["/api/camera-zones"] = () => json({ zones: none });
    replies["/api/vit/camera-count"] = () => json({ count: 3, ignored: 2, status: "blurred", counted_boxes: [], ignored_boxes: [] });
    let sent: { points: number[][] } | undefined;
    replies["/api/camera-zones/East"] = (options) => { sent = JSON.parse(options!.body as string); return json({ zones: { ...none, East: sent!.points } }); };

    const { container } = render(<ZonePanel apiReady />);
    fireEvent.change(screen.getByLabelText("Road"), { target: { value: "East" } });
    fireEvent.change(container.querySelector("input[type=file]")!, { target: { files: [new File(["x"], "a.jpg", { type: "image/jpeg" })] } });
    const canvas = await screen.findByTestId("zone-canvas");
    canvas.getBoundingClientRect = () => ({ left: 100, top: 50, width: 800, height: 400 }) as DOMRect;
    await waitFor(() => expect(screen.getByText("Undo corner").closest("button")).toBeDisabled());
    const test = screen.getByText("Test the count").closest("button")!;
    for (const [clientX, clientY] of [[100, 50], [500, 50], [500, 450], [900, 450]]) {
      fireEvent.click(canvas, { clientX, clientY });
    }
    fireEvent.click(screen.getByText("Undo corner"));
    fireEvent.click(test);
    expect(await screen.findByText("3 counted, 2 left out.")).toBeInTheDocument();
    expect(screen.getByText(/do not trust this count/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Save for East"));
    expect(await screen.findByText(/East videos now count only inside/)).toBeInTheDocument();
    expect(sent).toEqual({ points: [[0, 0], [0.5, 0], [0.5, 1]] });
  });

  it("cannot save fewer than three corners", async () => {
    replies["/api/camera-zones"] = () => json({ zones: { ...none, North: [[0, 0], [1, 0], [1, 1]] } });
    render(<ZonePanel apiReady />);
    await screen.findByText("Remove saved area");
    fireEvent.click(screen.getByText("Undo corner"));
    expect(screen.getByText("Save for North").closest("button")).toBeDisabled();
  });
});

describe("proof report", () => {
  it("stays hidden without results and marks a worse result as bad", async () => {
    const { container, unmount } = render(<ProofReport />);
    await act(async () => {});
    expect(container).toBeEmptyDOMElement();
    unmount();
    const fixed = { wait_per_trip: 60, trip_seconds: 200, speed_kmh: 16, queue: 50, trips_per_hour: 4000, idle_fuel_l_per_hour: 20 };
    const urban_flow = { ...fixed, wait_per_trip: 30, speed_kmh: 12 };
    replies["/vit-sim/proof.json"] = () => json({ date: "today", runs: 10, minutes: 20, camera_m: 30, missed_percent: 15, loads: [{ name: "Normal", vehicles: 280, fixed, urban_flow, perfect: { ...fixed, wait_per_trip: 15 } }] });
    render(<ProofReport />);
    expect((await screen.findByText("-50%")).className).toContain("good");
    expect(screen.getByText("-25%").className).toContain("bad");
    expect(screen.getByText(/would fall by 75%/)).toBeInTheDocument();
  });
});

describe("live campus modes", () => {
  const road = (camera: string) => ({ camera, side: "North", from_deg: 0, vehicles: 3, stopped: 1, wait_seconds: 2, demo_fault: null });
  const junctions = [{ id: "J1", name: "Main Gate jn", current: 0, phase: "G", elapsed: 9, approaches: [road("J1:0"), road("J1:1")] }];
  const rest = { active: false, controlled: 0, total: 1, metrics: null };
  const command = { id: "J1", mode: "adaptive", approach: 1, direction: "East", green_seconds: 20, reason: "Busiest approach next", directions: ["North", "East"] };

  async function start() {
    const view = render(<VitLive apiReady />);
    const frame = view.container.querySelector("iframe")!;
    const post = vi.spyOn(frame.contentWindow!, "postMessage").mockImplementation(() => {});
    const say = (data: object) => act(async () => {
      window.dispatchEvent(new MessageEvent("message", { origin: "null", source: frame.contentWindow, data: { source: "vit-sim", ...data } }));
    });
    await say({ type: "ready" });
    return { post, say, sent: (type: string) => post.mock.calls.map(([m]) => m as { type: string }).filter((m) => m.type === type) };
  }

  it("watch only writes suggestions down and never commands a light", async () => {
    replies["/api/vit/control"] = () => json({ commands: [command], cameras: [] });
    const { say, sent } = await start();
    fireEvent.click(screen.getByText("Watch only", { selector: "button" }));
    await say({ type: "state", session: "s", mode: "watch", ...rest, junctions });
    expect(await screen.findByText(/1 suggestions written down/)).toBeInTheDocument();
    expect(sent("commands")).toHaveLength(0);
    expect(sent("mode").at(-1)).toMatchObject({ mode: "watch" });
  });

  it("shows which camera failed and that its junction left Urban Flow", async () => {
    replies["/api/vit/camera-check"] = () => json({ camera: "J1:1", fault: "dark", problem: "picture is too dark", last_check: "dark" });
    const { say, sent } = await start();
    await say({ type: "state", session: "s", mode: "fixed", ...rest, junctions });
    await say({ type: "camera", session: "s", camera: "J1:1", frame_time: 1, picture: new Blob(["x"]) });
    expect(await screen.findByText(/picture is too dark. Junction moved to fixed timings/)).toBeInTheDocument();
    expect(sent("suspects").at(-1)).toMatchObject({ cameras: ["J1:1"] });
    expect(calls.some((c) => c.path === "/api/vit/control")).toBe(false);
  });
});
