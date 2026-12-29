/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */
import { describe, expect, it } from "vitest";
import { assignClips, directionOfClip, plainMarkdown } from "../components/urbanflow/clipDirection.js";

const clip = (name) => ({ name });
const none = { North: null, South: null, East: null, West: null };

describe("clip names (UF-22)", () => {
  it.each([
    ["north.mp4", "North"], ["Junction_SOUTH_2.mp4", "South"], ["a_e_b.mp4", "East"], ["x-w-y.avi", "West"],
    ["cam1.mp4", "North"], ["cam_4.mp4", "West"], ["cam3-day.mp4", "East"],
    ["northeast.mp4", null], ["south-west.mp4", null], ["cam10.mp4", null], ["cam_12.mp4", null], ["clip.mp4", null],
  ])("%s", (name, direction) => expect(directionOfClip(name)).toBe(direction));

  it("puts four unnamed clips into the four directions", () => {
    const { files, notUsed } = assignClips(["a", "b", "c", "d"].map(clip), none);
    expect(Object.values(files).map((f) => f.name)).toEqual(["a", "b", "c", "d"]);
    expect(notUsed).toEqual([]);
  });

  it("never replaces a clip silently", () => {
    const { files, notUsed } = assignClips([clip("x.mp4"), clip("y.mp4")], { ...none, North: clip("old"), South: clip("old2"), East: clip("old3") });
    expect(files).toEqual({ North: clip("old"), South: clip("old2"), East: clip("old3"), West: clip("x.mp4") });
    expect(notUsed).toEqual([clip("y.mp4")]);
  });

  it("reports a second clip for the same direction instead of putting it somewhere else", () => {
    const { files, notUsed } = assignClips([clip("north1.mp4"), clip("north2.mp4")], none);
    expect(files).toEqual({ ...none, North: clip("north1.mp4") });
    expect(notUsed).toEqual([clip("north2.mp4")]);
  });

  it("keeps a junction name plain in the Markdown report", () => {
    expect(plainMarkdown("Main Road 5")).toBe("Main Road 5");
    expect(plainMarkdown("[Click](x)\n# Big")).toBe("\\[Click\\]\\(x\\) \\# Big");
  });
});
