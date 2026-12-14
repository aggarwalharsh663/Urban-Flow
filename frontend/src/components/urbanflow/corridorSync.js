/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { mapJunctionIds } from "./corridorBridge.js";

/**
 * Guard against delayed or out-of-order frontend poll responses so stale frames
 * cannot regress simulation time or corrupt the synchronized visualization.
 * Allows legitimate restarts (when nextSimTime drops near 0 after a longer run).
 */
export function shouldAcceptSimFrame(prevSimTime, nextSimTime) {
  const nextT = Number(nextSimTime);
  if (!Number.isFinite(nextT) || nextT < 0) return false;
  if (prevSimTime === null || prevSimTime === undefined) return true;
  const prevT = Number(prevSimTime);
  if (!Number.isFinite(prevT)) return true;
  if (nextT >= prevT) return true;
  // Allow explicit simulation restart/reset
  if (nextT <= 1.0 && prevT >= 3.0) return true;
  return false;
}

/**
 * Project a 3D TrafficSimulation (x, z) coordinate onto the 2D geographic corridor
 * by interpolating along the mapped junction chain (preserving connectivity & direction).
 */
export function projectSimPointToMap(simX, simZ, corridor, simIntersections) {
  const junctions = corridor?.junctions || [];
  if (junctions.length === 0) return null;

  const { orderedSimIds } = mapJunctionIds(junctions);
  const anchors = orderedSimIds.map((simId, idx) => {
    const j = junctions[idx];
    const simPos = simIntersections?.[simId] || { x: 0, z: (idx - 1) * 120 };
    return {
      simId,
      mapId: j.junction_id,
      lat: j.latitude,
      lng: j.longitude,
      z: Number(simPos.z ?? (idx - 1) * 120),
    };
  });

  anchors.sort((a, b) => a.z - b.z);
  const z = Number(simZ) || 0;
  const x = Number(simX) || 0;

  let a = anchors[0];
  let b = anchors[anchors.length - 1];
  if (anchors.length >= 2) {
    if (z <= anchors[0].z) {
      a = anchors[0];
      b = anchors[1];
    } else if (z >= anchors[anchors.length - 1].z) {
      a = anchors[anchors.length - 2];
      b = anchors[anchors.length - 1];
    } else {
      for (let i = 0; i < anchors.length - 1; i++) {
        if (z >= anchors[i].z && z <= anchors[i + 1].z) {
          a = anchors[i];
          b = anchors[i + 1];
          break;
        }
      }
    }
  }

  const dz = b.z - a.z || 120;
  const t = Math.max(-0.85, Math.min(1.85, (z - a.z) / dz));
  const baseLat = a.lat + (b.lat - a.lat) * t;
  const baseLng = a.lng + (b.lng - a.lng) * t;

  // Cross-street lateral offset (~1 deg lat ≈ 111,320 m)
  const dLat = b.lat - a.lat;
  const dLng = b.lng - a.lng;
  const segLen = Math.hypot(dLat, dLng) || 1e-6;
  const perpLat = -dLng / segLen;
  const perpLng = dLat / segLen;
  const offsetDeg = x / 111320;

  return {
    lat: baseLat + perpLat * offsetDeg,
    lng: baseLng + perpLng * offsetDeg,
  };
}

/**
 * Build a read-only synchronized overlay snapshot for the 2D Leaflet map
 * from live simulator state and corridor coordination state.
 */
export function buildSynchronizedOverlay(corridor, simState, platoons = [], emergencyDecisions = {}) {
  if (!corridor || !Array.isArray(corridor.junctions)) {
    return {
      simTime: 0,
      paused: false,
      junctions: [],
      vehicles: [],
      platoonLinks: [],
      emergencySegments: [],
    };
  }

  const { mapToSim, simToMap } = mapJunctionIds(corridor.junctions);
  const simSignals = simState?.signals || {};
  const simIntersections = simState?.corridor?.intersections || {};

  const syncedJunctions = corridor.junctions.map((j) => {
    const simId = mapToSim[j.junction_id];
    const sig = simSignals[simId];
    const emg = emergencyDecisions?.[simId];
    return {
      mapId: j.junction_id,
      simId,
      name: j.name,
      latitude: j.latitude,
      longitude: j.longitude,
      signalPhase: sig?.phase || j.signal_state,
      remaining: sig?.remaining ?? null,
      emergencyActive: Boolean(sig?.emergency || emg?.emergency_active),
    };
  });

  const vehicles = (simState?.vehicles || [])
    .slice(0, 80)
    .map((v) => {
      const pt = projectSimPointToMap(v.x, v.z, corridor, simIntersections);
      if (!pt) return null;
      return {
        id: v.id,
        vclass: v.cls || v.vclass || "CAR",
        isEmergency: Boolean(v.emg),
        speed: v.spd ?? v.speed ?? 0,
        lat: pt.lat,
        lng: pt.lng,
      };
    })
    .filter(Boolean);

  const jById = new Map(corridor.junctions.map((j) => [j.junction_id, j]));
  const platoonLinks = (platoons || [])
    .map((p) => {
      const srcMap = simToMap[p.source_junction];
      const dstMap = simToMap[p.destination_junction];
      const a = jById.get(srcMap);
      const b = jById.get(dstMap);
      if (!a || !b) return null;
      return {
        messageId: p.message_id,
        from: [a.latitude, a.longitude],
        to: [b.latitude, b.longitude],
        sourceSim: p.source_junction,
        destSim: p.destination_junction,
        arrivals: p.estimated_arrivals,
        clearanceS: p.required_clearance_s,
      };
    })
    .filter(Boolean);

  const emergencySegments = [];
  const activeEmgIds = Object.entries(emergencyDecisions || {})
    .filter(([, d]) => d?.emergency_active)
    .map(([simId]) => simToMap[simId])
    .filter(Boolean);

  for (let i = 0; i < activeEmgIds.length - 1; i++) {
    const a = jById.get(activeEmgIds[i]);
    const b = jById.get(activeEmgIds[i + 1]);
    if (a && b) {
      emergencySegments.push({
        from: [a.latitude, a.longitude],
        to: [b.latitude, b.longitude],
      });
    }
  }

  return {
    simTime: Number(simState?.sim_time || 0),
    paused: Boolean(simState?.paused),
    junctions: syncedJunctions,
    vehicles,
    platoonLinks,
    emergencySegments,
  };
}
