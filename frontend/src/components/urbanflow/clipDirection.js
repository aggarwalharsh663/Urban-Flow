/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

const DIRECTIONS = ["North", "South", "East", "West"];

/** The direction a file name stands for, or null when it names none or more than one (UF-22). */
export function directionOfClip(fileName) {
  const name = fileName.toLowerCase();
  const words = DIRECTIONS.filter((d) => name.includes(d.toLowerCase()));
  if (words.length) return words.length === 1 ? words[0] : null; // "northeast.mp4" is not North
  const marks = DIRECTIONS.filter((d, i) =>
    new RegExp(`[_-]${d[0].toLowerCase()}[_-]|cam_?${i + 1}(?!\\d)`).test(name)); // "cam10" is not camera 1
  return marks.length === 1 ? marks[0] : null;
}

/** Puts clips into directions. A clip never takes the place of another one without a word: see notUsed. */
export function assignClips(clips, current) {
  const files = { ...current };
  const taken = new Set();
  const unnamed = [];
  const notUsed = [];
  for (const clip of clips) {
    const direction = directionOfClip(clip.name);
    if (!direction) unnamed.push(clip);
    else if (taken.has(direction)) notUsed.push(clip);
    else {
      files[direction] = clip;
      taken.add(direction);
    }
  }
  for (const clip of unnamed) {
    const free = DIRECTIONS.find((d) => !files[d]);
    if (free) files[free] = clip;
    else notUsed.push(clip);
  }
  return { files, notUsed };
}

/** Text of a user inside a Markdown report: never a link, heading or table of its own. */
export const plainMarkdown = (text) => String(text).replace(/\s+/g, " ").replace(/[\\`*_{}[\]()#+!|<>~-]/g, "\\$&");
