/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { createDefaultCorridor } from "../components/urbanflow/corridorSchema.js";
import {
  DEFAULT_SCALE_METERS_PER_UNIT,
  convertMapDistanceToSim,
  mapJunctionIds,
  mapTravelDirectionToSim,
  toSimulatorCorridorPayload,
} from "../components/urbanflow/corridorBridge.js";
import CorridorMap from "../components/urbanflow/CorridorMap.jsx";

describe("corridorBridge map-to-simulation integration", () => {
  it("maps 3 map junctions, road connections, directions, and distances into simulator format", () => {
    const mapCorridor = createDefaultCorridor({ junctionCount: 3 });
    mapCorridor.roads[0].distance_meters = 150;
    mapCorridor.roads[0].direction = "Southbound";
    mapCorridor.roads[1].distance_meters = 180;
    mapCorridor.roads[1].direction = "Northbound";

    const built = toSimulatorCorridorPayload(mapCorridor);
    expect(built.valid).toBe(true);
    expect(built.payload).not.toBeNull();
    const p = built.payload!;

    expect(p.num_junctions).toBe(3);
    expect(p.scale_meters_per_unit).toBe(DEFAULT_SCALE_METERS_PER_UNIT);
    expect(p.corridor_order).toEqual(["INT_A", "INT_B", "INT_C"]);

    // Junction ID mapping
    expect(p.junction_mapping.map_to_sim).toEqual({
      "JCT-01": "INT_A",
      "JCT-02": "INT_B",
      "JCT-03": "INT_C",
    });
    expect(p.junction_mapping.sim_to_map["INT_B"]).toBe("JCT-02");

    // Distance conversion & Z-axis layout preserving junction order
    expect(p.custom_positions["INT_A"]).toEqual([0, -150]);
    expect(p.custom_positions["INT_B"]).toEqual([0, 0]);
    expect(p.custom_positions["INT_C"]).toEqual([0, 180]);

    // Road connection & direction mapping
    expect(p.road_mapping[0]).toMatchObject({
      map_road_id: mapCorridor.roads[0].road_id,
      sim_road_id: "SEG_INT_A_INT_B_SB",
      source_sim_junction: "INT_A",
      destination_sim_junction: "INT_B",
      map_distance_meters: 150,
      sim_distance_meters: 150,
      direction: "SOUTHBOUND",
    });
    expect(p.road_mapping[1]).toMatchObject({
      sim_road_id: "SEG_INT_B_INT_C_NB",
      direction: "NORTHBOUND",
      sim_distance_meters: 180,
    });

    // Approach mapping
    expect(p.approach_mapping["INT_A"]).toEqual(["NORTH", "SOUTH", "EAST", "WEST"]);
  });

  it("clamps converted distances safely to simulator bounds [80, 220] and normalizes directions", () => {
    expect(convertMapDistanceToSim(40, 1.0)).toBe(80);
    expect(convertMapDistanceToSim(500, 1.0)).toBe(220);
    expect(convertMapDistanceToSim(140, 1.0)).toBe(140);

    expect(mapTravelDirectionToSim("Southbound")).toBe("SOUTHBOUND");
    expect(mapTravelDirectionToSim("North")).toBe("NORTHBOUND");
    expect(mapTravelDirectionToSim("EB")).toBe("EASTBOUND");
    expect(mapTravelDirectionToSim("Westbound")).toBe("WESTBOUND");

    const { mapToSim } = mapJunctionIds([
      { junction_id: "M-10" },
      { junction_id: "M-20" },
      { junction_id: "M-30" },
    ]);
    expect(mapToSim).toEqual({ "M-10": "INT_A", "M-20": "INT_B", "M-30": "INT_C" });
  });

  it("selects the corresponding 3D simulator junction ID when a map junction is selected", () => {
    const mapCorridor = createDefaultCorridor({ junctionCount: 3 });
    const onSelect = vi.fn();

    render(
      <CorridorMap
        corridorConfig={mapCorridor}
        onSelectJunction={onSelect}
        offlineOnly={true}
      />
    );

    const j3Btn = screen.getByRole("button", { name: /JCT-03/i });
    fireEvent.click(j3Btn);

    expect(onSelect).toHaveBeenCalledWith(
      expect.objectContaining({
        junction_id: "JCT-03",
        simulator_junction_id: "INT_C",
      })
    );
    expect(screen.getByText(/3D SIM: INT_C/i)).toBeInTheDocument();
  });

  it("loads VIT Vellore Campus 4-gate preset and provides a Google Maps link", () => {
    render(<CorridorMap offlineOnly={true} />);

    fireEvent.click(screen.getByTestId("vit-vellore-preset-btn"));
    expect(screen.getAllByText(/VIT Main Gate \(Gate 1 \/ MGR\)/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/VIT Gate 11 \(SJT \/ PRP\)/i).length).toBeGreaterThanOrEqual(1);

    const gmapLink = screen.getByTestId("open-google-maps-link") as HTMLAnchorElement;
    expect(gmapLink.href).toContain("https://www.google.com/maps/search/?api=1&query=12.9692%2C79.1559");
    expect(gmapLink.rel).toBe("noopener noreferrer");
  });
});
