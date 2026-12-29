/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Ambulance,
  MapPin,
  Navigation,
  Plus,
  Radio,
  RotateCcw,
  Route,
  Trash2,
  Wifi,
  WifiOff,
} from "lucide-react";
import {
  MAX_CORRIDOR_JUNCTIONS,
  MIN_CORRIDOR_JUNCTIONS,
  VALID_APPROACHES,
  VALID_CONGESTION_LEVELS,
  VALID_SIGNAL_STATES,
  computeAmbulanceRoute,
  createDefaultCorridor,
  createVitVelloreCorridor,
  haversineMeters,
  validateCoordinates,
  validateCorridorConfig,
  validateRoadConnection,
} from "./corridorSchema.js";
import { mapJunctionIds, toSimulatorCorridorPayload } from "./corridorBridge.js";
import { buildSynchronizedOverlay } from "./corridorSync.js";
import { authFetch } from "../../lib/session";

const CONGESTION_COLORS = {
  Low: "#22c55e",
  Medium: "#f59e0b",
  High: "#ef4444",
};

function signalBadgeColor(signalState) {
  const s = String(signalState || "").toUpperCase();
  if (s.includes("EMERGENCY")) return "#ef4444";
  if (s.includes("YELLOW")) return "#eab308";
  if (s.includes("ALL RED")) return "#dc2626";
  return "#22c55e";
}

/**
 * Create a self-contained offline Leaflet GridLayer rendering architectural map tiles
 * directly onto local HTML5 canvases (zero external network calls, 100% CSP-safe).
 */
export function createOfflineGridLayer(L, theme = "dark") {
  const OfflineGridLayer = L.GridLayer.extend({
    createTile(coords) {
      const tile = document.createElement("canvas");
      const size = this.getTileSize();
      tile.width = size.x;
      tile.height = size.y;
      const ctx = tile.getContext("2d");
      if (!ctx) return tile;

      const isLight = theme === "light";
      ctx.fillStyle = isLight ? "#eef2f7" : "#0b1322";
      ctx.fillRect(0, 0, size.x, size.y);

      // Sub-grid
      ctx.strokeStyle = isLight ? "rgba(15, 23, 42, 0.06)" : "rgba(148, 163, 184, 0.08)";
      ctx.lineWidth = 1;
      for (let g = 0; g <= size.x; g += 32) {
        ctx.beginPath();
        ctx.moveTo(g, 0);
        ctx.lineTo(g, size.y);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(0, g);
        ctx.lineTo(size.x, g);
        ctx.stroke();
      }

      // Tile border
      ctx.strokeStyle = isLight ? "rgba(15, 23, 42, 0.14)" : "rgba(56, 189, 248, 0.14)";
      ctx.strokeRect(0, 0, size.x, size.y);

      ctx.fillStyle = isLight ? "rgba(15, 23, 42, 0.35)" : "rgba(148, 163, 184, 0.35)";
      ctx.font = "10px monospace";
      ctx.fillText(`LOCAL GRID z${coords.z} (${coords.x},${coords.y})`, 8, 16);
      return tile;
    },
  });
  return new OfflineGridLayer({ attribution: "UrbanFlow Local Offline Grid" });
}

// Leaflet shows a plain string as HTML. Names come from input fields and from the simulator, so every tooltip is an
// element that holds them as text (FM-4).
function tooltipContent(lines, { title = false } = {}) {
  const box = document.createElement("div");
  lines.forEach((line, index) => {
    if (index) box.append(document.createElement("br"));
    if (title && index === 0) {
      const heading = document.createElement("strong");
      heading.textContent = line;
      box.append(heading);
    } else {
      box.append(line);
    }
  });
  return box;
}

