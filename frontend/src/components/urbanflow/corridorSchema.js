/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

export const MIN_CORRIDOR_JUNCTIONS = 3;
export const MAX_CORRIDOR_JUNCTIONS = 4;
export const VALID_APPROACHES = ["North", "South", "East", "West"];
export const VALID_CONGESTION_LEVELS = ["Low", "Medium", "High"];
export const VALID_SIGNAL_STATES = [
  "NORTH-SOUTH GREEN",
  "EAST-WEST GREEN",
  "NORTH-SOUTH YELLOW",
  "EAST-WEST YELLOW",
  "ALL RED",
  "EMERGENCY GREEN",
];

/**
 * Compute great-circle distance in meters between two WGS84 coordinates.
 */
export function haversineMeters(lat1, lon1, lat2, lon2) {
  const R = 6371000;
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return Math.round(2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
}

/**
 * Validate WGS84 latitude and longitude bounds.
 */
export function validateCoordinates(latitude, longitude) {
  const lat = Number(latitude);
  const lng = Number(longitude);
  if (!Number.isFinite(lat) || lat < -90 || lat > 90) {
    return { valid: false, error: "Latitude must be a finite number between -90 and 90." };
  }
  if (!Number.isFinite(lng) || lng < -180 || lng > 180) {
    return { valid: false, error: "Longitude must be a finite number between -180 and 180." };
  }
  return { valid: true, latitude: lat, longitude: lng };
}

/**
 * Validate a single junction object against the corridor data model.
 */
export function validateJunction(junction) {
  if (!junction || typeof junction !== "object") {
    return { valid: false, error: "Junction must be an object." };
  }
  const jid = String(junction.junction_id || "").trim();
  const name = String(junction.name || "").trim();
  if (!jid) {
    return { valid: false, error: "junction_id is required." };
  }
  if (!name) {
    return { valid: false, error: `Junction ${jid} requires a non-empty name.` };
  }
  const coordCheck = validateCoordinates(junction.latitude, junction.longitude);
  if (!coordCheck.valid) {
    return coordCheck;
  }
  if (
    junction.distance_to_next_junction !== null &&
    junction.distance_to_next_junction !== undefined &&
    (!Number.isFinite(Number(junction.distance_to_next_junction)) ||
      Number(junction.distance_to_next_junction) < 0)
  ) {
    return { valid: false, error: "distance_to_next_junction must be >= 0 or null." };
  }
  return { valid: true };
}

/**
 * Validate a single road connection against the corridor data model and junction set.
 */
export function validateRoadConnection(road, junctionIds) {
  if (!road || typeof road !== "object") {
    return { valid: false, error: "Road connection must be an object." };
  }
  const rid = String(road.road_id || "").trim();
  if (!rid) {
    return { valid: false, error: "road_id is required." };
  }
  if (!road.source_junction || !road.destination_junction) {
    return { valid: false, error: `Road ${rid} must specify source_junction and destination_junction.` };
  }
  if (road.source_junction === road.destination_junction) {
    return { valid: false, error: `Road ${rid} cannot connect a junction to itself.` };
  }
  if (junctionIds && (!junctionIds.has(road.source_junction) || !junctionIds.has(road.destination_junction))) {
    return {
      valid: false,
      error: `Road ${rid} references missing junction (${road.source_junction} -> ${road.destination_junction}).`,
    };
  }
  const dist = Number(road.distance_meters);
  const speed = Number(road.estimated_speed_mps);
  if (!Number.isFinite(dist) || dist <= 0) {
    return { valid: false, error: `Road ${rid} distance_meters must be > 0.` };
  }
  if (!Number.isFinite(speed) || speed <= 0) {
    return { valid: false, error: `Road ${rid} estimated_speed_mps must be > 0.` };
  }
  return { valid: true };
}

/**
 * Validate an entire corridor configuration (junction uniqueness, 3-4 bounds, and road integrity).
 */
export function validateCorridorConfig(config) {
  const errors = [];
  if (!config || !Array.isArray(config.junctions) || !Array.isArray(config.roads)) {
    return { valid: false, errors: ["Corridor must contain junctions and roads arrays."] };
  }
  if (config.junctions.length < MIN_CORRIDOR_JUNCTIONS || config.junctions.length > MAX_CORRIDOR_JUNCTIONS) {
    errors.push(`Corridor must contain between ${MIN_CORRIDOR_JUNCTIONS} and ${MAX_CORRIDOR_JUNCTIONS} junctions.`);
  }

  const seenIds = new Set();
  for (const j of config.junctions) {
    const res = validateJunction(j);
    if (!res.valid) {
      errors.push(res.error);
    }
    if (j?.junction_id) {
      if (seenIds.has(j.junction_id)) {
        errors.push(`Duplicate junction_id detected: ${j.junction_id}.`);
      }
      seenIds.add(j.junction_id);
    }
  }

  const seenRoads = new Set();
  for (const r of config.roads) {
    const res = validateRoadConnection(r, seenIds);
    if (!res.valid) {
      errors.push(res.error);
    }
    if (r?.road_id) {
      if (seenRoads.has(r.road_id)) {
        errors.push(`Duplicate road_id detected: ${r.road_id}.`);
      }
      seenRoads.add(r.road_id);
    }
  }

  // Verify every consecutive junction pair has a matching road connection or declared link
  for (let i = 0; i < config.junctions.length - 1; i++) {
    const src = config.junctions[i].junction_id;
    const dst = config.junctions[i + 1].junction_id;
    const hasLink = config.roads.some(
      (r) =>
        (r.source_junction === src && r.destination_junction === dst) ||
        (r.source_junction === dst && r.destination_junction === src)
    );
    if (!hasLink) {
      errors.push(`Missing road connection between consecutive junctions ${src} and ${dst}.`);
    }
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Build a generic, configurable starter corridor (not tied to a hardcoded city).
 * Users can customize origin coordinates, junction names, approaches, signals, and roads.
 */
export function createDefaultCorridor({
  corridorName = "Configurable Arterial Corridor",
  baseLat = 0.0,
  baseLng = 0.0,
  junctionCount = 4,
} = {}) {
  const count = Math.max(MIN_CORRIDOR_JUNCTIONS, Math.min(MAX_CORRIDOR_JUNCTIONS, Number(junctionCount) || 4));
  const stepLat = 0.0022; // ~245 m spacing
  const stepLng = 0.0014;
  const templates = [
    { name: "Corridor Gate North", signal_state: "NORTH-SOUTH GREEN", congestion_level: "Low" },
    { name: "Central Plaza Junction", signal_state: "NORTH-SOUTH GREEN", congestion_level: "High" },
    { name: "Market Crossroad", signal_state: "EAST-WEST GREEN", congestion_level: "Medium" },
    { name: "South Terminal", signal_state: "NORTH-SOUTH GREEN", congestion_level: "Low" },
  ];

  const junctions = [];
  for (let i = 0; i < count; i++) {
    const jid = `JCT-0${i + 1}`;
    const lat = Number((baseLat + (count - 1 - i) * stepLat).toFixed(6));
    const lng = Number((baseLng + i * stepLng).toFixed(6));
    const tpl = templates[i] || templates[0];
    junctions.push({
      junction_id: jid,
      name: tpl.name,
      latitude: lat,
      longitude: lng,
      connected_roads: [],
      approach_directions: ["North", "South", "East", "West"],
      signal_state: tpl.signal_state,
      congestion_level: tpl.congestion_level,
      distance_to_next_junction: null,
    });
  }

  const roads = [];
  for (let i = 0; i < junctions.length - 1; i++) {
    const a = junctions[i];
    const b = junctions[i + 1];
    const dist = haversineMeters(a.latitude, a.longitude, b.latitude, b.longitude) || 280;
    const roadId = `RD-0${i + 1}-0${i + 2}`;
    a.distance_to_next_junction = dist;
    a.connected_roads.push(roadId);
    b.connected_roads.push(roadId);
    roads.push({
      road_id: roadId,
      source_junction: a.junction_id,
      destination_junction: b.junction_id,
      distance_meters: dist,
      direction: "North-South Bidirectional",
      estimated_speed_mps: 12.5,
    });
  }

  return {
    corridor_name: corridorName,
    junctions,
    roads,
    ambulance_route: {
      enabled: true,
      origin_junction: junctions[junctions.length - 1].junction_id,
      destination_junction: junctions[0].junction_id,
    },
  };
}

/**
 * Create the 4-junction VIT Vellore Campus Main Road corridor (Gates 1, 2, 3, and 11).
 */
export function createVitVelloreCorridor() {
  const specs = [
    {
      id: "JCT-01",
      name: "VIT Main Gate (Gate 1 / MGR)",
      lat: 12.9692,
      lng: 79.1559,
      cong: "Medium",
      sig: "NORTH-SOUTH GREEN",
    },
    {
      id: "JCT-02",
      name: "VIT Gate 2 (SMV / Woodys)",
      lat: 12.9690,
      lng: 79.1582,
      cong: "High",
      sig: "NORTH-SOUTH GREEN",
    },
    {
      id: "JCT-03",
      name: "VIT Gate 3 (TT / Lake / LH)",
      lat: 12.9686,
      lng: 79.1605,
      cong: "Medium",
      sig: "EAST-WEST GREEN",
    },
    {
      id: "JCT-04",
      name: "VIT Gate 11 (SJT / PRP)",
      lat: 12.9681,
      lng: 79.1642,
      cong: "Low",
      sig: "NORTH-SOUTH GREEN",
    },
  ];

  const roads = [];
  const junctions = specs.map((s, idx) => {
    const next = specs[idx + 1];
    const dist = next ? haversineMeters(s.lat, s.lng, next.lat, next.lng) : null;
    return {
      junction_id: s.id,
      name: s.name,
      latitude: s.lat,
      longitude: s.lng,
      connected_roads: [],
      approach_directions: ["North", "South", "East", "West"],
      signal_state: s.sig,
      congestion_level: s.cong,
      distance_to_next_junction: dist,
    };
  });

  for (let i = 0; i < junctions.length - 1; i++) {
    const a = junctions[i];
    const b = junctions[i + 1];
    const roadId = `RD-VIT-${i + 1}-${i + 2}`;
    const dist = a.distance_to_next_junction || 220;
    a.connected_roads.push(roadId);
    b.connected_roads.push(roadId);
    roads.push({
      road_id: roadId,
      source_junction: a.junction_id,
      destination_junction: b.junction_id,
      distance_meters: dist,
      direction: "East-West Bidirectional",
      estimated_speed_mps: 11.5,
    });
  }

  return {
    corridor_name: "VIT Vellore Campus Corridor (Katpadi Main Rd)",
    junctions,
    roads,
    ambulance_route: {
      enabled: true,
      origin_junction: "JCT-04",
      destination_junction: "JCT-01",
    },
  };
}

/**
 * Compute ordered path coordinates and road IDs for the ambulance priority route.
 */
export function computeAmbulanceRoute(corridor) {
  const routeCfg = corridor?.ambulance_route;
  if (!routeCfg?.enabled || !corridor?.junctions?.length) {
    return { active: false, junctionIds: [], coordinates: [], totalMeters: 0, etaSeconds: 0 };
  }
  const jMap = new Map(corridor.junctions.map((j) => [j.junction_id, j]));
  const startIdx = corridor.junctions.findIndex((j) => j.junction_id === routeCfg.origin_junction);
  const endIdx = corridor.junctions.findIndex((j) => j.junction_id === routeCfg.destination_junction);
  if (startIdx === -1 || endIdx === -1 || startIdx === endIdx) {
    return { active: false, junctionIds: [], coordinates: [], totalMeters: 0, etaSeconds: 0 };
  }

  const step = startIdx < endIdx ? 1 : -1;
  const junctionIds = [];
  for (let idx = startIdx; idx !== endIdx + step; idx += step) {
    junctionIds.push(corridor.junctions[idx].junction_id);
  }

  let totalMeters = 0;
  let etaSeconds = 0;
  for (let i = 0; i < junctionIds.length - 1; i++) {
    const a = junctionIds[i];
    const b = junctionIds[i + 1];
    const road = corridor.roads.find(
      (r) =>
        (r.source_junction === a && r.destination_junction === b) ||
        (r.source_junction === b && r.destination_junction === a)
    );
    const ja = jMap.get(a);
    const jb = jMap.get(b);
    const dist = road ? Number(road.distance_meters) : haversineMeters(ja.latitude, ja.longitude, jb.latitude, jb.longitude);
    const speed = road ? Math.max(1, Number(road.estimated_speed_mps)) : 15;
    totalMeters += dist;
    etaSeconds += dist / speed;
  }

  const coordinates = junctionIds.map((id) => {
    const j = jMap.get(id);
    return [j.latitude, j.longitude];
  });

  return {
    active: true,
    junctionIds,
    coordinates,
    totalMeters: Math.round(totalMeters),
    etaSeconds: Number(etaSeconds.toFixed(1)),
  };
}
