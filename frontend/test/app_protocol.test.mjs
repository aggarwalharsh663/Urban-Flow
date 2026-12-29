/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// UF-15: requests to the real app:// handler of main.cjs, with real files. Only Electron itself is replaced.
// Run: node --test test/app_protocol.test.mjs   (who may ask at all is tested in ipc_security.test.mjs)
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import Module, { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const SOURCE = process.env.UF_ELECTRON_DIR || path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'electron');

// An installation in a temporary folder, so that no real file is touched
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'uf15-'));
const electronDir = path.join(root, 'frontend', 'electron');
const client = path.join(root, 'frontend', 'dist', 'client');
const uploads = path.join(root, 'backend', 'uploads');
const outside = path.join(root, 'private');
for (const dir of [electronDir, path.join(client, 'assets'), uploads, outside]) fs.mkdirSync(dir, { recursive: true });
for (const name of fs.readdirSync(SOURCE)) if (name.endsWith('.cjs')) fs.copyFileSync(path.join(SOURCE, name), path.join(electronDir, name));
const SECRET = 'SECRET-OF-THE-USER';
fs.writeFileSync(path.join(client, 'index.html'), '<!doctype html><title>PAGE</title>');
fs.writeFileSync(path.join(client, 'assets', 'app.js'), 'CODE');
fs.writeFileSync(path.join(client, 'notes.py'), SECRET);
fs.writeFileSync(path.join(client, '.env'), SECRET);
fs.writeFileSync(path.join(uploads, 'road.jpg'), 'PICTURE');
fs.writeFileSync(path.join(outside, 'secret.txt'), SECRET);
fs.writeFileSync(path.join(outside, 'secret.jpg'), SECRET);
fs.writeFileSync(path.join(root, 'backend', '.env'), SECRET);
after(() => fs.rmSync(root, { recursive: true, force: true }));

let handler;
let start;
const session = { setPermissionRequestHandler() {}, setPermissionCheckHandler() {}, webRequest: { onBeforeRequest() {}, onHeadersReceived() {} } };
class BrowserWindow {
  constructor() {
    const contents = { on() {}, setWindowOpenHandler() {} };
    Object.assign(this, { webContents: contents, on() {}, once() {}, loadURL: async () => {}, isDestroyed: () => true });
  }
}
const electron = {
  app: {
    requestSingleInstanceLock: () => true, on() {}, quit() {}, exit() {}, setAppUserModelId() {}, setAboutPanelOptions() {}, setPath() {},
    getPath: () => root, whenReady: () => ({ then: (fn) => { start = fn; } }),
  },
  protocol: { registerSchemesAsPrivileged() {}, handle: (scheme, fn) => { assert.equal(scheme, 'app'); handler = fn; } },
  ipcMain: { handle() {}, on() {} },
  session: { defaultSession: session },
  dialog: {}, shell: {}, net: {}, BrowserWindow,
};
const originalLoad = Module._load;
Module._load = function load(request, ...rest) {
  if (request === 'electron') return electron;
  if (request === 'child_process') return { spawn: () => { throw new Error('no engine in this test'); } };
  return originalLoad.call(this, request, ...rest);
};
console.log = () => {};
const realTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...args) => realTimeout(fn, ms, ...args).unref();
require(path.join(electronDir, 'main.cjs'));
start();

// Plain objects, because Request itself refuses some of these addresses. The handler must not rely on that.
const ask = (url, method = 'GET', headers = {}) => handler({ url, method, headers: new Headers(headers), body: null });
const get = (address, method, headers) => ask(`app://urbanflow${address}`, method, headers);

