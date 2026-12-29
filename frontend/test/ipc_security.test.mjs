/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// Regression tests for UF-02 (generic IPC and arbitrary file access). Run: node --test test/ipc_security.test.mjs
// The matching test in a real Electron window is ipc_e2e.electron.cjs.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import Module, { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const ELECTRON_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'electron');
const read = (name) => fs.readFileSync(path.join(ELECTRON_DIR, name), 'utf-8');

// --- Load the real main process and preload with a stand-in for Electron ---
const mainChannels = new Map();
const listeners = [];
const exposed = {};
const sent = [];
let preloadAnswer = { ok: true, result: 'fine' };
const electron = {
  app: {
    requestSingleInstanceLock: () => true, on() {}, quit() {}, setAppUserModelId() {}, setAboutPanelOptions() {},
    whenReady: () => new Promise(() => {}),
  },
  protocol: { registerSchemesAsPrivileged() {}, handle() {} },
  ipcMain: { handle: (channel, fn) => mainChannels.set(channel, fn), on: (channel) => listeners.push(channel) },
  contextBridge: { exposeInMainWorld: (name, api) => { exposed[name] = api; } },
  ipcRenderer: { invoke: async (...args) => { sent.push(args); return preloadAnswer; } },
};
const originalLoad = Module._load;
Module._load = function load(request, ...rest) {
  return request === 'electron' ? electron : originalLoad.call(this, request, ...rest);
};
const main = require(path.join(ELECTRON_DIR, 'main.cjs'));
require(path.join(ELECTRON_DIR, 'preload.cjs'));
const contract = require(path.join(ELECTRON_DIR, 'ipc-contract.cjs'));
const guard = require(path.join(ELECTRON_DIR, 'ipc-guard.cjs'));
const files = require(path.join(ELECTRON_DIR, 'safe-files.cjs'));

const CHANNELS = Object.keys(contract.OPERATIONS).map((name) => contract.CHANNEL_PREFIX + name);
const COUNTS = { North: 1, South: 2, East: 3, West: 4 };
const quiet = () => {};

// --- A main window, and calls to it from different senders ---
const topFrame = { url: 'app://urbanflow/', origin: 'app://urbanflow', parent: null };
const contents = { id: 7, mainFrame: topFrame };
const mainWindow = { isDestroyed: () => false, webContents: contents };
const trusted = { sender: contents, senderFrame: topFrame };
const engineCalls = [];
let engine = async () => 'engine result';
const handlers = new Map();
guard.registerOperations({
  ipcMain: { handle: (channel, fn) => handlers.set(channel, fn) },
  getMainWindow: () => mainWindow,
  run: (operation, input) => { engineCalls.push([operation.action, input]); return engine(operation, input); },
  safeMessage: main.sanitizeErrorMessage,
  log: quiet,
});
const call = (name, input, event = trusted) => handlers.get(`urbanflow:${name}`)(event, input);

async function refused(promise, pattern = /./) {
  const before = engineCalls.length;
  const answer = await promise;
  assert.equal(answer.ok, false);
  assert.match(answer.error, pattern);
  assert.equal(engineCalls.length, before, 'the engine must not be reached');
}

// --- Folders for the file tests ---
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'uf02-'));
const base = path.join(temp, 'uploads');
const outside = path.join(temp, 'outside');
fs.mkdirSync(path.join(base, 'sub'), { recursive: true });
fs.mkdirSync(outside);
const JPG = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(64, 1)]);
for (const file of [path.join(base, 'ok.jpg'), path.join(base, 'sub', 'in.jpg'), path.join(outside, 'secret.jpg')]) {
  fs.writeFileSync(file, JPG);
}
after(() => fs.rmSync(temp, { recursive: true, force: true }));
const EXTS = new Set(['.jpg', '.png']);
const readFile = (requested) => files.readApprovedFile(base, requested, EXTS);
const upload = (name, bytes = JPG) => new File([bytes], name);
const stage = (file, options = {}) => files.stageUpload(base, file, { extensions: EXTS, maxBytes: 1024 * 1024, log: quiet, ...options });

