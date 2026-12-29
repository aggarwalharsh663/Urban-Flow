/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

/**
 * The contract between the page and the main process (UF-02).
 *
 * Every operation a page may start is listed here with the exact input it takes. Both ways into the main
 * process use this list: the preload channels and the app://urbanflow/api/ routes. What is not listed
 * does not exist. No operation takes a file path: files only arrive as uploaded bytes.
 */

const CHANNEL_PREFIX = 'urbanflow:';
const MAX_JSON_BYTES = 64 * 1024;
const DIRECTIONS = ['North', 'South', 'East', 'West'];
const MAX_VEHICLES = 10000;

class ContractError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ContractError';
  }
}

function isPlainObject(value) {
  return Object.prototype.toString.call(value) === '[object Object]';
}

// A rule returns nothing when the value is fine, or what is wrong with it.
const integer = (min, max) => (value) =>
  Number.isInteger(value) && value >= min && value <= max ? null : `must be a whole number from ${min} to ${max}`;
const number = (min, max) => (value) =>
  typeof value === 'number' && value >= min && value <= max ? null : `must be a number from ${min} to ${max}`;
const reportId = (value) =>
  typeof value === 'string' && /^[a-zA-Z0-9]{1,64}$/.test(value) ? null : 'must be a report ID';
const junctionName = (value) =>
  value === null || (typeof value === 'string' && value.length <= 100) ? null : 'must be text of at most 100 characters';
const vehicleCounts = (value) =>
  isPlainObject(value)
  && Object.keys(value).length === DIRECTIONS.length
  && DIRECTIONS.every((d) => Object.hasOwn(value, d) && integer(0, MAX_VEHICLES)(value[d]) === null)
    ? null
    : `must hold a whole number from 0 to ${MAX_VEHICLES} for North, South, East and West`;

const TIMING = {
  green_budget: { rule: integer(40, 600) },
  yellow_seconds: { rule: integer(1, 10) },
  all_red_seconds: { rule: integer(0, 10) },
};
const PLAN = { counts: { rule: vehicleCounts, required: true }, junction_name: { rule: junctionName }, ...TIMING };
const REPORT = { report_id: { rule: reportId, required: true } };

const OPERATIONS = Object.freeze({
  'get-health': { action: 'health', input: {} },
  'get-copyright': { action: 'copyright', input: {} },
  'get-directions': { action: 'directions', input: {} },
  'get-report': { action: 'get-report', input: REPORT },
  'simulate': { action: 'simulate', input: PLAN, timeoutMs: 60000 },
  'calculate-signal-plan': { action: 'calculate-signal-plan', input: PLAN },
  'update-report-cycle': { action: 'update-cycle', input: { ...REPORT, ...TIMING } },
  'update-report-counts': { action: 'update-counts', input: { ...REPORT, ...PLAN } },
});

// The lights of the VIT campus simulation. Only an app:// route, so the preload does not offer it.
// The Python part checks every junction.
const VIT_CONTROL = Object.freeze({
  action: 'vit-control',
  input: {
    junctions: {
      rule: (value) => (Array.isArray(value) && value.length >= 1 && value.length <= 64 && value.every(isPlainObject)
        ? null : 'must be a list of 1 to 64 junctions'),
      required: true,
    },
    session: { rule: (value) => (typeof value === 'string' && /^[\w-]{1,40}$/.test(value) ? null : 'must be a session name') },
  },
  timeoutMs: 5000,
});

// The counting areas of the real cameras, also only app:// routes
const CAMERA_ZONES = Object.freeze({ action: 'camera-zones', input: {} });
const coordinate = number(0, 1);
const SAVE_CAMERA_ZONE = Object.freeze({
  action: 'save-camera-zone',
  input: {
    direction: { rule: (value) => (DIRECTIONS.includes(value) ? null : 'must be a direction'), required: true },
    points: {
      rule: (value) => (value === null || (Array.isArray(value) && value.length >= 3 && value.length <= 32
        && value.every((p) => Array.isArray(p) && p.length === 2 && p.every((n) => coordinate(n) === null)))
        ? null : 'must be 3 to 32 points inside the picture'),
      required: true,
    },
  },
});

// Settings that come with an upload. The file itself is handled by safe-files.cjs.
const UPLOAD_SETTINGS = { junction_name: { rule: junctionName }, ...TIMING };
const MULTI_VIDEO_SETTINGS = { ...UPLOAD_SETTINGS, sample_fps: { rule: number(0.5, 10) } };

/** Returns a clean copy of the input, or throws a ContractError. Unknown fields are refused. */
function checkInput(schema, input) {
  const data = input === undefined ? {} : input;
  if (!isPlainObject(data)) throw new ContractError('Invalid request: an object is required.');
  if (Object.keys(data).some((key) => !Object.hasOwn(schema, key))) {
    throw new ContractError('Invalid request: unknown field.');
  }
  const clean = {};
  for (const [key, { rule, required }] of Object.entries(schema)) {
    if (!Object.hasOwn(data, key) || data[key] === undefined) {
      if (required) throw new ContractError(`Invalid request: '${key}' is missing.`);
      continue;
    }
    const problem = rule(data[key]);
    if (problem) throw new ContractError(`Invalid request: '${key}' ${problem}.`);
    clean[key] = isPlainObject(data[key]) ? { ...data[key] } : data[key];
  }
  return clean;
}

/** Reads upload settings from form fields, which are always text, and checks them. */
function checkFormSettings(schema, formData, defaults) {
  const data = { ...defaults };
  for (const key of Object.keys(schema)) {
    const value = formData.get(key);
    if (value === null || value === '') continue;
    if (typeof value !== 'string') throw new ContractError(`Invalid request: '${key}' must be text.`);
    data[key] = key === 'junction_name' ? value.trim() || null : Number(value);
  }
  return checkInput(schema, data);
}

module.exports = {
  CHANNEL_PREFIX,
  MAX_JSON_BYTES,
  OPERATIONS,
  VIT_CONTROL,
  CAMERA_ZONES,
  SAVE_CAMERA_ZONE,
  UPLOAD_SETTINGS,
  MULTI_VIDEO_SETTINGS,
  ContractError,
  checkInput,
  checkFormSettings,
};
