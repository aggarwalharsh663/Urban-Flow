/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Ambulance,
  Box,
  Clock,
  Pause,
  Play,
  Radio,
  RefreshCw,
  ShieldCheck,
  Wifi,
  WifiOff,
} from "lucide-react";
import { mapJunctionIds } from "./corridorBridge.js";
import { createDefaultCorridor } from "./corridorSchema.js";
import { shouldAcceptSimFrame } from "./corridorSync.js";
import { authFetch } from "../../lib/session";

const CorridorMap = lazy(() => import("./CorridorMap.jsx"));

const SIMULATOR = "http://127.0.0.1:8765";
// The simulator has an origin of its own, so it cannot reach this page. allow-same-origin keeps that origin, which its
// sign-in needs; it would only be dangerous for an address of this app, and simulatorAddress never returns one (FM-1).
const SIMULATOR_SANDBOX = "allow-scripts allow-same-origin allow-downloads allow-pointer-lock";

/** The one-time address from the backend if it belongs to the simulator, otherwise the plain address. */
export function simulatorAddress(url) {
  try {
    if (typeof url === "string" && new URL(url).origin === SIMULATOR) return url;
  } catch {
    // not an address
  }
  return SIMULATOR;
}

const CONTROL_MODES = [
  { id: "fixed", label: "Fixed" },
  { id: "independent_adaptive", label: "Independent Adaptive" },
  { id: "coordinated", label: "Coordinated" },
  { id: "coordinated_emergency", label: "Coordinated + Emergency" },
];

const SCENARIOS = [
  { id: "normal_city", label: "Normal City" },
  { id: "vit_vellore_campus", label: "VIT Vellore Campus" },
  { id: "corridor_low", label: "Corridor Low" },
  { id: "corridor_medium", label: "Corridor Medium" },
  { id: "corridor_heavy", label: "Corridor Heavy" },
  { id: "ambulance_red", label: "Ambulance at Red" },
  { id: "two_ambulances", label: "Two Ambulances Conflict" },
];

