/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { haversineMeters, validateCorridorConfig } from "./corridorSchema.js";

/**
 * Documented Map-to-Simulator Scale:
 * 1.0 real-world meter on the 2D Leaflet corridor map corresponds to 1.0 meter
 * in the 3D TrafficSimulation world coordinate space (clamped per segment to
 * [80, 220] simulator units so 3D road markings, stop lines, and buildings fit cleanly).
 */
export const DEFAULT_SCALE_METERS_PER_UNIT = 1.0;
export const MIN_SIM_SEGMENT_METERS = 80;
export const MAX_SIM_SEGMENT_METERS = 220;

export const SIMULATOR_JUNCTION_IDS = ["INT_A", "INT_B", "INT_C", "INT_D"];

const DIRECTION_MAP = {
  NORTHBOUND: "NORTHBOUND",
  NORTH: "NORTHBOUND",
  NB: "NORTHBOUND",
  SOUTHBOUND: "SOUTHBOUND",
  SOUTH: "SOUTHBOUND",
  SB: "SOUTHBOUND",
  EASTBOUND: "EASTBOUND",
  EAST: "EASTBOUND",
  EB: "EASTBOUND",
  WESTBOUND: "WESTBOUND",
  WEST: "WESTBOUND",
  WB: "WESTBOUND",
};

const APPROACH_MAP = {
  North: "NORTH",
  South: "SOUTH",
  East: "EAST",
  West: "WEST",
};

/**
 * Convert a 2D map distance in meters into a 3D simulator road-segment length.
 */
export function convertMapDistanceToSim(
  distanceMeters,
  scaleMetersPerUnit = DEFAULT_SCALE_METERS_PER_UNIT
) {
  const raw = Number(distanceMeters);
  const scale = Number(scaleMetersPerUnit);
  if (!Number.isFinite(raw) || raw <= 0 || !Number.isFinite(scale) || scale <= 0) {
    return 120;
  }
  const scaled = Math.round(raw * scale * 100) / 100;
  return Math.max(MIN_SIM_SEGMENT_METERS, Math.min(MAX_SIM_SEGMENT_METERS, scaled));
}

/**
 * Normalize a 2D map travel direction string to the 3D simulator direction enum.
 */
export function mapTravelDirectionToSim(direction) {
  const key = String(direction || "SOUTHBOUND").trim().toUpperCase();
  return DIRECTION_MAP[key] || "SOUTHBOUND";
}

/**
 * Map ordered 2D map junction IDs (3-4 junctions) deterministically to 3D simulator IDs (INT_A..INT_D).
 */
export function mapJunctionIds(junctions = []) {
  const mapToSim = {};
  const simToMap = {};
  const orderedSimIds = [];

  const bounded = junctions.slice(0, SIMULATOR_JUNCTION_IDS.length);
  bounded.forEach((j, idx) => {
    const simId = SIMULATOR_JUNCTION_IDS[idx];
    const mapId = j.junction_id;
    mapToSim[mapId] = simId;
    simToMap[simId] = mapId;
    orderedSimIds.push(simId);
  });

  return { mapToSim, simToMap, orderedSimIds };
}

/**
 * Convert a 2D Urban Flow corridorConfig into the common simulator corridor payload
 * without duplicating the map's junction database.
 */
export function toSimulatorCorridorPayload(corridorConfig, options = {}) {
  const check = validateCorridorConfig(corridorConfig);
  if (!check.valid) {
    return { valid: false, errors: check.errors, payload: null };
  }

  const scale = Number(options.scaleMetersPerUnit ?? DEFAULT_SCALE_METERS_PER_UNIT);
  const junctions = corridorConfig.junctions;
  const { mapToSim, simToMap, orderedSimIds } = mapJunctionIds(junctions);

  // Build lookup of consecutive segment distances from roads or haversine fallback
  const segmentDistances = [];
  for (let i = 0; i < junctions.length - 1; i++) {
    const src = junctions[i];
    const dst = junctions[i + 1];
    const matchingRoad = corridorConfig.roads.find(
      (r) =>
        (r.source_junction === src.junction_id && r.destination_junction === dst.junction_id) ||
        (r.source_junction === dst.junction_id && r.destination_junction === src.junction_id)
    );
    const rawMeters =
      matchingRoad?.distance_meters ??
      src.distance_to_next_junction ??
      haversineMeters(src.latitude, src.longitude, dst.latitude, dst.longitude);
    segmentDistances.push(convertMapDistanceToSim(rawMeters, scale));
  }

  // Place INT_B (index 1) at z = 0.0 so the hero central intersection stays centered at origin
  const zPositions = new Array(junctions.length).fill(0);
  if (junctions.length >= 2) {
    zPositions[0] = -segmentDistances[0];
    zPositions[1] = 0;
    for (let i = 2; i < junctions.length; i++) {
      zPositions[i] = zPositions[i - 1] + segmentDistances[i - 1];
    }
  }

  const customPositions = {};
  const approachMapping = {};
  junctions.forEach((j, idx) => {
    const simId = orderedSimIds[idx];
    customPositions[simId] = [0.0, Math.round(zPositions[idx] * 100) / 100];
    approachMapping[simId] = (j.approach_directions || []).map(
      (app) => APPROACH_MAP[app] || String(app).toUpperCase()
    );
  });

  const roadMapping = corridorConfig.roads.map((r) => {
    const simSrc = mapToSim[r.source_junction] || null;
    const simDst = mapToSim[r.destination_junction] || null;
    const dir = mapTravelDirectionToSim(r.direction);
    const suffix = dir === "NORTHBOUND" ? "NB" : dir === "SOUTHBOUND" ? "SB" : dir.slice(0, 2);
    return {
      map_road_id: r.road_id,
      sim_road_id: simSrc && simDst ? `SEG_${simSrc}_${simDst}_${suffix}` : null,
      source_map_junction: r.source_junction,
      destination_map_junction: r.destination_junction,
      source_sim_junction: simSrc,
      destination_sim_junction: simDst,
      map_distance_meters: r.distance_meters,
      sim_distance_meters: convertMapDistanceToSim(r.distance_meters, scale),
      direction: dir,
      estimated_speed_mps: r.estimated_speed_mps,
    };
  });

  const avgSpacing =
    segmentDistances.length > 0
      ? Math.round((segmentDistances.reduce((a, b) => a + b, 0) / segmentDistances.length) * 100) / 100
      : 120;

  return {
    valid: true,
    errors: [],
    payload: {
      corridor_name: corridorConfig.corridor_name || "Urban Flow Corridor",
      num_junctions: junctions.length,
      spacing: avgSpacing,
      scale_meters_per_unit: scale,
      corridor_order: orderedSimIds,
      custom_positions: customPositions,
      junction_mapping: {
        map_to_sim: mapToSim,
        sim_to_map: simToMap,
      },
      approach_mapping: approachMapping,
      road_mapping: roadMapping,
      force: Boolean(options.force),
    },
  };
}