async function refused(answer, statuses) {
  const response = await answer;
  const text = await response.text();
  assert.ok(statuses.includes(response.status), `${response.status}: ${text.slice(0, 80)}`);
  assert.ok(!text.includes(SECRET) && !text.includes('PAGE') && !text.includes('CODE') && !text.includes('PICTURE'), text);
  assert.ok(!text.includes(root) && !/[A-Za-z]:\\|node:|at .*\(/.test(text), 'the answer shows internals');
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
}

// FM-1
test('only the scripts of the page itself may run', async () => {
  const code = 'let a = "\0";\r\nstart(a)';
  const page = path.join(client, 'index.html');
  const before = fs.readFileSync(page);
  fs.writeFileSync(page, `<!doctype html><script type="module" src="/assets/app.js"></script><script>${code}</script>`);
  try {
    const rules = Object.fromEntries((await get('/')).headers.get('content-security-policy').split(';').map((r) => r.trim().split(/ (.*)/)));
    const read = code.replace('\0', '\uFFFD').replace('\r\n', '\n');
    assert.equal(rules['script-src'], `'self' app: 'sha256-${createHash('sha256').update(read).digest('base64')}'`);
    for (const name of ['object-src', 'base-uri', 'form-action', 'frame-ancestors']) assert.equal(rules[name], "'none'", name);
    assert.equal(rules['connect-src'], "'self' app:");
    assert.ok(!Object.values(rules).join(' ').includes('*'));
  } finally {
    fs.writeFileSync(page, before);
  }
  const file = await get('/assets/app.js');
  assert.match(file.headers.get('content-security-policy'), /script-src 'self' app:;/);
});

test('page, routes, scripts and uploads still work', async () => {
  for (const address of ['/', '', '/index.html', '/live', '/reports/abc123', '/?demo=1']) {
    const response = await get(address);
    assert.equal(response.status, 200, address);
    assert.match(await response.text(), /PAGE/);
    assert.match(response.headers.get('content-type'), /^text\/html/);
    assert.match(response.headers.get('content-security-policy'), /default-src 'self'/);
  }
  const script = await get('/assets/app.js');
  assert.equal(await script.text(), 'CODE');
  assert.match(script.headers.get('content-type'), /^text\/javascript/);
  const picture = await get('/uploads/road.jpg');
  assert.equal(await picture.text(), 'PICTURE');
  assert.equal(picture.headers.get('content-type'), 'image/jpeg');
  assert.match(picture.headers.get('content-security-policy'), /sandbox/);
  assert.equal(picture.headers.get('cache-control'), 'private, no-store'); // a picture of a street, not a file of the app (UF-20)
  assert.equal((await get('/assets/app.js', 'HEAD')).status, 200);
});

// UF-24
test('a video is never in memory as a whole', async () => {
  const video = path.join(uploads, 'road.mp4');
  const MB = 1024 * 1024;
  const content = Buffer.alloc(3 * MB + 5, 'video of a road ');
  fs.writeFileSync(video, content);
  const reads = [];
  const { readSync, readFileSync } = fs;
  fs.readSync = (fd, buffer, offset, length, ...rest) => { reads.push(length); return readSync(fd, buffer, offset, length, ...rest); };
  fs.readFileSync = (file, ...rest) => { if (typeof file === 'number') reads.push(Infinity); return readFileSync(file, ...rest); };
  const part = (range, method) => get('/uploads/road.mp4', method, { range });
  try {
    const whole = await get('/uploads/road.mp4');
    assert.equal(whole.status, 200);
    assert.deepEqual(reads, [], 'nothing is read before the page asks for it');
    assert.equal(whole.headers.get('content-length'), String(content.length));
    assert.ok(Buffer.from(await whole.arrayBuffer()).equals(content));
    for (const [range, start, end] of [['bytes=0-', 0, content.length], ['bytes=5-9', 5, 10], [`bytes=${3 * MB}-`, 3 * MB, content.length],
      ['bytes=-5', 3 * MB, content.length], ['bytes=0-99999999', 0, content.length]]) {
      const answer = await part(range);
      assert.equal(answer.status, 206, range);
      assert.equal(answer.headers.get('content-range'), `bytes ${start}-${end - 1}/${content.length}`);
      assert.equal(answer.headers.get('content-length'), String(end - start)); // Chromium's player refuses a shorter answer
      assert.equal(answer.headers.get('content-type'), 'video/mp4');
      assert.equal(answer.headers.get('cache-control'), 'private, no-store');
      assert.match(answer.headers.get('content-security-policy'), /sandbox/);
      assert.ok(Buffer.from(await answer.arrayBuffer()).equals(content.subarray(start, end)), range);
    }
    for (const range of [`bytes=${content.length}-`, 'bytes=-0']) {
      const answer = await part(range);
      assert.deepEqual([answer.status, answer.headers.get('content-range')], [416, `bytes */${content.length}`]);
    }
    for (const range of ['bytes=9-5', 'bytes=0-1,4-5', 'bytes=-', 'lines=0-5', 'bytes=x-']) {
      const answer = await part(range);
      assert.equal(answer.status, 200, range);
      await answer.body.cancel();
    }
    assert.equal(await (await part('bytes=0-', 'HEAD')).text(), '');
    assert.ok(Math.max(...reads) <= MB, `read ${Math.max(...reads)} bytes at once`);
    const stopped = (await get('/uploads/road.mp4')).body.getReader();
    await stopped.read();
    fs.rmSync(video); // no open file stops the clean-up, and a half video is an error, not a short one
    await assert.rejects(async () => { while (!(await stopped.read()).done); });
  } finally {
    Object.assign(fs, { readSync, readFileSync });
    fs.rmSync(video, { force: true });
  }
  await refused(get('/uploads/road.mp4', 'GET', { range: 'bytes=0-' }), [404]);
  await refused(get('/uploads/..%2f..%2fprivate%2fsecret.jpg', 'GET', { range: 'bytes=0-' }), [404]);
});

test('the engine gets only the settings it needs', () => {
  const { workerEnvironment } = require(path.join(electronDir, 'worker-env.cjs'));
  const kept = { Path: 'p', SystemRoot: 'C:/Windows', TEMP: 't', LOCALAPPDATA: 'l', URBANFLOW_VIDEO_IMGSZ: '640', URBAN_FLOW_DATA_DIR: 'd', YOLO_MODEL_PATH: 'm', TORCH_NUM_THREADS: '2' };
  const secrets = { GITHUB_TOKEN: 's', AWS_SECRET_ACCESS_KEY: 's', OPENAI_API_KEY: 's', MY_PASSWORD: 's', PYTHONSTARTUP: 's', PYTHONHOME: 's', NODE_OPTIONS: 's', NOT_URBANFLOW_KEY: 's' };
  assert.deepEqual(workerEnvironment({ ...kept, ...secrets }), kept);
});

test('a link inside an approved folder does not lead out of it', async () => {
  fs.symlinkSync(outside, path.join(uploads, 'link'), 'junction');
  fs.symlinkSync(outside, path.join(client, 'link'), 'junction');
  await refused(get('/uploads/link/secret.jpg'), [404]);
  await refused(get('/link/secret.txt'), [404]);
});

for (const address of ['/..%2f..%2f..%2fbackend%2f.env', '/%252e%252e/%252e%252e/%252e%252e/private/secret.txt', '/..%5c..%5c..%5cprivate%5csecret.txt',
  '/assets/..%2f..%2f..%2f..%2fprivate%2fsecret.txt', '/uploads/..%2f..%2fprivate%2fsecret.jpg', '/uploads/%2e%2e%2f.env', '/C:/Windows/win.ini',
  '/%5c%5cserver%5cshare%5cx.txt', '/assets/app.js%00.txt', '/assets/app.js:hidden.js', '/uploads/road.jpg::$DATA', '/%', '/%ff%fe']) {
  test(`refused path ${address}`, () => refused(get(address), [403, 404]));
}
for (const address of ['/.env', '/notes.py', '/assets/missing.js', '/assets/missing.css', '/missing.json', '/uploads/missing.jpg', '/uploads/', '/uploads/notes.txt']) {
  test(`not found instead of the start page: ${address}`, () => refused(get(address), [404]));
}
for (const method of ['POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'TRACE']) {
  test(`files cannot be asked for with ${method}`, async () => {
    for (const address of ['/', '/assets/app.js', '/uploads/road.jpg']) await refused(get(address, method), [405]);
  });
}
for (const url of ['app://evil/', 'app://urbanflow.evil.example/', 'app://urbanflow:99/', 'app://user:pw@urbanflow/', 'app://user@urbanflow/assets/app.js',
  'app:///index.html', 'app:urbanflow/index.html', 'file:///C:/Windows/win.ini', 'http://urbanflow/', 'https://urbanflow/assets/app.js', 'not a url', '']) {
  test(`refused address ${url || '(empty)'}`, () => refused(ask(url), [400, 403]));
}
