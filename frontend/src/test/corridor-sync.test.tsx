/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { createDefaultCorridor } from "../components/urbanflow/corridorSchema.js";
import {
  buildSynchronizedOverlay,
  projectSimPointToMap,
  shouldAcceptSimFrame,
} from "../components/urbanflow/corridorSync.js";
import UnifiedCorridorDashboard from "../components/urbanflow/UnifiedCorridorDashboard.jsx";

describe("corridorSync synchronized visualization", () => {
  it("projects 3D vehicle positions and junction signals onto 2D corridor without mutating inputs", () => {
    const corridor = createDefaultCorridor({ junctionCount: 3 });
    const snapshotBefore = JSON.stringify(corridor);

    const simState = {
      sim_time: 14.5,
      paused: false,
      corridor: {
        intersections: {
          INT_A: { x: 0, z: -120 },
          INT_B: { x: 0, z: 0 },
          INT_C: { x: 0, z: 120 },
        },
      },
      signals: {
        INT_A: { phase: "NORTH GREEN", remaining: 10.0, emergency: false },
        INT_B: { phase: "EMERGENCY: NORTH", remaining: 5.0, emergency: true },
        INT_C: { phase: "EAST GREEN", remaining: 7.0, emergency: false },
      },
      vehicles: [
        { id: "CAR_001", cls: "CAR", emg: false, spd: 12.5, x: 2.25, z: -60 },
        { id: "AMB_001", cls: "EMERGENCY", emg: true, spd: 18.0, x: 2.25, z: 0 },
      ],
    };
    const platoons = [
      {
        message_id: "plt_sync_1",
        source_junction: "INT_A",
        destination_junction: "INT_B",
        estimated_arrivals: 6.4,
        required_clearance_s: 14.0,
      },
    ];
    const emgDecisions = {
      INT_B: { emergency_active: true },
      INT_C: { emergency_active: true },
    };

    const overlay = buildSynchronizedOverlay(corridor, simState, platoons, emgDecisions);

    // Strictly read-only: original corridor untouched
    expect(JSON.stringify(corridor)).toBe(snapshotBefore);

    expect(overlay.simTime).toBe(14.5);
    expect(overlay.junctions.map((j) => `${j.mapId}/${j.simId}`)).toEqual([
      "JCT-01/INT_A",
      "JCT-02/INT_B",
      "JCT-03/INT_C",
    ]);
    expect(overlay.junctions[1].signalPhase).toBe("EMERGENCY: NORTH");
    expect(overlay.vehicles).toHaveLength(2);
    expect(overlay.vehicles[1].isEmergency).toBe(true);
    expect(overlay.platoonLinks).toHaveLength(1);
    expect(overlay.emergencySegments).toHaveLength(1);

    // Vehicle at z = -60 sits halfway between JCT-01 and JCT-02
    const midPt = projectSimPointToMap(0, -60, corridor, simState.corridor.intersections)!;
    const expectedLat = (corridor.junctions[0].latitude + corridor.junctions[1].latitude) / 2;
    expect(midPt.lat).toBeCloseTo(expectedLat, 5);
  });

  it("rejects delayed/out-of-order frames while allowing explicit simulation restarts", () => {
    expect(shouldAcceptSimFrame(null, 0.5)).toBe(true);
    expect(shouldAcceptSimFrame(10.0, 10.5)).toBe(true);
    expect(shouldAcceptSimFrame(10.0, 8.2)).toBe(false); // Delayed out-of-order frame rejected
    expect(shouldAcceptSimFrame(25.0, 0.2)).toBe(true);  // Legitimate restart allowed
  });

  it("displays simulation time, pause state, and connection interruption alert clearly", () => {
    const interruptedState = {
      bridge_health: { status: "DISCONNECTED", connected: false, consecutive_failures: 3 },
      simulator: {
        connected: false,
        state: { sim_time: 18.4, paused: true, signals: {}, metrics: null },
      },
      traffic_input: { active_source: "simulation", observations: {} },
      control_mode: "coordinated",
      scenario: "normal_city",
      coordination_decisions: {},
      emergency_decisions: {},
      platoons: [],
      emergency_history: [],
    };

    render(
      <UnifiedCorridorDashboard
        theme="dark"
        initialDashboardState={interruptedState}
        offlineOnly={true}
      />
    );

    expect(screen.getByTestId("sim-time-pill")).toHaveTextContent(/18\.4s \(PAUSED\)/i);
    expect(screen.getByTestId("connection-interruption-alert")).toHaveTextContent(/Connection interrupted \(3 failed attempts\)/i);
  });
});
