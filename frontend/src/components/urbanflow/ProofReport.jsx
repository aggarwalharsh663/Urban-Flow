// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import { useEffect, useState } from "react";
import { Download } from "lucide-react";

const ROWS = [
  { key: "wait_per_trip", label: "Waiting per trip", unit: "s", digits: 0, better: "down" },
  { key: "trip_seconds", label: "Time per trip", unit: "s", digits: 0, better: "down" },
  { key: "speed_kmh", label: "Average speed", unit: "km/h", digits: 1, better: "up" },
  { key: "queue", label: "Vehicles standing still", unit: "", digits: 0, better: "down" },
  { key: "trips_per_hour", label: "Trips finished per hour", unit: "", digits: 0, better: "up" },
  { key: "idle_fuel_l_per_hour", label: "Fuel burned standing still, estimate", unit: "L/h", digits: 1, better: "down" },
];

export default function ProofReport() {
  const [proof, setProof] = useState(null);
  useEffect(() => {
    let alive = true;
    fetch("/vit-sim/proof.json").then((r) => (r.ok ? r.json() : null)).then((data) => { if (alive) setProof(data); }).catch(() => {});
    return () => { alive = false; };
  }, []);
  if (!proof?.loads?.length) return null;
  const change = (load, row) => ((load.urban_flow[row.key] - load.fixed[row.key]) / load.fixed[row.key]) * 100;
  return (
    <div className="vit-panel vit-proof">
      <div className="vit-panel-head">
        <h3>Proof report: Urban Flow against fixed timers</h3>
        <a className="vit-tool" href="/vit-sim/proof-report.html" download="Urban Flow proof report.html"><Download size={15} />Download report</a>
      </div>
      <div className="vit-table-scroll">
        <table className="vit-table">
          <thead><tr><th>Average result</th>{proof.loads.map((load) => <th key={load.vehicles} colSpan={3}>{load.name} ({load.vehicles} vehicles)</th>)}</tr>
            <tr><th />{proof.loads.flatMap((load) => ["Fixed", "Urban Flow", "Change"].map((h) => <th key={`${load.vehicles}${h}`}>{h}</th>))}</tr></thead>
          <tbody>
            {ROWS.map((row) => (
              <tr key={row.key}>
                <td>{row.label}{row.unit && ` (${row.unit})`}</td>
                {proof.loads.flatMap((load) => {
                  const pct = change(load, row);
                  const good = Math.abs(pct) < 1 ? "" : (pct > 0) === (row.better === "up") ? "good" : "bad";
                  return [
                    <td key={`${load.vehicles}f`}>{load.fixed[row.key].toFixed(row.digits)}</td>,
                    <td key={`${load.vehicles}u`}>{load.urban_flow[row.key].toFixed(row.digits)}</td>,
                    <td key={`${load.vehicles}c`}><span className={`vit-change ${good}`}>{pct > 0 ? "+" : ""}{Math.round(pct)}%</span></td>,
                  ];
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="vit-note">Simulation result from {proof.date}, not a real-road measurement: {proof.runs} different traffic patterns of {proof.minutes} minutes for each traffic level, on the VIT campus map with its 28 junctions. Urban Flow was given only what a camera would see: {proof.camera_m} m of each road, with {proof.missed_percent}% of the vehicles missed. The fixed timers are the simulation&apos;s own, not tuned by a traffic engineer.</p>
      <p className="vit-note">With perfect counts of 90 m of road, as in the live demo above, waiting per trip would fall by {proof.loads.map((load) => `${Math.round((1 - load.perfect.wait_per_trip / load.fixed.wait_per_trip) * 100)}%`).join(", ")}.</p>
    </div>
  );
}
