/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// FM-4: the tooltips of the corridor map must show names as text, never as HTML.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CorridorMap from "../components/urbanflow/CorridorMap.jsx";
import { createDefaultCorridor } from "../components/urbanflow/corridorSchema.js";

const { shown } = vi.hoisted(() => ({ shown: [] as HTMLElement[] }));

// Leaflet without drawing. A tooltip gets its content exactly as in Leaflet 1.9.4 (DivOverlay._updateContent).
vi.mock("leaflet", () => {
  const layer = () => {
    const self: Record<string, unknown> = {};
    for (const name of ["addTo", "on", "clearLayers", "remove", "removeLayer", "fitBounds", "invalidateSize", "setView"]) self[name] = () => self;
    self.bindTooltip = (content: string | HTMLElement) => {
      const node = document.createElement("div");
      if (typeof content === "string") node.innerHTML = content;
      else node.appendChild(content);
      shown.push(node);
      return self;
    };
    return self;
  };
  const L = {
    map: layer, layerGroup: layer, polyline: layer, circleMarker: layer, tileLayer: layer,
    GridLayer: { extend: () => function Grid() { return layer(); } },
  };
  return { ...L, default: L };
});
vi.mock("leaflet/dist/leaflet.css", () => ({}));

const ATTACKS = {
  "event handler": "<img src=x onerror=window.hacked=1>",
  script: "<script>window.hacked=1</script>",
  svg: "<svg/onload=window.hacked=1>",
  "unsafe link": '<a href="javascript:window.hacked=1">open</a>',
  "broken HTML": '</strong></div><b title="<i onmouseover=window.hacked=1',
  "written as entities": "&lt;img src=x onerror=window.hacked=1&gt;",
};

const texts = () => shown.map((node) => node.textContent);
const tags = () => new Set(shown.flatMap((node) => [...node.querySelectorAll("*")].map((el) => el.tagName)));

async function tooltips(props: object) {
  render(<CorridorMap offlineOnly {...props} />);
  await waitFor(() => expect(shown.length).toBeGreaterThan(4));
}

beforeEach(() => { shown.length = 0; });
afterEach(cleanup);

describe("tooltips of the corridor map", () => {
  it.each(Object.entries(ATTACKS))("show every value from outside as text: %s", async (_, attack) => {
    const corridor = createDefaultCorridor({ junctionCount: 3 });
    corridor.junctions[0] = { ...corridor.junctions[0], name: attack, congestion_level: attack };
    corridor.roads[0] = { ...corridor.roads[0], direction: attack };
    const state = {
      sim_time: 5,
      signals: { INT_A: { phase: attack }, INT_B: { phase: attack }, INT_C: { phase: attack } },
      vehicles: [{ id: attack, cls: attack, x: 0, z: 0, spd: attack }],
    };
    const platoons = [{ source_junction: "INT_A", destination_junction: "INT_B", estimated_arrivals: attack }];
    await tooltips({ corridorConfig: corridor, externalSimState: state, externalPlatoons: platoons });

    const all = texts();
    expect(all.filter((t) => t?.includes(attack)).length).toBeGreaterThanOrEqual(5);
    expect(all).toContain(`${attack} (${attack}) • NaN m/s`);
    expect(all.some((t) => t?.startsWith("Platoon INT_A → INT_B") && t.includes(attack))).toBe(true);
    expect([...tags()].filter((tag) => !["DIV", "STRONG", "BR"].includes(tag))).toEqual([]);
    expect(shown.flatMap((node) => [...node.querySelectorAll("*")]).every((el) => el.attributes.length === 0)).toBe(true);
    expect((window as unknown as { hacked?: number }).hacked).toBeUndefined();
  });

  it("show a name that was typed into the field as text", async () => {
    await tooltips({});
    shown.length = 0;
    fireEvent.change(screen.getByDisplayValue("Corridor Gate North"), { target: { value: ATTACKS["event handler"] } });
    await waitFor(() => expect(texts().some((t) => t?.includes(ATTACKS["event handler"]))).toBe(true));
    expect(tags().has("IMG")).toBe(false);
  });

  it("keep their layout: a bold title and one line for each value", async () => {
    const corridor = createDefaultCorridor({ junctionCount: 3 });
    corridor.junctions[0] = { ...corridor.junctions[0], name: "Gate 1 & 2 <North>" };
    await tooltips({
      corridorConfig: corridor,
      externalSimState: { sim_time: 5, vehicles: [{ id: "CAR_001", cls: "CAR", x: 0, z: 0, spd: 12.34 }] },
    });
    const junction = shown.find((node) => node.textContent?.includes("Gate 1 & 2 <North>"))!;
    expect(junction.querySelector("strong")!.textContent).toMatch(/^JCT-01.* — Gate 1 & 2 <North>$/);
    expect(junction.querySelectorAll("br")).toHaveLength(2);
    expect(junction.textContent).toMatch(/Congestion: Low.*Signal: NORTH-SOUTH GREEN/);
    expect(texts()).toContain("CAR_001 (CAR) • 12.3 m/s");
    expect(texts().some((t) => /^RD-01-02: \d+m · /.test(t ?? ""))).toBe(true);
    expect(texts().some((t) => t?.startsWith("Ambulance Priority Corridor ("))).toBe(true);
  });
});
