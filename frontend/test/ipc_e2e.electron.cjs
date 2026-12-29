/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// UF-02 in the real Electron. Starts the real main.cjs with a separate profile and a foreign page on the
// simulator's port, then attacks the app from that page. Run in the frontend folder, with the simulator closed:
//   npx electron test/ipc_e2e.electron.cjs
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { app, BrowserWindow, dialog, shell } = require('electron');
const childProcess = require('child_process');

process.env.OTHER_PROGRAM_PASSWORD = 'secret'; // must not reach the Python part (UF-24)
const workers = [];
const workerSettings = [];
const spawn = childProcess.spawn;
childProcess.spawn = (...args) => { const child = spawn(...args); workers.push(child); workerSettings.push(args[2].env); return child; };

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'uf02-profile-'));
const getPath = app.getPath.bind(app);
app.getPath = (name) => (name === 'appData' ? profile : getPath(name));
const opened = [];
shell.openExternal = async (url) => { opened.push(url); };
dialog.showMessageBox = async () => ({ response: 1 });
dialog.showErrorBox = () => {};
BrowserWindow.prototype.show = () => {}; // keep the test windows out of the user's way
BrowserWindow.prototype.focus = () => {};

let failed = 0;
function check(name, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (!ok) failed += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : ` - got ${JSON.stringify(actual)}`}`);
}
const fetchFrom = (frame, address, options = {}) => frame.executeJavaScript(
  `fetch('app://urbanflow${address}', ${JSON.stringify(options)}).then((r) => r.status).catch(() => 'blocked')`);
const addFrame = (frame, attributes, limit = 1500) => frame.executeJavaScript(`new Promise((done) => {
  const f = Object.assign(document.createElement('iframe'), ${JSON.stringify(attributes)});
  f.onload = () => done('loaded'); setTimeout(() => done('timeout'), ${limit}); document.body.append(f); })`);

async function attack(window) {
  const page = window.webContents.mainFrame;
  const counts = { North: 1, South: 2, East: 3, West: 4 };

  check('the page has no Node.js', await page.executeJavaScript('[typeof require, typeof process, typeof module]'),
    ['undefined', 'undefined', 'undefined']);
  check('the page has no generic call', await page.executeJavaScript('typeof urbanflow.invokeWorker'), 'undefined');
  check('named operation works', await page.executeJavaScript('urbanflow.getHealth().then((h) => h.status)'), 'ok');
  check('bad arguments are refused', await page.executeJavaScript(
    `urbanflow.getReport('../../.env').catch((e) => e.message)`), "Invalid request: 'report_id' must be a report ID.");
  check('the page can use its API', await fetchFrom(page, '/api/health'), 200);
  check('unknown API address', await fetchFrom(page, '/api/files'), 404);
  check('path in the API input', await fetchFrom(page, '/api/simulate',
    { method: 'POST', body: JSON.stringify({ counts, file_path: 'C:/Windows/win.ini' }) }), 400);
  check('encoded path traversal', await fetchFrom(page, '/uploads/..%252f..%252fsecret.jpg'), 404);

  // The VIT campus simulation runs in the app, and stays in its frame
  await page.executeJavaScript(`document.querySelector('#vit-live').scrollIntoView()`);
  const campusState = () => page.executeJavaScript(`document.querySelector('.vit-status').innerText`);
  for (let i = 0; i < 80 && /Loading/.test(await campusState()); i += 1) await new Promise((done) => { setTimeout(done, 500); });
  check('the campus simulation starts', /^Measuring|^Lights run/.test(await campusState()), true);
  const campus = page.frames.find((f) => f.url.startsWith('app://urbanflow/vit-sim/'));
  check('the campus has no origin of its own', await campus.executeJavaScript('[self.origin, typeof urbanflow]'), ['null', 'undefined']);
  check('the campus reads its files only', [await fetchFrom(campus, '/vit-sim/campus_mask.bin'), await fetchFrom(campus, '/robots.txt'),
    await fetchFrom(campus, '/api/health')], [200, 'blocked', 'blocked']);
  check('no other files of the campus folder', [await fetchFrom(page, '/vit-sim/start.bat'), await fetchFrom(page, '/vit-sim/..%2fbackend%2fmain.py')], [404, 404]);
  const junction = { id: 'J1', name: 'Gate', current: 0, elapsed: 30, approaches: [0, 180].map((from_deg) => (
    { from_deg, vehicles: 3, stopped: 2, wait_seconds: 9, emergency: false })) };
  const control = (junctions) => fetchFrom(page, '/api/vit/control', { method: 'POST', body: JSON.stringify({ junctions }) });
  check('lights of the campus are decided', await control([junction]), 200);
  check('wrong campus data is refused', [await control([]), await control([{ ...junction, id: 'x' }])], [400, 400]);
  check('the proof report can be shown', [await fetchFrom(page, '/vit-sim/proof.json'), await fetchFrom(page, '/vit-sim/proof-report.html'),
    await page.executeJavaScript(`Boolean(document.querySelector('.vit-proof table'))`)], [200, 200, true]);

  // Camera checks, counts and areas of the demo
  const picture = (address, fields) => page.executeJavaScript(`(async () => {
    const c = Object.assign(document.createElement('canvas'), { width: 320, height: 240 }); const g = c.getContext('2d');
    for (let i = 0; i < 400; i += 1) { g.fillStyle = 'hsl(' + i * 47 + ' 80% 50%)'; g.fillRect(i * 37 % 320, i * 53 % 240, 12, 9); }
    const form = new FormData(); Object.entries(${JSON.stringify(fields)}).forEach(([k, v]) => form.append(k, v));
    form.append('file', await new Promise((done) => c.toBlob(done, 'image/jpeg')), 'camera.jpg');
    const r = await fetch('app://urbanflow${address}', { method: 'POST', body: form }); return [r.status, Object.keys(await r.json()).sort().join()]; })()`);
  check('a camera is checked', await picture('/api/vit/camera-check', { session: 'e2e', camera: 'J1:0', frame_time: 1.5 }),
    [200, 'bright,camera,checks,contrast,fault,last_check,problem,seconds,sharpness,status']);
  check('a wrong camera is refused', (await picture('/api/vit/camera-check', { session: 'e2e', camera: '../x' }))[0], 400);
  check('a picture is counted', await picture('/api/vit/camera-count', { zone: '[[0,0],[1,0],[1,1]]' }),
    [200, 'bright,contrast,count,counted_boxes,ignored,ignored_boxes,sharpness,status']);
  check('a wrong area is refused', (await picture('/api/vit/camera-count', { zone: '[[0,0]]' }))[0], 400);
  const save = (direction, points) => fetchFrom(page, `/api/camera-zones/${direction}`, { method: 'PUT', body: JSON.stringify({ points }) });
  check('camera areas', [await fetchFrom(page, '/api/camera-zones'), await save('Up', null), await save('North', [[0, 0], [9, 9], [1, 1]])], [200, 400, 400]);

  await page.executeJavaScript(`location.href = 'app://urbanflow/vit-sim/index.html'`).catch(() => {});
  await new Promise((done) => { setTimeout(done, 500); });
  check('the campus never replaces the app', await page.executeJavaScript('[self.origin, location.pathname]'), ['app://urbanflow', '/']);

  check('the page can load its files', await fetchFrom(page, '/robots.txt'), 200); // from here UF-15
  check('a missing file is not the start page', await fetchFrom(page, '/assets/missing.js'), 404);
  check('a hidden file is not the start page', await fetchFrom(page, '/.env'), 404);
  check('files are read only', await fetchFrom(page, '/robots.txt', { method: 'DELETE' }), 405);
  check('another host is refused', await page.executeJavaScript(
    `fetch('app://evil/robots.txt').then((r) => r.status).catch(() => 'blocked')`), 'blocked');

  check('the simulator can be shown', await addFrame(page, { src: 'http://127.0.0.1:8765/' }, 20000), 'loaded');
  const foreign = page.framesInSubtree.find((f) => f.url.startsWith('http://127.0.0.1:8765'));
  check('foreign page has no bridge', await foreign.executeJavaScript('typeof window.urbanflow'), 'undefined');
  check('foreign page cannot read', await fetchFrom(foreign, '/api/health'), 'blocked');
  check('foreign page cannot write', await fetchFrom(foreign, '/api/simulate',
    { method: 'POST', mode: 'no-cors', body: JSON.stringify({ counts }) }), 'blocked');
  await addFrame(foreign, { src: 'app://urbanflow/' });
  await addFrame(foreign, { src: 'app://urbanflow/vit-sim/index.html' });
  await addFrame(foreign, { src: 'app://urbanflow/vit-sim/index.html', sandbox: 'allow-scripts' });
  check('foreign page cannot embed the app', foreign.framesInSubtree.filter((f) => f.url.startsWith('app:')).length, 0);

  await foreign.executeJavaScript(`top.location = 'https://evil.example/'`, true).catch(() => {});
  await page.executeJavaScript(`location.href = 'https://evil.example/'`).catch(() => {});
  await page.executeJavaScript(`location.href = 'file:///C:/Windows/win.ini'`).catch(() => {});
  await page.executeJavaScript(`void window.open('https://evil.example/')`).catch(() => {});
  await new Promise((done) => { setTimeout(done, 500); });
  check('the window stays in the app', window.webContents.getURL(), 'app://urbanflow/');
  check('no new windows', BrowserWindow.getAllWindows().length, 1);
  check('unknown sites are not opened without a yes', opened, []);

  check('the Python part gets no foreign settings', [workerSettings.length, 'OTHER_PROGRAM_PASSWORD' in workerSettings[0],
    Object.keys(workerSettings[0]).some((name) => /^path$/i.test(name))], [1, false, true]);

  // UF-24: the Python part crashes three times and once more
  const health = () => page.executeJavaScript(`urbanflow.getHealth().then((h) => h.status, (e) => e.message)`);
  const crash = () => new Promise((done) => { workers.at(-1).once('exit', () => setTimeout(done, 100)); workers.at(-1).kill(); });
  for (let i = 1; i <= 3; i += 1) {
    await crash();
    check(`works again after crash ${i}`, [await health(), workers.length], ['ok', i + 1]);
  }
  await crash();
  const asked = Date.now();
  check('does not restart for ever', [(await health()) === 'ok', workers.length], [false, 4]);
  check('says so at once', Date.now() - asked < 5000, true);

  const other = new BrowserWindow({
    show: false,
    webPreferences: { preload: path.join(__dirname, '..', 'electron', 'preload.cjs'), sandbox: true, contextIsolation: true },
  });
  await other.loadURL('data:text/html,other');
  check('another window is refused', await other.webContents.executeJavaScript(
    'urbanflow.getHealth().catch((e) => e.message)'), 'Forbidden.');
  check('another window cannot open the app', await other.loadURL('app://urbanflow/').then(() => 'opened', () => 'blocked'), 'blocked');
}

function finish(error) {
  if (error) { failed += 1; console.log('FAIL ', error); }
  console.log(failed ? `${failed} FAILED` : 'ALL PASSED');
  app.exit(failed ? 1 : 0);
}

setTimeout(() => finish('timed out'), 150000);
const server = http.createServer((req, res) => res.setHeader('content-type', 'text/html').end('<p>foreign page</p>'));
server.on('error', () => finish('Port 8765 is in use. Close the simulator first.'));
server.listen(8765, '127.0.0.1', () => {
  require('../electron/main.cjs');
  const wait = setInterval(() => {
    const window = BrowserWindow.getAllWindows().find((w) => w.webContents.getURL() === 'app://urbanflow/');
    if (!window || window.webContents.isLoading() || BrowserWindow.getAllWindows().length > 1) return;
    clearInterval(wait);
    attack(window).then(() => finish(), finish);
  }, 200);
});
