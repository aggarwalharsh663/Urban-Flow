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
import UnifiedCorridorDashboard from "../components/urbanflow/UnifiedCorridorDashboard.jsx";

describe("UnifiedCorridorDashboard integration", () => {
  it("shows honest offline and no-observations state without fabricating counts", () => {
    render(<UnifiedCorridorDashboard theme="dark" offlineOnly={true} />);

    expect(screen.getByTestId("bridge-health-pill")).toHaveTextContent(/DISCONNECTED/i);
    expect(screen.getByTestId("no-observations-msg")).toHaveTextContent(/No live camera observations received/i);
    expect(screen.getByTestId("sim-3d-offline")).toHaveTextContent(/3D TrafficSimulation is offline/i);

    // Control mode selector has all 4 genuine modes
    const modeSelect = screen.getByLabelText("Control Mode") as HTMLSelectElement;
    expect(Array.from(modeSelect.options).map((o) => o.value)).toEqual([
      "fixed",
      "independent_adaptive",
      "coordinated",
      "coordinated_emergency",
    ]);
  });

  it("renders real backend/simulator observations, platoon predictions, emergency status, and metrics", () => {
    const realState = {
      bridge_health: { status: "CONNECTED", connected: true, last_latency_ms: 4.2 },
      simulator: {
        connected: true,
        url: "http://127.0.0.1:8765",
        state: {
          paused: false,
          signals: {
            INT_B: { phase: "NORTH GREEN", remaining: 11.5 },
          },
          metrics: {
            total_active: 18,
            throughput: 420,
            avg_delay: 6.4,
            avg_queue: 2.5,
            density: 14.2,
          },
        },
      },
      traffic_input: {
        active_source: "simulation",
        observations: {
          INT_B: {
            source: "simulation",
            is_fresh: true,
            freshness_seconds: 0.4,
            approaches: {
              NORTH: { vehicle_count: 9, queue_length: 3, average_speed: 8.5 },
              SOUTH: { vehicle_count: 4, queue_length: 1, average_speed: 10.2 },
              EAST: { vehicle_count: 3, queue_length: 1, average_speed: 11.0 },
              WEST: { vehicle_count: 2, queue_length: 0, average_speed: 12.1 },
            },
          },
        },
      },
      control_mode: "coordinated_emergency",
      scenario: "corridor_medium",
      coordination_decisions: {
        INT_B: { mode: "GREEN_EXTENSION", reason: "Platoon arriving from INT_A" },
      },
      emergency_decisions: {
        INT_B: {
          junction_id: "INT_B",
          emergency_active: true,
          priority_approach: "NORTH",
          winning_emergency_id: "EMG_SIM_1",
          source: "simulation",
          remaining_preemption_budget_s: 28.0,
        },
      },
      platoons: [
        {
          message_id: "plt_1",
          source_junction: "INT_A",
          destination_junction: "INT_B",
          approach: "NORTH",
          estimated_arrivals: 7.2,
          required_clearance_s: 16.4,
        },
      ],
      emergency_history: [{ action: "EMERGENCY_CONFIRMED", emergency_id: "EMG_SIM_1" }],
      ambulance_detector: { class_name: "ambulance", model_trained: false },
    };

    render(
      <UnifiedCorridorDashboard
        theme="dark"
        initialDashboardState={realState}
        offlineOnly={true}
      />
    );

    expect(screen.getByTestId("bridge-health-pill")).toHaveTextContent(/CONNECTED \(4\.2ms\)/i);
    expect(screen.getByText(/NORTH GREEN \(11\.5s\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Count: 9/i)).toBeInTheDocument();
    expect(screen.getByText(/INT_B: GREEN_EXTENSION/i)).toBeInTheDocument();
    expect(screen.getByText(/INT_B: NORTH EMERGENCY GREEN/i)).toBeInTheDocument();
    expect(screen.getByTestId("sim-metrics-row")).toHaveTextContent(/Throughput: 420\/hr/i);
  });
});
