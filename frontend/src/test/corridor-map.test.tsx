/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import CorridorMap from "../components/urbanflow/CorridorMap.jsx";
import {
  computeAmbulanceRoute,
  createDefaultCorridor,
  validateCoordinates,
  validateCorridorConfig,
  validateJunction,
  validateRoadConnection,
} from "../components/urbanflow/corridorSchema.js";

describe("Corridor Schema & Validation", () => {
  it("creates a configurable 3-to-4 junction corridor with valid roads and unique IDs", () => {
    const c3 = createDefaultCorridor({ corridorName: "Custom Corridor A", baseLat: 12.97, baseLng: 77.59, junctionCount: 3 });
    expect(c3.junctions).toHaveLength(3);
    expect(c3.roads).toHaveLength(2);
    expect(validateCorridorConfig(c3).valid).toBe(true);

    const c4 = createDefaultCorridor({ junctionCount: 4 });
    expect(c4.junctions).toHaveLength(4);
    expect(c4.roads).toHaveLength(3);
    const ids = new Set(c4.junctions.map((j) => j.junction_id));
    expect(ids.size).toBe(4);
    expect(validateCorridorConfig(c4).valid).toBe(true);
  });

  it("rejects invalid coordinates (out of range or NaN)", () => {
    expect(validateCoordinates(91, 10).valid).toBe(false);
    expect(validateCoordinates(-91, 10).valid).toBe(false);
    expect(validateCoordinates(10, 181).valid).toBe(false);
    expect(validateCoordinates(10, -181).valid).toBe(false);
    expect(validateCoordinates(Number.NaN, 0).valid).toBe(false);
    expect(validateCoordinates(28.6139, 77.209).valid).toBe(true);

    const badJunction = {
      junction_id: "JCT-BAD",
      name: "Bad Node",
      latitude: 120,
      longitude: 10,
      distance_to_next_junction: 200,
    };
    expect(validateJunction(badJunction).valid).toBe(false);
  });

  it("detects missing or dangling road connections and invalid road metrics", () => {
    const corridor = createDefaultCorridor({ junctionCount: 3 });
    // Remove road connecting JCT-01 and JCT-02
    const broken = {
      ...corridor,
      roads: corridor.roads.filter((r) => r.road_id !== "RD-01-02"),
    };
    const res = validateCorridorConfig(broken);
    expect(res.valid).toBe(false);
    expect(res.errors.some((e) => e.includes("Missing road connection"))).toBe(true);

    // Dangling road referencing non-existent junction
    const danglingRoad = {
      road_id: "RD-X",
      source_junction: "JCT-01",
      destination_junction: "JCT-999",
      distance_meters: 250,
      direction: "North",
      estimated_speed_mps: 12,
    };
    expect(validateRoadConnection(danglingRoad, new Set(["JCT-01", "JCT-02", "JCT-03"])).valid).toBe(false);
  });

  it("computes ambulance priority route distance and ETA", () => {
    const corridor = createDefaultCorridor({ junctionCount: 4 });
    const route = computeAmbulanceRoute(corridor);
    expect(route.active).toBe(true);
    expect(route.junctionIds).toEqual(["JCT-04", "JCT-03", "JCT-02", "JCT-01"]);
    expect(route.totalMeters).toBeGreaterThan(0);
    expect(route.etaSeconds).toBeGreaterThan(0);
  });
});

describe("CorridorMap Interactive Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("allows adding a 4th junction and enforces the 4-junction maximum", () => {
    const initial = createDefaultCorridor({ junctionCount: 3 });
    const onCorridorChange = vi.fn();
    render(<CorridorMap corridorConfig={initial} onCorridorChange={onCorridorChange} offlineOnly />);

    const nameInput = screen.getByPlaceholderText("e.g. East Gate Junction");
    fireEvent.change(nameInput, { target: { value: "West Ring Gate" } });
    fireEvent.click(screen.getByRole("button", { name: /Add Junction/i }));

    expect(onCorridorChange).toHaveBeenCalled();
    const updated = onCorridorChange.mock.calls[0][0];
    expect(updated.junctions).toHaveLength(4);
    expect(updated.junctions[3].name).toBe("West Ring Gate");
    expect(updated.roads).toHaveLength(3);
  });

  it("supports selecting a junction to inspect its details", () => {
    const initial = createDefaultCorridor({ junctionCount: 3 });
    const onSelectJunction = vi.fn();
    render(<CorridorMap corridorConfig={initial} onSelectJunction={onSelectJunction} offlineOnly />);

    const jct2Btn = screen.getByRole("button", { name: /JCT-02:/i });
    fireEvent.click(jct2Btn);

    expect(onSelectJunction).toHaveBeenCalledWith(expect.objectContaining({ junction_id: "JCT-02" }));
    expect(screen.getByRole("heading", { name: /JCT-02 —/i })).toBeInTheDocument();
  });

  it("rejects invalid coordinates in the inspector without corrupting state", () => {
    const initial = createDefaultCorridor({ junctionCount: 3 });
    const onCorridorChange = vi.fn();
    render(<CorridorMap corridorConfig={initial} onCorridorChange={onCorridorChange} offlineOnly />);

    const latInput = screen.getByLabelText(/Latitude \(-90\.\.90\)/i);
    fireEvent.change(latInput, { target: { value: "95.5" } });

    expect(screen.getByRole("alert")).toHaveTextContent(/Latitude must be a finite number between -90 and 90/i);
    expect(onCorridorChange).not.toHaveBeenCalled();
  });

  it("operates cleanly in offline mode using local grid tiles when navigator.onLine is false", () => {
    const onlineSpy = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    render(<CorridorMap />);

    const mapEl = screen.getByTestId("corridor-leaflet-container");
    expect(mapEl).toHaveAttribute("data-tile-mode", "offline");
    expect(screen.getByText(/Offline Local Grid/i)).toBeInTheDocument();
    onlineSpy.mockRestore();
  });
});