export default function UnifiedCorridorDashboard({
  theme = "dark",
  initialDashboardState = null,
  offlineOnly = false,
}) {
  const [corridor, setCorridor] = useState(() => createDefaultCorridor());
  const [selectedMapJunction, setSelectedMapJunction] = useState(() => corridor.junctions[1] || corridor.junctions[0]);
  const [dashboardState, setDashboardState] = useState(initialDashboardState);
  const [loading, setLoading] = useState(() => !initialDashboardState && !offlineOnly);
  const [errorMsg, setErrorMsg] = useState("");
  const [show3DView, setShow3DView] = useState(true);
  const [staleFrameDropped, setStaleFrameDropped] = useState(false);
  const lastSimTimeRef = useRef(
    initialDashboardState?.simulator?.state?.sim_time ?? null
  );

  const simMapping = useMemo(() => mapJunctionIds(corridor.junctions), [corridor.junctions]);
  const selectedSimId = selectedMapJunction
    ? simMapping.mapToSim[selectedMapJunction.junction_id] || "INT_B"
    : "INT_B";

  const fetchDashboardState = useCallback(async () => {
    if (typeof fetch === "undefined" || offlineOnly) return;
    try {
      const res = await authFetch("/api/v1/corridor/dashboard-state", { credentials: "include" });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setErrorMsg(err.detail || `Backend returned HTTP ${res.status}`);
        setLoading(false);
        return;
      }
      const data = await res.json();
      const nextT = data?.simulator?.state?.sim_time;
      if (data?.simulator?.connected && nextT !== undefined && !shouldAcceptSimFrame(lastSimTimeRef.current, nextT)) {
        setStaleFrameDropped(true);
        setLoading(false);
        return;
      }
      if (data?.simulator?.connected && nextT !== undefined) {
        lastSimTimeRef.current = Number(nextT);
        setStaleFrameDropped(false);
      }
      setDashboardState(data);
      setErrorMsg("");
      setLoading(false);
    } catch {
      setErrorMsg("Unable to reach Urban Flow backend.");
      setLoading(false);
    }
  }, [offlineOnly]);

  useEffect(() => {
    if (offlineOnly) return;
    fetchDashboardState();
    const timer = setInterval(fetchDashboardState, 2000);
    return () => clearInterval(timer);
  }, [fetchDashboardState, offlineOnly]);

  const postAction = async (url, body) => {
    setErrorMsg("");
    if (typeof fetch === "undefined") return null;
    try {
      const res = await authFetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setErrorMsg(data.detail || data.msg || `Request failed (${res.status})`);
        return null;
      }
      await fetchDashboardState();
      return data;
    } catch {
      setErrorMsg("Network error communicating with backend.");
      return null;
    }
  };

  const simConnected = Boolean(dashboardState?.simulator?.connected);

  // The simulator page has its own sign-in; each frame or window gets a one-time address (UF-01)
  const [simFrameUrl, setSimFrameUrl] = useState("");
  const getSimUrl = useCallback(async () => {
    try {
      const res = await authFetch("/api/simulator/link", { method: "POST" });
      const data = res.ok ? await res.json() : {};
      return simulatorAddress(data.url);
    } catch {
      return SIMULATOR;
    }
  }, []);
  const frameWanted = show3DView && simConnected && !offlineOnly;
  useEffect(() => {
    if (!frameWanted) {
      setSimFrameUrl("");
      return undefined;
    }
    let active = true;
    getSimUrl().then((url) => { if (active) setSimFrameUrl(url); });
    return () => { active = false; };
  }, [frameWanted, getSimUrl]);
  const openSimWindow = (event) => {
    event.preventDefault();
    const tab = window.open("about:blank", "_blank");
    getSimUrl().then((url) => {
      if (!tab) return;
      tab.opener = null;
      tab.location.replace(url);
    });
  };
  const simState = dashboardState?.simulator?.state || null;
  const simPaused = Boolean(simState?.paused);
  const activeSource = dashboardState?.traffic_input?.active_source || "camera";
  const controlMode = dashboardState?.control_mode || "coordinated_emergency";
  const scenario = dashboardState?.scenario || "normal_city";
  const bridgeHealth = dashboardState?.bridge_health || { status: "DISCONNECTED", connected: false };
  const observations = dashboardState?.traffic_input?.observations || {};
  const selectedObs = observations[selectedSimId] || null;
  const selectedSig = simState?.signals?.[selectedSimId] || null;
  const coordDecisions = dashboardState?.coordination_decisions || {};
  const emgDecisions = dashboardState?.emergency_decisions || {};
  const platoons = dashboardState?.platoons || [];
  const emergencyHistory = dashboardState?.emergency_history || [];
  const metrics = simState?.metrics || null;
  const detectorStatus = dashboardState?.ambulance_detector || null;

  return (
    <section className="corridor-section unified-dashboard" id="unified-command" aria-label="Unified Corridor Command Center">
      <div className="section-head">
        <div>
          <div className="eyebrow">UNIFIED MULTI-JUNCTION COMMAND CENTER</div>
          <h2>Corridor Control, Platoon Coordination &amp; 3D Simulation</h2>
          <p className="corridor-subtitle">
            Live integration of the 2D corridor map, normalized camera/simulation inputs, predictive platoon coordination, emergency priority, and 3D traffic simulator.
          </p>
        </div>

        <div className="corridor-toolbar">
          <span className="corridor-pill-btn" data-testid="sim-time-pill">
            <Clock size={14} />
            <span>
              Sim Time: {simState ? `${Number(simState.sim_time || 0).toFixed(1)}s` : "0.0s"}
              {simState ? (simPaused ? " (PAUSED)" : " (RUNNING)") : ""}
            </span>
          </span>

          <span className={`corridor-pill-btn ${bridgeHealth.connected ? "active" : ""}`} data-testid="bridge-health-pill">
            {bridgeHealth.connected ? <Wifi size={14} /> : <WifiOff size={14} />}
            <span>
              Bridge: {bridgeHealth.status || "DISCONNECTED"}
              {bridgeHealth.last_latency_ms != null ? ` (${bridgeHealth.last_latency_ms}ms)` : ""}
            </span>
          </span>

          <button
            type="button"
            className="corridor-pill-btn"
            onClick={fetchDashboardState}
            title="Refresh live state"
          >
            <RefreshCw size={14} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {loading && (
        <div className="corridor-alert" role="status">
          <Activity size={15} />
          <span>Loading live corridor &amp; simulator state...</span>
        </div>
      )}

      {errorMsg && (
        <div className="corridor-alert" role="alert">
          <AlertTriangle size={15} />
          <span>{errorMsg}</span>
        </div>
      )}

      {!bridgeHealth.connected && bridgeHealth.consecutive_failures > 0 && (
        <div className="corridor-alert" role="alert" data-testid="connection-interruption-alert">
          <WifiOff size={15} />
          <span>
            Connection interrupted ({bridgeHealth.consecutive_failures} failed attempts). Reconnecting automatically without altering signal controller state.
          </span>
        </div>
      )}

      {staleFrameDropped && (
        <div className="corridor-alert" role="status">
          <Clock size={15} />
          <span>Ignored delayed/out-of-order simulator update to preserve synchronized state.</span>
        </div>
      )}

      {/* Control Strip */}
      <div className="unified-controls-bar">
        <label className="unified-control-field">
          <span>Control Mode</span>
          <select
            aria-label="Control Mode"
            value={controlMode}
            onChange={(e) => postAction("/api/v1/corridor/control-mode", { mode: e.target.value })}
          >
            {CONTROL_MODES.map((m) => (
              <option key={m.id} value={m.id}>{m.label}</option>
            ))}
          </select>
        </label>

        <label className="unified-control-field">
          <span>Data Source</span>
          <select
            aria-label="Data Source"
            value={activeSource}
            onChange={(e) => postAction("/api/v1/traffic-input/source", { source: e.target.value })}
          >
            <option value="camera">Mode A: Real Camera / Video</option>
            <option value="simulation">Mode B: 3D Simulation</option>
          </select>
        </label>

        <label className="unified-control-field">
          <span>Traffic Scenario</span>
          <select
            aria-label="Traffic Scenario"
            value={scenario}
            onChange={(e) => postAction("/api/v1/corridor/scenario", { scenario: e.target.value })}
          >
            {SCENARIOS.map((sc) => (
              <option key={sc.id} value={sc.id}>{sc.label}</option>
            ))}
          </select>
        </label>

        <div className="unified-control-actions">
          <button
            type="button"
            className="corridor-pill-btn"
            disabled={!simConnected}
            onClick={() => postAction("/api/v1/bridge/control", { action: simPaused ? "resume" : "pause" })}
          >
            {simPaused ? <Play size={14} /> : <Pause size={14} />}
            <span>{simPaused ? "Resume Sim" : "Pause Sim"}</span>
          </button>

          <button
            type="button"
            className="corridor-pill-btn"
            onClick={() =>
              postAction("/api/v1/corridor/emergency/simulate", {
                source_junction: selectedSimId,
                destination_route: simMapping.orderedSimIds,
                approach: "NORTH",
                eta_seconds: 6.0,
              })
            }
          >
            <Ambulance size={14} />
            <span>Dispatch Test Ambulance</span>
          </button>
        </div>
      </div>

      {/* Embedded Interactive Corridor Map */}
      <Suspense fallback={<div className="corridor-alert">Loading interactive corridor map...</div>}>
        <CorridorMap
          corridorConfig={corridor}
          onCorridorChange={setCorridor}
          onSelectJunction={setSelectedMapJunction}
          theme={theme}
          offlineOnly={offlineOnly}
          externalSimState={simState}
          externalPlatoons={platoons}
          externalEmergencyDecisions={emgDecisions}
        />
      </Suspense>

      {/* Live Telemetry & 3D Simulation Grid */}
      <div className="unified-telemetry-grid">
        {/* 1. Selected Junction Live Counts, Signal State & Congestion */}
        <div className="corridor-panel">
          <div className="corridor-panel-head">
            <div>
              <span className="eyebrow">JUNCTION TELEMETRY • {selectedSimId}</span>
              <h3>{selectedMapJunction?.junction_id || "JCT-02"} — {selectedMapJunction?.name || "Central"}</h3>
            </div>
            <span className="corridor-badge">
              {selectedSig ? `${selectedSig.phase} (${selectedSig.remaining}s)` : "Signal Offline"}
            </span>
          </div>

          {!selectedObs ? (
            <p className="corridor-subtitle" data-testid="no-observations-msg">
              No live {activeSource} observations received for {selectedSimId} yet. Run camera analysis or start the 3D simulator.
            </p>
          ) : (
            <>
              <p className="corridor-subtitle">
                Source: <strong>{selectedObs.source}</strong> • Freshness:{" "}
                <strong>{selectedObs.is_fresh ? `${selectedObs.freshness_seconds}s (Fresh)` : `${selectedObs.freshness_seconds}s (Stale)`}</strong>
              </p>
              <div className="unified-approach-table">
                {["NORTH", "SOUTH", "EAST", "WEST"].map((app) => {
                  const rec = selectedObs.approaches?.[app];
                  const vc = rec?.vehicle_count ?? 0;
                  const ql = rec?.queue_length ?? 0;
                  const spd = rec?.average_speed ?? 0;
                  const cong = vc >= 15 ? "High" : vc >= 6 ? "Medium" : "Low";
                  return (
                    <div key={app} className="unified-approach-row">
                      <strong>{app}</strong>
                      <span>Count: {vc}</span>
                      <span>Queue: {ql}</span>
                      <span>Speed: {spd} m/s</span>
                      <span className={`cong-pill cong-${cong.toLowerCase()}`}>{cong}</span>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>

        {/* 2. Coordination Decisions, Green Wave & Platoon Predictions */}
        <div className="corridor-panel">
          <div className="corridor-panel-head">
            <div>
              <span className="eyebrow">PLATOON COORDINATION &amp; GREEN WAVE</span>
              <h3>Coordination Decisions</h3>
            </div>
            <ShieldCheck size={16} />
          </div>

          {Object.keys(coordDecisions).length === 0 ? (
            <p className="corridor-subtitle">Waiting for live observations to compute coordination decisions.</p>
          ) : (
            <div className="unified-list">
              {Object.entries(coordDecisions).map(([jid, dec]) => (
                <div key={jid} className="unified-list-item">
                  <strong>{jid}: {dec.mode}</strong>
                  <span>{dec.reason}</span>
                </div>
              ))}
            </div>
          )}

          <div className="corridor-subsection">
            <h4>Active Platoon Predictions ({platoons.length})</h4>
            {platoons.length === 0 ? (
              <p className="corridor-subtitle">No active platoons in transit.</p>
            ) : (
              <div className="unified-list">
                {platoons.map((p) => (
                  <div key={p.message_id} className="unified-list-item">
                    <strong>{p.source_junction} → {p.destination_junction} ({p.approach})</strong>
                    <span>N_arr ≈ {p.estimated_arrivals} • T_need: {p.required_clearance_s}s</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* 3. Emergency Priority & Event History */}
        <div className="corridor-panel">
          <div className="corridor-panel-head">
            <div>
              <span className="eyebrow">EMERGENCY PRIORITY</span>
              <h3>Ambulance &amp; Preemption Status</h3>
            </div>
            <Ambulance size={16} />
          </div>

          {detectorStatus && (
            <p className="corridor-subtitle">
              Vision Model ({detectorStatus.class_name}):{" "}
              <strong>{detectorStatus.model_trained ? "Trained & Validated" : "Untrained (Simulation/Manual Events Active)"}</strong>
            </p>
          )}

          {Object.values(emgDecisions).some((d) => d.emergency_active) ? (
            <div className="unified-list">
              {Object.values(emgDecisions)
                .filter((d) => d.emergency_active)
                .map((d) => (
                  <div key={d.junction_id} className="unified-list-item">
                    <strong>{d.junction_id}: {d.priority_approach} EMERGENCY GREEN</strong>
                    <span>{d.winning_emergency_id} ({d.source}) • Budget left: {d.remaining_preemption_budget_s}s</span>
                  </div>
                ))}
            </div>
          ) : (
            <p className="corridor-subtitle">No active emergency preemption; normal coordination active.</p>
          )}

          <div className="corridor-subsection">
            <h4>Emergency Event History ({emergencyHistory.length})</h4>
            {emergencyHistory.length === 0 ? (
              <p className="corridor-subtitle">No emergency events recorded in this session.</p>
            ) : (
              <div className="unified-list">
                {emergencyHistory.slice(-5).reverse().map((ev, idx) => (
                  <div key={`${ev.action}-${idx}`} className="unified-list-item">
                    <strong>{ev.action}</strong>
                    <span>{ev.emergency_id || ev.junction_id || ""}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* 4. 3D Simulation View & Real Performance Metrics */}
        <div className="corridor-panel">
          <div className="corridor-panel-head">
            <div>
              <span className="eyebrow">3D TRAFFIC SIMULATION &amp; METRICS</span>
              <h3>Live Simulator Viewport</h3>
            </div>
            <div className="unified-control-actions">
              <a
                href={SIMULATOR}
                onClick={openSimWindow}
                target="_blank"
                rel="noopener noreferrer"
                className="corridor-pill-btn"
                data-testid="open-3d-window-link"
              >
                <Box size={14} />
                <span>Open 3D Window</span>
              </a>
              <button
                type="button"
                className="corridor-pill-btn"
                onClick={() => setShow3DView((v) => !v)}
              >
                <Box size={14} />
                <span>{show3DView ? "Hide 3D" : "Show 3D"}</span>
              </button>
            </div>
          </div>

          {metrics ? (
            <div className="unified-metrics-row" data-testid="sim-metrics-row">
              <span>Active: <strong>{metrics.total_active ?? 0}</strong></span>
              <span>Throughput: <strong>{metrics.throughput ?? 0}/hr</strong></span>
              <span>Avg Delay: <strong>{metrics.avg_delay ?? 0}s</strong></span>
              <span>Avg Queue: <strong>{metrics.avg_queue ?? 0}</strong></span>
              <span>Density: <strong>{metrics.density ?? 0}/km</strong></span>
            </div>
          ) : (
            <p className="corridor-subtitle">Simulator metrics unavailable while 3D simulator is offline.</p>
          )}

          {show3DView && (
            simConnected && !offlineOnly ? (
              <iframe
                src={simFrameUrl || undefined}
                title="3D Traffic Simulation Viewport"
                sandbox={SIMULATOR_SANDBOX}
                className="unified-3d-iframe"
              />
            ) : (
              <div className="unified-3d-offline" data-testid="sim-3d-offline">
                <Radio size={18} />
                <p>3D TrafficSimulation is offline. Start it locally on <code>http://127.0.0.1:8765</code> to stream the live 3D corridor view.</p>
              </div>
            )
          )}
        </div>
      </div>
    </section>
  );
}