// --- Channels ---
test('main registers exactly the approved channels, and no listeners', () => {
  assert.deepEqual([...mainChannels.keys()].sort(), [...CHANNELS].sort());
  assert.deepEqual(listeners, []);
});

test('the generic channel is gone and unknown channels do not exist', () => {
  for (const channel of ['worker-request', 'get-api-token', 'fs:read', 'urbanflow:cancel', 'urbanflow:analyse-image']) {
    assert.equal(mainChannels.has(channel), false, channel);
  }
});

test('ipcMain is used in one place only, always through the contract', () => {
  for (const name of fs.readdirSync(ELECTRON_DIR).filter((f) => f.endsWith('.cjs'))) {
    const uses = read(name).match(/ipcMain\s*\.\s*\w+\(/g) || [];
    assert.deepEqual(uses, name === 'ipc-guard.cjs' ? ['ipcMain.handle('] : [], name);
  }
});

test('no renderer operation is administrative or takes a path', () => {
  for (const [name, operation] of Object.entries(contract.OPERATIONS)) {
    assert.doesNotMatch(operation.action, /cancel|analyse/, name);
    assert.doesNotMatch(Object.keys(operation.input).join(' '), /path|file|dir|url|video/, name);
  }
});

test('preload exposes only named functions with approved channels', async () => {
  assert.deepEqual(Object.keys(exposed), ['urbanflow']);
  const api = exposed.urbanflow;
  assert.deepEqual(Object.keys(api).sort(), ['calculateSignalPlan', 'getCopyright', 'getDirections', 'getHealth',
    'getReport', 'isDesktop', 'platform', 'simulate', 'updateReportCounts', 'updateReportCycle']);
  sent.length = 0;
  for (const value of Object.values(api)) if (typeof value === 'function') await value('abc', { channel: 'x' });
  assert.deepEqual(sent.map(([channel]) => channel).sort(), [...CHANNELS].sort());
});

test('preload turns a refusal into a plain error', async () => {
  preloadAnswer = { ok: false, error: 'Forbidden.' };
  await assert.rejects(exposed.urbanflow.getHealth(), { message: 'Forbidden.' });
  preloadAnswer = { ok: true, result: 'fine' };
});

// --- Valid operations ---
const VALID = {
  'get-health': undefined,
  'get-copyright': undefined,
  'get-directions': {},
  'get-report': { report_id: 'abc123' },
  'simulate': { counts: COUNTS, junction_name: 'Gate 1', green_budget: 120, yellow_seconds: 3, all_red_seconds: 0 },
  'calculate-signal-plan': { counts: COUNTS },
  'update-report-cycle': { report_id: 'abc123', green_budget: 200 },
  'update-report-counts': { report_id: 'abc123', counts: COUNTS },
};
test('every approved operation has a valid example here', () => {
  assert.deepEqual(Object.keys(VALID).sort(), Object.keys(contract.OPERATIONS).sort());
});
for (const [name, input] of Object.entries(VALID)) {
  test(`valid operation: ${name}`, async () => {
    assert.deepEqual(await call(name, input), { ok: true, result: 'engine result' });
    assert.deepEqual(engineCalls.at(-1), [contract.OPERATIONS[name].action, input || {}]);
  });
}

// --- Invalid arguments ---
const BAD_INPUT = [
  ['simulate', undefined], ['simulate', null], ['simulate', 'text'], ['simulate', []], ['simulate', {}],
  ['simulate', { counts: { ...COUNTS, North: -1 } }], ['simulate', { counts: { ...COUNTS, North: 1.5 } }],
  ['simulate', { counts: { ...COUNTS, North: '1' } }], ['simulate', { counts: { ...COUNTS, North: 10001 } }],
  ['simulate', { counts: { ...COUNTS, North: true } }], ['simulate', { counts: { North: 1 } }],
  ['simulate', { counts: { ...COUNTS, Up: 1 } }], ['simulate', { counts: COUNTS, green_budget: 39 }],
  ['simulate', { counts: COUNTS, green_budget: NaN }], ['simulate', { counts: COUNTS, yellow_seconds: 11 }],
  ['simulate', { counts: COUNTS, junction_name: 'x'.repeat(101) }], ['simulate', { counts: COUNTS, junction_name: {} }],
  ['simulate', { counts: COUNTS, file_path: 'C:/Windows/win.ini' }],
  ['simulate', JSON.parse('{"counts":{"North":1,"South":2,"East":3,"West":4},"__proto__":{"admin":true}}')],
  ['get-health', { scope: 'admin' }], ['get-report', {}], ['get-report', { report_id: 12 }],
  ['get-report', { report_id: '../../.env' }], ['get-report', { report_id: '..%2f..%2f.env' }],
  ['get-report', { report_id: 'a'.repeat(65) }], ['get-report', { report_id: 'abc\n' }],
  ['update-report-cycle', { green_budget: 120 }], ['update-report-counts', { report_id: 'abc' }],
];
BAD_INPUT.forEach(([name, input], i) => {
  test(`invalid argument ${i + 1}: ${name}`, () => refused(call(name, input), /^Invalid request/));
});
test('extra arguments are refused', () => refused(handlers.get('urbanflow:get-health')(trusted, {}, 'more'), /too many/));

// --- Senders ---
const frame = (over) => ({ sender: contents, senderFrame: { ...topFrame, ...over } });
const BAD_SENDERS = {
  'unknown sender': { sender: contents, senderFrame: null },
  'another window': { sender: { id: 8 }, senderFrame: topFrame },
  'a frame inside the page': frame({ parent: topFrame }),
  'the simulator': frame({ url: 'http://127.0.0.1:8765/', parent: topFrame }),
  'a foreign site': frame({ url: 'https://evil.example/' }),
  'a look-alike host': frame({ url: 'app://urbanflow.evil/' }),
  'a host with a port': frame({ url: 'app://urbanflow:99/' }),
  'a host with a user name': frame({ url: 'app://urbanflow@evil/' }),
  'a file page': frame({ url: 'file:///C:/app/index.html' }),
  'an empty page': frame({ url: 'about:blank' }),
};
for (const [who, event] of Object.entries(BAD_SENDERS)) {
  test(`refused sender: ${who}`, () => refused(call('get-health', undefined, event), /^Forbidden\.$/));
}
test('refused when the main window is gone', () => {
  assert.equal(guard.isTrustedSender(trusted, null), false);
  assert.equal(guard.isTrustedSender(trusted, { isDestroyed: () => true, webContents: contents }), false);
});

// --- app:// requests ---
let gate;
let gateWindow = mainWindow;
guard.guardAppRequests({ webRequest: { onBeforeRequest: (filter, fn) => { gate = fn; } } }, () => gateWindow, quiet);
const allowed = (over = {}) => {
  let answer;
  gate({ url: 'app://urbanflow/api/health', webContentsId: 7, resourceType: 'xhr', frame: topFrame, ...over }, (a) => { answer = a; });
  return answer.cancel === false;
};
test('app:// requests of the page itself are allowed', () => {
  assert.equal(allowed(), true);
  assert.equal(allowed({ url: 'app://urbanflow/', resourceType: 'mainFrame', frame: null }), true);
});
const BAD_REQUESTS = {
  'simulator frame': { frame: { origin: 'http://127.0.0.1:8765', parent: topFrame } },
  'nested copy of the app': { frame: { ...topFrame, parent: topFrame } },
  'sandboxed frame': { frame: { origin: 'null', parent: topFrame } },
  'app page inside a frame': { url: 'app://urbanflow/', resourceType: 'subFrame', frame: { origin: 'http://127.0.0.1:8765', parent: topFrame } },
  'unknown frame': { frame: null },
  'another window': { webContentsId: 8 },
  'no window (worker)': { webContentsId: undefined, frame: undefined },
  'foreign page in the top frame': { frame: { origin: 'https://evil.example', parent: null } },
  'opening an API address as a page': { resourceType: 'mainFrame' },
  'another app host': { url: 'app://evil/', resourceType: 'mainFrame' },
};
for (const [who, over] of Object.entries(BAD_REQUESTS)) {
  test(`blocked app:// request: ${who}`, () => assert.equal(allowed(over), false));
}
test('app:// requests are blocked when the check itself fails', () => {
  gateWindow = { isDestroyed() { throw new Error('boom'); } };
  assert.equal(allowed(), false);
  gateWindow = mainWindow;
});

// --- Navigation ---
test('the campus simulation reads its own files and nothing else', () => {
  const top = { parent: null, origin: guard.APP_ORIGIN, url: 'app://urbanflow/' };
  const contents = { id: 1, mainFrame: top };
  const window = { isDestroyed: () => false, webContents: contents };
  const campus = { parent: top, origin: 'null' };
  const ask = (url, more = {}) => guard.isTrustedRequest(
    { webContentsId: 1, url: `app://urbanflow${url}`, method: 'GET', resourceType: 'xhr', frame: campus, ...more }, window);
  assert.equal(ask('/vit-sim/campus_mask.bin'), true);
  for (const url of ['/', '/api/health', '/uploads/a.jpg', '/robots.txt', '/vit-sim', '/vit-sim/../api/health']) assert.equal(ask(url), false, url);
  const file = '/vit-sim/index.html';
  assert.equal(ask(file, { method: 'POST' }), false);
  assert.equal(ask(file, { resourceType: 'mainFrame', frame: top }), false);
  assert.equal(ask(file, { webContentsId: 2 }), false);
  assert.equal(ask(file, { frame: { parent: top, origin: 'http://127.0.0.1:8765' } }), false);
  assert.equal(ask(file, { frame: { parent: campus, origin: 'null' } }), false);
  assert.equal(ask(file, { frame: { parent: { parent: null, origin: 'https://evil.example' }, origin: 'null' } }), false);
});

test('only the local simulators may be shown in a frame', () => {
  assert.equal(guard.isAllowedFrame('app://urbanflow/vit-sim/index.html?urbanflow=1'), true);
  assert.equal(guard.isAllowedFrame('http://127.0.0.1:8765/#login=x'), true);
  for (const url of ['app://urbanflow/', 'app://urbanflow/vit-sim/start.html', 'app://evil/vit-sim/index.html', 'https://evil.example/', 'http://127.0.0.1:8765.evil.example/',
    'http://127.0.0.1:8000/', 'http://localhost:8765/', 'file:///C:/x.html', 'data:text/html,x', 'javascript:1', '']) {
    assert.equal(guard.isAllowedFrame(url), false, url);
  }
});
test('windows keep the safe settings, and the rules come before the first window', () => {
  const source = read('main.cjs');
  assert.doesNotMatch(source, /nodeIntegration\w*: true|contextIsolation: false|sandbox: false|webSecurity: false|webviewTag: true/);
  assert.equal(source.match(/contextIsolation: true/g).length, source.match(/new BrowserWindow\(/g).length);
  const ready = source.slice(source.indexOf('app.whenReady()'));
  for (const rule of ['guardAppRequests(', "app.on('web-contents-created'"]) {
    assert.ok(ready.indexOf(rule) > 0 && ready.indexOf(rule) < ready.indexOf('createSplash()'), rule);
  }
});

// --- Reading files ---
test('approved files can be read', () => {
  assert.deepEqual(readFile('/ok.jpg').data, JPG);
  assert.deepEqual(readFile('/sub/in.jpg').data, JPG);
});
const secretPath = path.join(outside, 'secret.jpg');
const TRAVERSAL = ['/../outside/secret.jpg', '/sub/../../outside/secret.jpg', '/..%2foutside%2fsecret.jpg',
  '/%2e%2e/outside/secret.jpg', '/..%252foutside%252fsecret.jpg', '/%25252e%25252e/outside/secret.jpg',
  '/..%5coutside%5csecret.jpg', '/..\\outside\\secret.jpg', '/%c0%ae%c0%ae/outside/secret.jpg',
  secretPath, `/${secretPath}`, `/${secretPath.replaceAll('\\', '/')}`, '//server/share/secret.jpg',
  '/ok.jpg%00.png', '/ok.jpg:stream.jpg', '/NUL.jpg', '/con.png', '/sub', '/', '', '/missing.jpg', null, undefined, 5, {}];
TRAVERSAL.forEach((requested, i) => {
  test(`refused path ${i + 1}: ${String(requested).replace(temp, '<temp>')}`, () => assert.equal(readFile(requested), null));
});
test('a path that stays encoded after many rounds is refused', () => {
  let name = '/ok.jp%67';
  for (let i = 0; i < 7; i++) name = name.replaceAll('%', '%25');
  assert.equal(readFile(name), null);
});
test('a junction or folder link out of the approved folder is refused', () => {
  fs.symlinkSync(outside, path.join(base, 'link'), 'junction');
  assert.ok(fs.existsSync(path.join(base, 'link', 'secret.jpg')), 'the link itself works');
  assert.equal(readFile('/link/secret.jpg'), null);
});
test('a file link out of the approved folder is refused', (t) => {
  try {
    fs.symlinkSync(secretPath, path.join(base, 'link.jpg'), 'file');
  } catch {
    t.skip('this Windows account may not create file links');
    return;
  }
  assert.equal(readFile('/link.jpg'), null);
});

// --- Writing files ---
test('uploads get a random name in the approved folder, whatever the page calls them', async () => {
  for (const name of ['photo.jpg', '../../evil.jpg', 'C:\\Windows\\evil.jpg', 'ok.jpg']) {
    const saved = await stage(upload(name));
    assert.equal(path.dirname(saved), base);
    assert.match(path.basename(saved), /^[0-9a-f-]{36}\.jpg$/);
    assert.deepEqual(fs.readFileSync(saved), JPG);
    files.removeFile(saved);
  }
  assert.equal(fs.existsSync(path.join(temp, 'evil.jpg')), false);
});
test('refused uploads leave nothing behind', async () => {
  const before = fs.readdirSync(base);
  await assert.rejects(stage(upload('evil.exe')), { status: 400 });
  await assert.rejects(stage(upload('evil.jpg', Buffer.from('MZ this is a program'))), { status: 400 });
  await assert.rejects(stage(upload('empty.jpg', Buffer.alloc(0))), { status: 400 });
  await assert.rejects(stage(upload('big.jpg', Buffer.concat([JPG, Buffer.alloc(500)])), { maxBytes: 200 }), { status: 413 });
  // A file that lies about its size is stopped while it is written
  const liar = { size: 1, name: 'liar.jpg', stream: () => upload('x.jpg', Buffer.concat([JPG, Buffer.alloc(500)])).stream() };
  await assert.rejects(stage(liar, { maxBytes: 200 }), { status: 413 });
  assert.deepEqual(fs.readdirSync(base), before);
});
test('upload settings from the form are checked', () => {
  const form = new FormData();
  form.append('green_budget', '120');
  form.append('junction_name', '  Gate 1 ');
  assert.deepEqual(contract.checkFormSettings(contract.UPLOAD_SETTINGS, form, { yellow_seconds: 3 }),
    { yellow_seconds: 3, green_budget: 120, junction_name: 'Gate 1' });
  form.set('green_budget', 'abc');
  assert.throws(() => contract.checkFormSettings(contract.UPLOAD_SETTINGS, form, {}), contract.ContractError);
});

// --- Errors and the engine ---
test('errors never contain folders', async () => {
  const cases = ['Cannot open C:\\Users\\My Name\\Desktop\\a b\\x.jpg', "Cannot open 'D:/Data/My Files/x.jpg'",
    'Cannot open \\\\server\\share\\x.jpg', 'Cannot open C:\\Users\\Someone', 'Cannot open /home/someone/x.jpg'];
  for (const message of cases) {
    engine = async () => { throw new Error(message); };
    const answer = await call('get-health');
    assert.equal(answer.ok, false);
    assert.doesNotMatch(answer.error, /Users|My Name|Someone|Data|My Files|server|share|home|Desktop/, message);
  }
  engine = async () => 'engine result';
  assert.equal(main.sanitizeErrorMessage('See https://github.com/x/y'), 'See https://github.com/x/y');
});
test('main refuses actions the engine list does not know', async () => {
  for (const action of ['delete-all', 'constructor', '', undefined]) {
    await assert.rejects(main.sendIpcRequest(action, {}), { message: 'Unknown action.' });
  }
});