export default function CorridorMap({
  corridorConfig,
  onCorridorChange,
  onSelectJunction,
  theme = "dark",
  offlineOnly = false,
  externalSimState = null,
  externalPlatoons = [],
  externalEmergencyDecisions = {},
}) {
  const [internalCorridor, setInternalCorridor] = useState(() => createDefaultCorridor());
  const corridor = corridorConfig || internalCorridor;

  const setCorridor = (updater) => {
    const next = typeof updater === "function" ? updater(corridor) : updater;
    if (!corridorConfig) {
      setInternalCorridor(next);
    }
    if (onCorridorChange) {
      onCorridorChange(next);
    }
  };

  const [selectedId, setSelectedId] = useState(() => corridor.junctions[0]?.junction_id || "JCT-01");
  const isInitiallyOffline =
    offlineOnly || (typeof navigator !== "undefined" && navigator.onLine === false);
  const [useOnlineTiles, setUseOnlineTiles] = useState(() => !isInitiallyOffline);
  const [tileStatus, setTileStatus] = useState(isInitiallyOffline ? "offline" : "local-grid");
  const [formError, setFormError] = useState("");
  const [newJunctionName, setNewJunctionName] = useState("");
  const [newLat, setNewLat] = useState("");
  const [newLng, setNewLng] = useState("");
  const [simStatus, setSimStatus] = useState({
    connected: false,
    simTime: 0,
    signalMode: "fixed",
    paused: false,
    numJunctions: 0,
    selectedJunction: null,
    signals: {},
    queuesByInt: {},
  });
  const [simSyncMsg, setSimSyncMsg] = useState("");
  const [simNeedsConfirm, setSimNeedsConfirm] = useState(false);
  const [trafficSource, setTrafficSource] = useState("camera");
  const [trafficFreshness, setTrafficFreshness] = useState({});

  const mapContainerRef = useRef(null);
  const leafletRef = useRef(null);
  const mapInstanceRef = useRef(null);
  const layersRef = useRef(null);
  const tileLayerRef = useRef(null);

  const selectedJunction = useMemo(
    () => corridor.junctions.find((j) => j.junction_id === selectedId) || corridor.junctions[0] || null,
    [corridor.junctions, selectedId]
  );

  const validation = useMemo(() => validateCorridorConfig(corridor), [corridor]);
  const ambulancePath = useMemo(() => computeAmbulanceRoute(corridor), [corridor]);
  const simMapping = useMemo(() => mapJunctionIds(corridor.junctions), [corridor.junctions]);
  const syncOverlay = useMemo(
    () =>
      buildSynchronizedOverlay(
        corridor,
        externalSimState,
        externalPlatoons,
        externalEmergencyDecisions
      ),
    [corridor, externalSimState, externalPlatoons, externalEmergencyDecisions]
  );

  // Poll 3D simulator state when running in browser
  useEffect(() => {
    if (typeof window === "undefined" || typeof fetch === "undefined" || offlineOnly) return;
    let active = true;

    async function pollSim() {
      try {
        const res = await authFetch("/api/simulator/state", { credentials: "include" });
        if (!res.ok) return;
        const data = await res.json();
        if (!active) return;
        if (data?.connected && data.state) {
          const st = data.state;
          setSimStatus({
            connected: true,
            simTime: Number(st.sim_time || 0),
            signalMode: String(st.signal_mode || "fixed"),
            paused: Boolean(st.paused),
            numJunctions: Number(st.corridor?.num_junctions || Object.keys(st.signals || {}).length || 0),
            selectedJunction: st.selected_junction || null,
            signals: st.signals || {},
            queuesByInt: st.metrics?.queues_by_int || {},
          });
        } else {
          setSimStatus((prev) => (prev.connected ? { ...prev, connected: false } : prev));
        }
      } catch {
        // Simulator offline or headless test env
      }

      try {
        const obsRes = await authFetch("/api/v1/traffic-input/status", { credentials: "include" });
        if (obsRes.ok) {
          const obsData = await obsRes.json();
          if (active && obsData?.active_source) {
            setTrafficSource(obsData.active_source);
            setTrafficFreshness(obsData.sources || {});
          }
        }
      } catch {
        // Backend offline or headless test env
      }
    }

    pollSim();
    const timer = setInterval(pollSim, 2000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [offlineOnly]);

  // Select junction helper (syncs selection to 3D simulator when connected)
  const handleSelectJunction = (jid) => {
    setSelectedId(jid);
    const mappedSimId = simMapping.mapToSim[jid];
    if (onSelectJunction) {
      const found = corridor.junctions.find((j) => j.junction_id === jid);
      if (found) onSelectJunction({ ...found, simulator_junction_id: mappedSimId });
    }
    if (simStatus.connected && mappedSimId && typeof fetch !== "undefined") {
      authFetch("/api/simulator/select_junction", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ int_id: mappedSimId }),
      }).catch(() => {});
    }
  };

  const handleSwitchTrafficSource = async (nextSource) => {
    setTrafficSource(nextSource);
    if (typeof fetch === "undefined") return;
    try {
      const res = await authFetch("/api/v1/traffic-input/source", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ source: nextSource }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setFormError(err.detail || "Failed to switch traffic data source.");
      }
    } catch {
      // Keep local mode indicator if backend is offline
    }
  };

  const handleSyncToSimulator = async (force = false) => {
    setFormError("");
    setSimSyncMsg("");
    const built = toSimulatorCorridorPayload(corridor, { force });
    if (!built.valid || !built.payload) {
      setFormError(built.errors[0] || "Invalid corridor configuration.");
      return;
    }
    if (typeof fetch === "undefined") return;
    try {
      const res = await authFetch("/api/simulator/corridor", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(built.payload),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 409) {
        setSimNeedsConfirm(true);
        setSimSyncMsg(data.detail || "3D simulation is running. Confirm reset to apply new corridor.");
        return;
      }
      if (!res.ok) {
        setFormError(data.detail || "Failed to sync corridor to 3D simulator.");
        return;
      }
      setSimNeedsConfirm(false);
      setSimSyncMsg(`Synced ${built.payload.num_junctions} junctions to 3D simulator.`);
    } catch {
      setFormError("Unable to reach 3D simulator backend.");
    }
  };

  // Initialize Leaflet map client-side only (SSR-safe)
  useEffect(() => {
    if (typeof window === "undefined" || !mapContainerRef.current) return;
    let cancelled = false;

    async function initMap() {
      const leafletMod = await import("leaflet");
      await import("leaflet/dist/leaflet.css");
      if (cancelled || !mapContainerRef.current) return;

      const L = leafletMod.default || leafletMod;
      leafletRef.current = L;

      if (!mapInstanceRef.current) {
        const first = corridor.junctions[0] || { latitude: 0, longitude: 0 };
        const map = L.map(mapContainerRef.current, {
          center: [first.latitude, first.longitude],
          zoom: 15,
          zoomControl: true,
          attributionControl: true,
        });
        mapInstanceRef.current = map;
        layersRef.current = L.layerGroup().addTo(map);
      }
      renderTileLayer();
      renderCorridorOverlays();
    }

    initMap().catch(() => {
      // Gracefully keep inspector UI functional even if canvas/WebGL is unavailable in headless env
    });

    return () => {
      cancelled = true;
      if (mapInstanceRef.current) {
        try {
          mapInstanceRef.current.remove();
        } catch {
          // Ignore Leaflet SVG/Canvas teardown errors in headless jsdom environments
        }
        mapInstanceRef.current = null;
        layersRef.current = null;
        tileLayerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Switch between offline local grid and optional OpenStreetMap tiles
  const renderTileLayer = () => {
    const L = leafletRef.current;
    const map = mapInstanceRef.current;
    if (!L || !map) return;

    if (tileLayerRef.current) {
      map.removeLayer(tileLayerRef.current);
      tileLayerRef.current = null;
    }

    const canTryOnline =
      useOnlineTiles && !offlineOnly && (typeof navigator === "undefined" || navigator.onLine !== false);

    if (canTryOnline) {
      // The Content-Security-Policy of the app refuses these pictures on purpose, so the offline map appears instead:
      // they would tell OpenStreetMap where the junctions are (FM-1, see SECURITY.md section 9).
      const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors",
      });
      osm.on("tileerror", () => {
        if (mapInstanceRef.current && tileLayerRef.current === osm) {
          mapInstanceRef.current.removeLayer(osm);
          const offlineLayer = createOfflineGridLayer(L, theme);
          offlineLayer.addTo(mapInstanceRef.current);
          tileLayerRef.current = offlineLayer;
          setTileStatus("offline-fallback");
        }
      });
      osm.addTo(map);
      tileLayerRef.current = osm;
      setTileStatus("osm-online");
    } else {
      const offlineLayer = createOfflineGridLayer(L, theme);
      offlineLayer.addTo(map);
      tileLayerRef.current = offlineLayer;
      setTileStatus("offline");
    }
  };

  // Render road segments, ambulance route, and junction markers
  const renderCorridorOverlays = () => {
    const L = leafletRef.current;
    const map = mapInstanceRef.current;
    const group = layersRef.current;
    if (!L || !map || !group) return;

    try {
      group.clearLayers();
    } catch {
      return;
    }
    const jMap = new Map(corridor.junctions.map((j) => [j.junction_id, j]));

    // 1. Connecting road segments
    for (const road of corridor.roads) {
      const src = jMap.get(road.source_junction);
      const dst = jMap.get(road.destination_junction);
      if (!src || !dst) continue;
      const line = L.polyline(
        [
          [src.latitude, src.longitude],
          [dst.latitude, dst.longitude],
        ],
        {
          color: theme === "light" ? "#334155" : "#64748b",
          weight: 5,
          opacity: 0.85,
        }
      );
      line.bindTooltip(
        tooltipContent([
          `${road.road_id}: ${road.distance_meters}m · ${road.direction} · ${road.estimated_speed_mps} m/s`,
        ]),
        { sticky: true }
      );
      line.addTo(group);
    }

    // 2. Ambulance route visualization overlay
    if (ambulancePath.active && ambulancePath.coordinates.length >= 2) {
      const emgLine = L.polyline(ambulancePath.coordinates, {
        color: "#ef4444",
        weight: 4,
        dashArray: "10, 8",
        opacity: 0.95,
      });
      emgLine.bindTooltip(
        tooltipContent([
          `Ambulance Priority Corridor (${ambulancePath.totalMeters}m · ~${ambulancePath.etaSeconds}s ETA)`,
        ]),
        { sticky: true }
      );
      emgLine.addTo(group);
    }

    // 3. Junction markers (color-coded by congestion + selection ring)
    const bounds = [];
    for (const j of corridor.junctions) {
      const color = CONGESTION_COLORS[j.congestion_level] || CONGESTION_COLORS.Low;
      const isSelected = j.junction_id === selectedJunction?.junction_id;
      const isAmbOrigin =
        ambulancePath.active && corridor.ambulance_route?.origin_junction === j.junction_id;

      const marker = L.circleMarker([j.latitude, j.longitude], {
        radius: isSelected ? 12 : 9,
        color: isSelected ? "#facc15" : isAmbOrigin ? "#ef4444" : "#ffffff",
        weight: isSelected ? 3 : 2,
        fillColor: color,
        fillOpacity: 0.92,
      });

      const syncedJ = syncOverlay.junctions.find((sj) => sj.mapId === j.junction_id);
      const liveSignal = syncedJ?.signalPhase || j.signal_state;
      const simIdLabel = syncedJ?.simId ? ` / ${syncedJ.simId}` : "";

      marker.bindTooltip(
        tooltipContent(
          [
            `${j.junction_id}${simIdLabel} — ${j.name}`,
            `Congestion: ${j.congestion_level}`,
            `Signal: ${liveSignal}`,
          ],
          { title: true }
        ),
        { direction: "top" }
      );
      marker.on("click", () => handleSelectJunction(j.junction_id));
      marker.addTo(group);
      bounds.push([j.latitude, j.longitude]);
    }

    // Synchronized platoon release/arrival highlights (read-only overlay)
    for (const pl of syncOverlay.platoonLinks) {
      L.polyline([pl.from, pl.to], {
        color: "#38bdf8",
        weight: 6,
        opacity: 0.72,
        dashArray: "8, 6",
      })
        .bindTooltip(tooltipContent([`Platoon ${pl.sourceSim} → ${pl.destSim} (N_arr≈${pl.arrivals})`]))
        .addTo(group);
    }

    // Synchronized emergency route progression
    for (const es of syncOverlay.emergencySegments) {
      L.polyline([es.from, es.to], {
        color: "#ef4444",
        weight: 7,
        opacity: 0.9,
      }).addTo(group);
    }

    // Synchronized 3D vehicle positions projected onto the 2D corridor
    for (const veh of syncOverlay.vehicles) {
      L.circleMarker([veh.lat, veh.lng], {
        radius: veh.isEmergency ? 6 : 3.5,
        color: veh.isEmergency ? "#ffffff" : "#0f172a",
        weight: veh.isEmergency ? 2 : 1,
        fillColor: veh.isEmergency ? "#ef4444" : "#38bdf8",
        fillOpacity: 0.95,
      })
        .bindTooltip(tooltipContent([`${veh.id} (${veh.vclass}) • ${Number(veh.speed).toFixed(1)} m/s`]))
        .addTo(group);
    }

    if (bounds.length >= 2 && typeof map.fitBounds === "function") {
      try {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 16 });
      } catch {
        // Ignore fitBounds errors in zero-dimension headless test containers
      }
    }
  };

  useEffect(() => {
    try {
      renderTileLayer();
    } catch {
      // Ignore headless test tile layer errors
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [useOnlineTiles, theme, offlineOnly]);

  useEffect(() => {
    try {
      renderCorridorOverlays();
    } catch {
      // Ignore headless test overlay errors
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [corridor, selectedId, theme, syncOverlay]);

  // Add a new junction (up to 4) and connect it to the previous terminal junction
  const handleAddJunction = (e) => {
    e.preventDefault();
    setFormError("");
    if (corridor.junctions.length >= MAX_CORRIDOR_JUNCTIONS) {
      setFormError(`Maximum ${MAX_CORRIDOR_JUNCTIONS} junctions allowed in the corridor.`);
      return;
    }

    const last = corridor.junctions[corridor.junctions.length - 1];
    const lat = newLat.trim() !== "" ? Number(newLat) : Number((last.latitude - 0.0022).toFixed(6));
    const lng = newLng.trim() !== "" ? Number(newLng) : Number((last.longitude + 0.0014).toFixed(6));
    const coordCheck = validateCoordinates(lat, lng);
    if (!coordCheck.valid) {
      setFormError(coordCheck.error);
      return;
    }

    const nextNum = corridor.junctions.length + 1;
    let nextId = `JCT-0${nextNum}`;
    const existingIds = new Set(corridor.junctions.map((j) => j.junction_id));
    let suffix = nextNum;
    while (existingIds.has(nextId)) {
      suffix += 1;
      nextId = `JCT-0${suffix}`;
    }

    const name = newJunctionName.trim() || `Junction ${nextNum}`;
    const dist = haversineMeters(last.latitude, last.longitude, lat, lng) || 250;
    const roadId = `RD-${last.junction_id}-${nextId}`;

    const newJunction = {
      junction_id: nextId,
      name,
      latitude: lat,
      longitude: lng,
      connected_roads: [roadId],
      approach_directions: ["North", "South", "East", "West"],
      signal_state: "NORTH-SOUTH GREEN",
      congestion_level: "Low",
      distance_to_next_junction: null,
    };

    const updatedJunctions = corridor.junctions.map((j, idx) =>
      idx === corridor.junctions.length - 1
        ? {
            ...j,
            distance_to_next_junction: dist,
            connected_roads: [...j.connected_roads, roadId],
          }
        : j
    );
    updatedJunctions.push(newJunction);

    const newRoad = {
      road_id: roadId,
      source_junction: last.junction_id,
      destination_junction: nextId,
      distance_meters: dist,
      direction: "North-South Bidirectional",
      estimated_speed_mps: 12.5,
    };

    setCorridor({
      ...corridor,
      junctions: updatedJunctions,
      roads: [...corridor.roads, newRoad],
    });
    setSelectedId(nextId);
    setNewJunctionName("");
    setNewLat("");
    setNewLng("");
  };

  // Remove a junction (minimum 3 must remain)
  const handleRemoveJunction = (jid) => {
    setFormError("");
    if (corridor.junctions.length <= MIN_CORRIDOR_JUNCTIONS) {
      setFormError(`At least ${MIN_CORRIDOR_JUNCTIONS} junctions are required in the corridor.`);
      return;
    }
    const remaining = corridor.junctions.filter((j) => j.junction_id !== jid);
    // Rebuild consecutive road links cleanly for remaining junctions
    const remainingRoads = [];
    for (let i = 0; i < remaining.length; i++) {
      remaining[i] = { ...remaining[i], connected_roads: [], distance_to_next_junction: null };
    }
    for (let i = 0; i < remaining.length - 1; i++) {
      const a = remaining[i];
      const b = remaining[i + 1];
      const existing = corridor.roads.find(
        (r) =>
          (r.source_junction === a.junction_id && r.destination_junction === b.junction_id) ||
          (r.source_junction === b.junction_id && r.destination_junction === a.junction_id)
      );
      const dist = existing
        ? existing.distance_meters
        : haversineMeters(a.latitude, a.longitude, b.latitude, b.longitude) || 250;
      const rid = existing ? existing.road_id : `RD-${a.junction_id}-${b.junction_id}`;
      a.distance_to_next_junction = dist;
      a.connected_roads.push(rid);
      b.connected_roads.push(rid);
      remainingRoads.push(
        existing || {
          road_id: rid,
          source_junction: a.junction_id,
          destination_junction: b.junction_id,
          distance_meters: dist,
          direction: "North-South Bidirectional",
          estimated_speed_mps: 12.5,
        }
      );
    }

    const nextAmb = { ...corridor.ambulance_route };
    if (nextAmb.origin_junction === jid) nextAmb.origin_junction = remaining[remaining.length - 1].junction_id;
    if (nextAmb.destination_junction === jid) nextAmb.destination_junction = remaining[0].junction_id;

    setCorridor({
      ...corridor,
      junctions: remaining,
      roads: remainingRoads,
      ambulance_route: nextAmb,
    });
    if (selectedId === jid) {
      setSelectedId(remaining[0].junction_id);
    }
  };

  // Update selected junction field with coordinate validation
  const updateSelectedJunction = (patch) => {
    if (!selectedJunction) return;
    setFormError("");
    const candidate = { ...selectedJunction, ...patch };
    const coordCheck = validateCoordinates(candidate.latitude, candidate.longitude);
    if (!coordCheck.valid) {
      setFormError(coordCheck.error);
      return;
    }

    const nextJunctions = corridor.junctions.map((j) =>
      j.junction_id === selectedJunction.junction_id ? candidate : j
    );
    // Recompute distances for roads touching this junction
    const jMap = new Map(nextJunctions.map((j) => [j.junction_id, j]));
    const nextRoads = corridor.roads.map((r) => {
      if (
        (r.source_junction === candidate.junction_id || r.destination_junction === candidate.junction_id) &&
        ("latitude" in patch || "longitude" in patch)
      ) {
        const src = jMap.get(r.source_junction);
        const dst = jMap.get(r.destination_junction);
        if (src && dst) {
          return {
            ...r,
            distance_meters: haversineMeters(src.latitude, src.longitude, dst.latitude, dst.longitude) || r.distance_meters,
          };
        }
      }
      return r;
    });

    setCorridor({ ...corridor, junctions: nextJunctions, roads: nextRoads });
  };

  const toggleApproachDirection = (dir) => {
    if (!selectedJunction) return;
    const cur = new Set(selectedJunction.approach_directions || []);
    if (cur.has(dir)) {
      if (cur.size <= 1) {
        setFormError("Each junction must keep at least one approach direction.");
        return;
      }
      cur.delete(dir);
    } else {
      cur.add(dir);
    }
    updateSelectedJunction({ approach_directions: VALID_APPROACHES.filter((d) => cur.has(d)) });
  };

  const updateRoad = (roadId, patch) => {
    setFormError("");
    const target = corridor.roads.find((r) => r.road_id === roadId);
    if (!target) return;
    const candidate = { ...target, ...patch };
    const jIds = new Set(corridor.junctions.map((j) => j.junction_id));
    const check = validateRoadConnection(candidate, jIds);
    if (!check.valid) {
      setFormError(check.error);
      return;
    }
    setCorridor({
      ...corridor,
      roads: corridor.roads.map((r) => (r.road_id === roadId ? candidate : r)),
    });
  };

  return (
    <section className="corridor-section" id="corridor-map" aria-label="Interactive Traffic Corridor Map">
      <div className="section-head">
        <div>
          <div className="eyebrow">MULTI-JUNCTION CORRIDOR TOPOLOGY</div>
          <h2>Interactive Corridor Map (3–4 Junctions)</h2>
          <p className="corridor-subtitle">
            Configure consecutive junctions, road links, congestion levels, signal states, and emergency ambulance corridors — works online with OpenStreetMap or 100% offline.
          </p>
        </div>

        <div className="corridor-toolbar">
          <button
            type="button"
            className={`corridor-pill-btn ${trafficSource === "camera" ? "active" : ""}`}
            data-testid="traffic-source-toggle"
            onClick={() => handleSwitchTrafficSource(trafficSource === "camera" ? "simulation" : "camera")}
            title="Switch normalized traffic observation source between Camera/Video and 3D Simulation"
          >
            <Radio size={14} />
            <span>Source: {trafficSource === "camera" ? "Camera / Video" : "3D Simulation"}</span>
          </button>

          <span
            className={`corridor-pill-btn ${simStatus.connected ? "active" : ""}`}
            data-testid="sim-status-badge"
            title="Live 3D TrafficSimulation connection status"
          >
            <Activity size={14} />
            <span>
              {simStatus.connected
                ? `3D Sim: ${simStatus.numJunctions}J • ${simStatus.signalMode.toUpperCase()} (${simStatus.simTime.toFixed(0)}s)`
                : "3D Sim: Offline"}
            </span>
          </span>

          <button
            type="button"
            className="corridor-pill-btn"
            onClick={() => handleSyncToSimulator(false)}
            disabled={!validation.valid}
            title="Load this 2D corridor configuration into the 3D TrafficSimulator"
          >
            <Navigation size={14} />
            <span>Sync to 3D Sim</span>
          </button>

          {simNeedsConfirm && (
            <button
              type="button"
              className="corridor-pill-btn active"
              onClick={() => handleSyncToSimulator(true)}
            >
              <AlertTriangle size={14} />
              <span>Confirm Reset &amp; Sync</span>
            </button>
          )}

          <button
            type="button"
            className={`corridor-pill-btn ${tileStatus === "osm-online" ? "active" : ""}`}
            onClick={() => setUseOnlineTiles((v) => !v)}
            disabled={offlineOnly}
            title="Toggle between local offline grid tiles and OpenStreetMap tiles"
          >
            {tileStatus === "osm-online" ? <Wifi size={14} /> : <WifiOff size={14} />}
            <span>
              {tileStatus === "osm-online"
                ? "OSM Online Tiles"
                : tileStatus === "offline-fallback"
                ? "Offline Fallback Grid"
                : "Offline Local Grid"}
            </span>
          </button>

          <button
            type="button"
            className="corridor-pill-btn"
            data-testid="vit-vellore-preset-btn"
            onClick={() => {
              const vit = createVitVelloreCorridor();
              setCorridor(vit);
              setSelectedId(vit.junctions[0].junction_id);
              setFormError("");
            }}
            title="Load VIT Vellore Campus 4-Gate Corridor (Gates 1, 2, 3, and 11)"
          >
            <MapPin size={14} />
            <span>VIT Vellore Map</span>
          </button>

          <button
            type="button"
            className="corridor-pill-btn"
            onClick={() => {
              const reset = createDefaultCorridor();
              setCorridor(reset);
              setSelectedId(reset.junctions[0].junction_id);
              setFormError("");
            }}
          >
            <RotateCcw size={14} />
            <span>Reset Corridor</span>
          </button>
        </div>
      </div>

      {(formError || !validation.valid) && (
        <div className="corridor-alert" role="alert">
          <AlertTriangle size={15} />
          <span>{formError || validation.errors[0]}</span>
        </div>
      )}

      {simSyncMsg && !formError && (
        <div className="corridor-alert" role="status">
          <Activity size={15} />
          <span>{simSyncMsg}</span>
        </div>
      )}

      <div className="corridor-grid">
        <div className="corridor-map-card">
          <div className="corridor-map-header">
            <div className="corridor-name-edit">
              <MapPin size={15} />
              <input
                type="text"
                aria-label="Corridor Name"
                value={corridor.corridor_name}
                onChange={(e) => setCorridor({ ...corridor, corridor_name: e.target.value })}
              />
            </div>

            <div className="corridor-legend">
              <span><i style={{ background: CONGESTION_COLORS.Low }} />Low</span>
              <span><i style={{ background: CONGESTION_COLORS.Medium }} />Medium</span>
              <span><i style={{ background: CONGESTION_COLORS.High }} />High</span>
              <span><i className="amb-dash" />Ambulance Route</span>
            </div>
          </div>

          <div
            ref={mapContainerRef}
            className="corridor-leaflet-canvas"
            data-testid="corridor-leaflet-container"
            data-tile-mode={tileStatus}
          />

          <div className="corridor-junction-strip">
            {corridor.junctions.map((j) => {
              const active = j.junction_id === selectedJunction?.junction_id;
              return (
                <button
                  key={j.junction_id}
                  type="button"
                  className={`corridor-jct-pill ${active ? "selected" : ""}`}
                  onClick={() => handleSelectJunction(j.junction_id)}
                >
                  <span
                    className="corridor-jct-dot"
                    style={{ backgroundColor: CONGESTION_COLORS[j.congestion_level] || "#22c55e" }}
                  />
                  <div className="corridor-jct-meta">
                    <strong>{j.junction_id}: {j.name}</strong>
                    <small>
                      <Radio size={11} style={{ color: signalBadgeColor(j.signal_state) }} />{" "}
                      {j.signal_state}
                      {j.distance_to_next_junction != null ? ` · Next: ${j.distance_to_next_junction}m` : " · Terminal"}
                    </small>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <aside className="corridor-inspector">
          {selectedJunction && (
            <div className="corridor-panel">
              <div className="corridor-panel-head">
                <div>
                  <span className="eyebrow">
                    SELECTED JUNCTION • 3D SIM: {simMapping.mapToSim[selectedJunction.junction_id] || "UNMAPPED"}
                  </span>
                  <h3>{selectedJunction.junction_id} — {selectedJunction.name}</h3>
                  <a
                    href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${selectedJunction.latitude},${selectedJunction.longitude}`)}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="corridor-pill-btn"
                    data-testid="open-google-maps-link"
                    style={{ marginTop: 6, display: "inline-flex" }}
                  >
                    <Navigation size={13} />
                    <span>Open in Google Maps</span>
                  </a>
                  {simStatus.connected && simStatus.signals[simMapping.mapToSim[selectedJunction.junction_id]] && (
                    <p className="corridor-subtitle">
                      Live 3D Phase: <strong>{simStatus.signals[simMapping.mapToSim[selectedJunction.junction_id]].phase}</strong>{" "}
                      ({simStatus.signals[simMapping.mapToSim[selectedJunction.junction_id]].remaining}s)
                    </p>
                  )}
                  {(() => {
                    const simId = simMapping.mapToSim[selectedJunction.junction_id];
                    const f = trafficFreshness?.[trafficSource]?.[simId];
                    if (!f || !f.available) {
                      return (
                        <p className="corridor-subtitle">
                          Input ({trafficSource}): <strong>No fresh observation</strong>
                        </p>
                      );
                    }
                    return (
                      <p className="corridor-subtitle">
                        Input ({trafficSource}):{" "}
                        <strong>{f.is_fresh ? `Fresh (${f.freshness_seconds}s ago)` : `Stale (${f.freshness_seconds}s ago)`}</strong>
                      </p>
                    );
                  })()}
                </div>
                <button
                  type="button"
                  className="corridor-icon-btn danger"
                  onClick={() => handleRemoveJunction(selectedJunction.junction_id)}
                  disabled={corridor.junctions.length <= MIN_CORRIDOR_JUNCTIONS}
                  title="Remove junction (minimum 3 required)"
                >
                  <Trash2 size={14} />
                </button>
              </div>

              <div className="corridor-form-grid">
                <label>
                  <span>Junction Name</span>
                  <input
                    type="text"
                    value={selectedJunction.name}
                    onChange={(e) => updateSelectedJunction({ name: e.target.value })}
                  />
                </label>

                <label>
                  <span>Signal State</span>
                  <select
                    value={selectedJunction.signal_state}
                    onChange={(e) => updateSelectedJunction({ signal_state: e.target.value })}
                  >
                    {VALID_SIGNAL_STATES.map((st) => (
                      <option key={st} value={st}>{st}</option>
                    ))}
                  </select>
                </label>

                <label>
                  <span>Latitude (-90..90)</span>
                  <input
                    type="number"
                    step="0.0001"
                    value={selectedJunction.latitude}
                    onChange={(e) => updateSelectedJunction({ latitude: Number(e.target.value) })}
                  />
                </label>

                <label>
                  <span>Longitude (-180..180)</span>
                  <input
                    type="number"
                    step="0.0001"
                    value={selectedJunction.longitude}
                    onChange={(e) => updateSelectedJunction({ longitude: Number(e.target.value) })}
                  />
                </label>

                <label>
                  <span>Congestion Level</span>
                  <select
                    value={selectedJunction.congestion_level}
                    onChange={(e) => updateSelectedJunction({ congestion_level: e.target.value })}
                  >
                    {VALID_CONGESTION_LEVELS.map((lvl) => (
                      <option key={lvl} value={lvl}>{lvl}</option>
                    ))}
                  </select>
                </label>

                <label>
                  <span>Distance to Next (m)</span>
                  <input
                    type="number"
                    min="0"
                    value={selectedJunction.distance_to_next_junction ?? ""}
                    placeholder="Terminal"
                    onChange={(e) =>
                      updateSelectedJunction({
                        distance_to_next_junction: e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                  />
                </label>
              </div>

              <div className="corridor-approaches">
                <span>Approach Directions</span>
                <div className="corridor-chip-row">
                  {VALID_APPROACHES.map((dir) => {
                    const active = selectedJunction.approach_directions.includes(dir);
                    return (
                      <button
                        key={dir}
                        type="button"
                        className={`corridor-chip ${active ? "active" : ""}`}
                        onClick={() => toggleApproachDirection(dir)}
                      >
                        {dir}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="corridor-connected-roads">
                <span>Connected Roads ({selectedJunction.connected_roads.length})</span>
                <div className="corridor-road-list">
                  {corridor.roads
                    .filter((r) => selectedJunction.connected_roads.includes(r.road_id))
                    .map((r) => (
                      <div key={r.road_id} className="corridor-road-item">
                        <div className="corridor-road-title">
                          <Route size={13} />
                          <strong>{r.road_id}</strong>
                          <small>{r.source_junction} → {r.destination_junction}</small>
                        </div>
                        <div className="corridor-road-inputs">
                          <label>
                            <span>Dist (m)</span>
                            <input
                              type="number"
                              min="1"
                              value={r.distance_meters}
                              onChange={(e) => updateRoad(r.road_id, { distance_meters: Number(e.target.value) })}
                            />
                          </label>
                          <label>
                            <span>Speed (m/s)</span>
                            <input
                              type="number"
                              min="1"
                              step="0.5"
                              value={r.estimated_speed_mps}
                              onChange={(e) => updateRoad(r.road_id, { estimated_speed_mps: Number(e.target.value) })}
                            />
                          </label>
                        </div>
                      </div>
                    ))}
                </div>
              </div>
            </div>
          )}

          {/* Add Junction (3 to 4) */}
          <form className="corridor-panel" onSubmit={handleAddJunction}>
            <div className="corridor-panel-head">
              <div>
                <span className="eyebrow">CORRIDOR EXPANSION</span>
                <h4>Add Junction ({corridor.junctions.length}/{MAX_CORRIDOR_JUNCTIONS})</h4>
              </div>
            </div>
            <div className="corridor-form-grid">
              <label className="full">
                <span>Name</span>
                <input
                  type="text"
                  placeholder="e.g. East Gate Junction"
                  value={newJunctionName}
                  onChange={(e) => setNewJunctionName(e.target.value)}
                />
              </label>
              <label>
                <span>Lat (optional)</span>
                <input
                  type="number"
                  step="0.0001"
                  placeholder="Auto"
                  value={newLat}
                  onChange={(e) => setNewLat(e.target.value)}
                />
              </label>
              <label>
                <span>Lng (optional)</span>
                <input
                  type="number"
                  step="0.0001"
                  placeholder="Auto"
                  value={newLng}
                  onChange={(e) => setNewLng(e.target.value)}
                />
              </label>
            </div>
            <button
              type="submit"
              className="button button-primary corridor-add-btn"
              disabled={corridor.junctions.length >= MAX_CORRIDOR_JUNCTIONS}
            >
              <Plus size={14} /> Add Junction
            </button>
          </form>

          {/* Ambulance Route Visualization */}
          <div className="corridor-panel">
            <div className="corridor-panel-head">
              <div>
                <span className="eyebrow">EMERGENCY CORRIDOR</span>
                <h4><Ambulance size={15} /> Ambulance Route Preview</h4>
              </div>
              <label className="corridor-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(corridor.ambulance_route?.enabled)}
                  onChange={(e) =>
                    setCorridor({
                      ...corridor,
                      ambulance_route: { ...corridor.ambulance_route, enabled: e.target.checked },
                    })
                  }
                />
                <span>Show Route</span>
              </label>
            </div>

            <div className="corridor-form-grid">
              <label>
                <span>Origin Junction</span>
                <select
                  value={corridor.ambulance_route?.origin_junction || ""}
                  onChange={(e) =>
                    setCorridor({
                      ...corridor,
                      ambulance_route: { ...corridor.ambulance_route, origin_junction: e.target.value },
                    })
                  }
                >
                  {corridor.junctions.map((j) => (
                    <option key={j.junction_id} value={j.junction_id}>{j.junction_id}</option>
                  ))}
                </select>
              </label>
              <label>
                <span>Destination Junction</span>
                <select
                  value={corridor.ambulance_route?.destination_junction || ""}
                  onChange={(e) =>
                    setCorridor({
                      ...corridor,
                      ambulance_route: { ...corridor.ambulance_route, destination_junction: e.target.value },
                    })
                  }
                >
                  {corridor.junctions.map((j) => (
                    <option key={j.junction_id} value={j.junction_id}>{j.junction_id}</option>
                  ))}
                </select>
              </label>
            </div>

            {ambulancePath.active && (
              <div className="corridor-amb-stats">
                <span><Navigation size={13} /> Path: <b>{ambulancePath.junctionIds.join(" → ")}</b></span>
                <span><Activity size={13} /> {ambulancePath.totalMeters} m · ~{ambulancePath.etaSeconds}s ETA</span>
              </div>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}
