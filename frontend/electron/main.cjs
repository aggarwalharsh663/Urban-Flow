/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

const { app, BrowserWindow, protocol, shell, net, ipcMain, session, dialog } = require('electron');
const path = require('path');
const fs = require('fs');
const readline = require('readline');
const { spawn } = require('child_process');
const crypto = require('crypto');
const {
  TRUSTED_EXTERNAL_DOMAINS,
  isMatchingDomain,
  validateExternalUrl,
  openExternalUrl,
} = require('./url-utils.cjs');
const { writeChunkWithBackpressure } = require('./stream-utils.cjs');
const {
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
} = require('./ipc-contract.cjs');
const { APP_ORIGIN, VIT_SIM_PATH, isAllowedOrigin, isAllowedFrame, guardAppRequests, registerOperations } = require('./ipc-guard.cjs');
const {
  UploadError,
  resolveContainedPath,
  readApprovedFile,
  readApprovedMedia,
  verifyMagicBytes,
  stageUpload,
  removeFile,
} = require('./safe-files.cjs');
const { workerEnvironment } = require('./worker-env.cjs');

// Register custom scheme 'app' before ready
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'app',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true,
    },
  },
]);

const LOG_FILE = path.join(__dirname, 'electron.log');
const MAX_LOG_BYTES = 5 * 1024 * 1024;
let logBytes = null;
function log(...args) {
  const msg = `[${new Date().toISOString()}] ${args.join(' ')}`;
  try {
    // At most two files of 5 MB (UF-24)
    if (logBytes === null) logBytes = fs.existsSync(LOG_FILE) ? fs.statSync(LOG_FILE).size : 0;
    if (logBytes > MAX_LOG_BYTES) {
      fs.renameSync(LOG_FILE, LOG_FILE + '.old');
      logBytes = 0;
    }
    logBytes += Buffer.byteLength(msg) + 1;
    fs.appendFileSync(LOG_FILE, msg + '\n', 'utf-8');
  } catch (e) {}
  console.log(msg);
}

process.on('uncaughtException', (err) => {
  log('UNCAUGHT EXCEPTION:', err && err.stack ? err.stack : err);
});
process.on('unhandledRejection', (reason) => {
  log('UNHANDLED REJECTION:', reason && reason.stack ? reason.stack : reason);
});

let mainWindow = null;
let splashWindow = null;
let pythonProcess = null;
let isQuitting = false;

app.name = 'Urban Flow';
try {
  const userDataPath = path.join(app.getPath('appData'), 'Urban Flow');
  app.setPath('userData', userDataPath);
  app.setAppUserModelId('Urban Flow');
  app.setAboutPanelOptions({
    applicationName: 'Urban Flow',
    applicationVersion: '1.0.0',
    copyright: 'Copyright © 2026 Urban Flow. All rights reserved.',
    authors: ['Urban Flow <aggarwalharsh663@gmail.com>'],
    website: 'https://github.com/aggarwalharsh663/Urban-Flow',
  });
} catch (e) {}

const gotTheLock = app.requestSingleInstanceLock();
if (!gotTheLock) {
  log('Another instance is already running. Quitting duplicate instance immediately.');
  try { app.exit(0); } catch (e) {}
  process.exit(0);
} else {
  app.on('second-instance', () => {
    log('second-instance event received! Bringing mainWindow to front...');
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      if (!mainWindow.isVisible()) mainWindow.show();
      mainWindow.show();
      mainWindow.focus();
      try {
        mainWindow.setAlwaysOnTop(true);
        mainWindow.setAlwaysOnTop(false);
      } catch (e) {}
    } else if (splashWindow && !splashWindow.isDestroyed()) {
      if (splashWindow.isMinimized()) splashWindow.restore();
      splashWindow.show();
      splashWindow.focus();
    } else {
      log('second-instance: no active window found, re-creating mainWindow...');
      createWindow();
    }
  });
}

const FRONTEND_DIR = path.resolve(__dirname, '..');
const ROOT_DIR = path.resolve(FRONTEND_DIR, '..');
const BACKEND_DIR = path.join(ROOT_DIR, 'backend');
const UPLOAD_DIR = path.join(BACKEND_DIR, 'uploads');
const CLIENT_DIR = path.join(FRONTEND_DIR, 'dist', 'client');
const INDEX_HTML = path.join(CLIENT_DIR, 'index.html');
const VIT_SIM_DIR = path.join(FRONTEND_DIR, '..', 'vit_sim');
const VIT_SIM_EXTS = new Set(['.html', '.js', '.css', '.json', '.bin', '.jpg', '.png', '.woff2']);

if (!fs.existsSync(UPLOAD_DIR)) {
  fs.mkdirSync(UPLOAD_DIR, { recursive: true });
}

const candidatePythons = [
  path.join(BACKEND_DIR, 'python', 'python.exe'),
  path.join(BACKEND_DIR, 'python', 'pythonw.exe'),
  path.join(BACKEND_DIR, '.venv', 'Scripts', 'python.exe'),
  path.join(BACKEND_DIR, '.venv', 'python.exe'),
  path.join(BACKEND_DIR, 'python.exe'),
];
let PYTHON_EXE = candidatePythons.find((p) => fs.existsSync(p)) || 'python';
const WORKER_SCRIPT = path.join(BACKEND_DIR, 'ipc_worker.py');

const icoPath = path.join(FRONTEND_DIR, 'public', 'favicon.ico');
const pngPath = path.join(FRONTEND_DIR, 'public', 'urban-flow-dark.png');
const ICON_PATH = fs.existsSync(icoPath) ? icoPath : pngPath;

// --- Security Limits & AllowLists ---
const MAX_UPLOAD_SIZE = 100 * 1024 * 1024; // 100 MB prototype limit
const MAX_VIDEO_UPLOAD_SIZE = 150 * 1024 * 1024; // 150 MB per video of a directional upload
const MAX_CAMERA_PICTURE_SIZE = 8 * 1024 * 1024; // as in backend/services/vit_camera.py
const FORM_OVERHEAD = 1024 * 1024; // field names, boundaries and settings around the files
const IMAGE_EXTS = new Set(['.jpg', '.jpeg', '.png']);
const VIDEO_EXTS = new Set(['.mp4', '.avi']);
const MAX_PENDING_REQUESTS = 64;
const ALLOWED_UPLOAD_EXTS = new Set(['.jpg', '.jpeg', '.png', '.mp4', '.avi']);
const ALLOWED_CLIENT_EXTS = new Set([
  '.html', '.js', '.mjs', '.css', '.json',
  '.png', '.jpg', '.jpeg', '.svg', '.ico',
  '.woff', '.woff2', '.txt'
]);

// MIME types for safe asset serving
const mimeTypes = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.mp4': 'video/mp4',
  '.avi': 'video/x-msvideo',
  '.txt': 'text/plain; charset=utf-8',
};

// Security Headers
// `scripts`: hashes of the page's own inline scripts. No other inline script runs (FM-1).
const contentPolicy = (scripts = '') => (
  "default-src 'self' app:; " +
  `script-src 'self' app:${scripts}; ` +
  "style-src 'self' app: 'unsafe-inline' https://fonts.googleapis.com/css2; " +
  "img-src 'self' app: data: blob:; " +
  "media-src 'self' app: blob:; " +
  "font-src 'self' app: data: https://fonts.gstatic.com; " +
  "connect-src 'self' app:; " +
  "frame-src 'self' http://127.0.0.1:8765; " +
  "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none';"
);

function scriptHashes(html) {
  const inline = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)];
  // As the browser reads it: a zero character becomes U+FFFD, and every line ends with \n
  return inline.map(([, code]) =>
    ` 'sha256-${crypto.createHash('sha256').update(code.replace(/\0/g, '\uFFFD').replace(/\r\n?/g, '\n')).digest('base64')}'`).join('');
}

const pagePolicy = (html) => contentPolicy(scriptHashes(html));

// The same rules as _build_vit_sim_csp in backend/main.py. The sandbox keeps the simulation away from the app around it.
const vitSimPolicy = (html) => (
  "default-src 'self'; " +
  `script-src 'self'${scriptHashes(html)}; ` +
  "style-src 'self' 'unsafe-inline'; " +
  "font-src 'self'; " +
  "img-src 'self' data: blob: https://mt1.google.com/vt/ https://tile.openstreetmap.org " +
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/; " +
  "media-src 'self' blob:; connect-src 'self' blob: data:; frame-src 'none'; " +
  `object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors ${APP_ORIGIN}; ` +
  "sandbox allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox"
);

/** A file of the VIT campus simulation, or 404. */
function vitSimResponse(pathname) {
  const file = readApprovedFile(VIT_SIM_DIR, pathname.substring(VIT_SIM_PATH.length - 1), VIT_SIM_EXTS);
  if (!file) return new Response('Not Found', { status: 404, headers: applySecurityHeaders({ 'content-type': 'text/plain' }) });
  const headers = applySecurityHeaders({
    'content-type': mimeTypes[file.ext] || 'application/octet-stream',
    'cache-control': 'no-cache',
    // The sandboxed page counts as a foreign page for its own pictures and data. These files are public.
    'cross-origin-resource-policy': 'cross-origin',
    'access-control-allow-origin': 'null',
  });
  if (file.ext === '.html') {
    headers['content-security-policy'] = vitSimPolicy(file.data.toString('utf-8'));
    delete headers['x-frame-options']; // frame-ancestors decides: only the app may show it
  }
  return new Response(file.data, { headers });
}

function applySecurityHeaders(headers = {}) {
  return Object.assign({
    'x-content-type-options': 'nosniff',
    'x-frame-options': 'DENY',
    'referrer-policy': 'strict-origin-when-cross-origin',
    'cross-origin-opener-policy': 'same-origin',
    'cross-origin-resource-policy': 'same-origin',
    'content-security-policy': contentPolicy(),
  }, headers);
}

// --- Portless Python IPC Bridge (stdin / stdout pipes) ---
const pendingRequests = new Map();
let isWorkerReady = false;
let workerReadyResolve = null;
let workerReadyPromise = new Promise((resolve) => {
  workerReadyResolve = resolve;
});

// Session secret for authenticated Electron main <-> Python IPC worker communication (U-02)
const IPC_SESSION_TOKEN = crypto.randomBytes(32).toString('hex');

const ACTION_SCOPES = {
  'health': 'read',
  'copyright': 'read',
  'directions': 'read',
  'get-report': 'read',
  'simulate': 'reports:write',
  'calculate-signal-plan': 'reports:write',
  'signal-plan': 'reports:write',
  'update-cycle': 'reports:write',
  'update-counts': 'reports:write',
  'analyse-image': 'inference:write',
  'analyse-video': 'inference:write',
  'analyse-multi-video': 'inference:write',
  'vit-control': 'inference:write',
  'camera-check': 'inference:write',
  'camera-count': 'inference:write',
  'camera-zones': 'read',
  'save-camera-zone': 'reports:write',
  'cancel': 'admin',
};

// --- Canonical Error Response Helper (Issue #7) ---
function sanitizeErrorMessage(msg) {
  if (!msg) return 'The request could not be completed.';
  if (typeof msg !== 'string') {
    if (typeof msg === 'object' && msg !== null) {
      if (typeof msg.error === 'string' && msg.error.trim()) {
        msg = msg.error;
      } else if (typeof msg.detail === 'string' && msg.detail.trim()) {
        msg = msg.detail;
      } else if (typeof msg.message === 'string' && msg.message.trim()) {
        msg = msg.message;
      } else {
        try {
          msg = JSON.stringify(msg);
        } catch {
          msg = 'An unexpected error occurred.';
        }
      }
    } else {
      msg = String(msg);
    }
  }

  let clean = msg.trim();

  // Strip stack trace lines and keep only the primary error description line
  if (clean.includes('\n') || clean.includes('\r')) {
    clean = clean.split(/\r?\n/)[0].trim();
  }
  clean = clean.replace(/^Error:\s*/i, '').trim();

  // Strip control characters
  clean = clean.replace(/[\x00-\x08\x0b-\x1f]/g, '').trim();
  if (!clean || clean === '[object Object]') return 'The request could not be completed.';

  // Redact session secrets and tokens
  if (typeof IPC_SESSION_TOKEN !== 'undefined' && IPC_SESSION_TOKEN && clean.includes(IPC_SESSION_TOKEN)) {
    clean = clean.replaceAll(IPC_SESSION_TOKEN, '[REDACTED_TOKEN]');
  }

  // Redact local Windows and network paths, also with spaces or forward slashes (C:\Users\My Name\file.ext -> file.ext)
  clean = clean.replace(/(?:(?<![a-zA-Z])[a-zA-Z]:[\\/]|\\\\)(?:[^"'<>|\r\n:*?\\/]+[\\/]+)*([^"'<>|\s:*?\\/]*)/g, (_, last) => (
    /\.[a-zA-Z0-9]+[.,;)]?$/.test(last) ? last : '[path]'
  ));

  // Redact POSIX system absolute paths (e.g. /home/..., /Users/... -> file.ext), preserving API routes like /api/...
  clean = clean.replace(/\/(?:home|Users|usr|var|tmp|etc|opt|root|proc)(?:\/[a-zA-Z0-9_.-]+)+/gi, (matched) => {
    return path.basename(matched) || '[path]';
  });

  return clean || 'The request could not be completed.';
}

function mapExceptionToStatus(err) {
  if (!err) return 500;
  const msg = (err.message || String(err)).toLowerCase();
  if (msg.includes('timed out') || msg.includes('timeout')) return 504;
  if (msg.includes('not running') || msg.includes('terminated') || msg.includes('unavailable') || msg.includes('initializing')) return 503;
  if (msg.includes('unauthorized') || msg.includes('invalid token') || msg.includes('missing token') || msg.includes('invalid ipc token')) return 401;
  if (msg.includes('forbidden') || msg.includes('insufficient scope') || msg.includes('unauthorized ipc sender') || msg.includes('unauthorized host')) return 403;
  if (msg.includes('not found') || msg.includes('unknown action') || msg.includes('unknown route')) return 404;
  if (msg.includes('exceeds') || msg.includes('too large') || msg.includes('payload exceeds')) return 413;
  if (msg.includes('rate limit') || msg.includes('too many requests')) return 429;
  if (msg.includes('cancelled') || msg.includes('canceled')) return 499;
  if (msg.includes('invalid') || msg.includes('unsupported') || msg.includes('malformed') || msg.includes('empty') || msg.includes('cannot be')) return 400;
  return 500;
}

function createErrorResponse(message, status = 400, extraHeaders = {}) {
  const safeMessage = sanitizeErrorMessage(message);
  const payload = {
    ok: false,
    error: safeMessage,
    detail: safeMessage,
  };
  return new Response(JSON.stringify(payload), {
    status,
    headers: applySecurityHeaders(Object.assign({
      'content-type': 'application/json; charset=utf-8',
    }, extraHeaders)),
  });
}

const workerStarts = [];

/** The worker is gone: waiting requests end now, and the next request may start it again (UF-24). */
function workerEnded(worker) {
  if (pythonProcess !== worker) return;
  pythonProcess = null;
  isWorkerReady = false;
  if (workerReadyResolve) workerReadyResolve();
  workerReadyPromise = new Promise((resolve) => { workerReadyResolve = resolve; });
  for (const { reject } of pendingRequests.values()) reject(new Error('Python worker terminated unexpectedly.'));
  pendingRequests.clear();
}

/** At most 3 new starts in 10 minutes, so a worker that always crashes does not run in a circle. */
function restartWorkerIfNeeded() {
  if (pythonProcess || isQuitting) return;
  const now = Date.now();
  while (workerStarts.length && now - workerStarts[0] > 600000) workerStarts.shift();
  if (workerStarts.length >= 3) return;
  workerStarts.push(now);
  log('The Python worker had ended. Starting it again.');
  startPythonWorker();
}

function startPythonWorker() {
  log('Spawning portless Python worker:', PYTHON_EXE, WORKER_SCRIPT);

  try {
    pythonProcess = spawn(
      PYTHON_EXE,
      [WORKER_SCRIPT],
      {
        cwd: BACKEND_DIR,
        windowsHide: true,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: {
          ...workerEnvironment(process.env), // not every setting of the user (UF-24)
          PYTHONPATH: BACKEND_DIR,
          PYTHONUNBUFFERED: '1',
          URBAN_FLOW_IPC_TOKEN: IPC_SESSION_TOKEN,
        },
      }
    );
  } catch (err) {
    log('Fatal: synchronous exception during Python worker spawn:', err);
    if (dialog && typeof dialog.showErrorBox === 'function') {
      try {
        dialog.showErrorBox(
          'Urban Flow - Engine Startup Error',
          `Failed to launch backend engine (${PYTHON_EXE}).\n\nError: ${err.message}\n\nWindows may have blocked a file of this app. Keep your Windows protection on and install Urban Flow again from the official download.`
        );
      } catch (e) {}
    }
    return;
  }

  if (!pythonProcess || !pythonProcess.stdout) {
    log('Fatal: Python worker spawn did not return a valid process.');
    return;
  }

  const worker = pythonProcess;
  worker.stdin.on('error', (err) => log('Python worker input error:', err.message));
  const rl = readline.createInterface({
    input: pythonProcess.stdout,
    crlfDelay: Infinity,
  });

  rl.on('line', (line) => {
    line = line.trim();
    if (!line) return;
    try {
      const msg = JSON.parse(line);
      if (msg.event === 'ready') {
        log('Python worker is READY (Portless IPC established).');
        isWorkerReady = true;
        if (workerReadyResolve) workerReadyResolve();
        return;
      }

      const reqId = msg.id;
      if (reqId && pendingRequests.has(reqId)) {
        const { resolve, reject } = pendingRequests.get(reqId);
        pendingRequests.delete(reqId);
        if (msg.ok) {
          resolve(msg.result);
        } else {
          reject(new Error(msg.error || 'Worker request failed.'));
        }
      }
    } catch (e) {
      log('Worker stdout parse error:', e.message, line);
    }
  });

  pythonProcess.stderr.on('data', (data) => {
    log('[Python stderr]', data.toString().trim());
  });

  pythonProcess.on('error', (err) => {
    log('Python process spawn error:', err);
    const neverReady = !isWorkerReady;
    workerEnded(worker);
    if (neverReady && dialog && typeof dialog.showErrorBox === 'function') {
      try {
        dialog.showErrorBox(
          'Urban Flow - Engine Startup Error',
          `Failed to initialize backend engine (${PYTHON_EXE}).\n\nError: ${err.message}\n\nWindows may have blocked a file of this app. Keep your Windows protection on and install Urban Flow again from the official download.`
        );
      } catch (e) {}
    }
  });

  pythonProcess.on('exit', (code, signal) => {
    log(`Python process exited with code ${code}, signal ${signal}`);
    workerEnded(worker);
  });
}

function sendIpcRequest(action, data = {}, timeoutMs = 30000) {
  const reqScope = Object.hasOwn(ACTION_SCOPES, action) ? ACTION_SCOPES[action] : null;
  if (!reqScope) return Promise.reject(new Error('Unknown action.'));
  restartWorkerIfNeeded();
  // No worker and no new start allowed: say so now instead of after a minute.
  if (!pythonProcess) return Promise.reject(new Error('Python worker is not running.'));
  return new Promise((resolve, reject) => {
    const readyCheck = isWorkerReady
      ? Promise.resolve()
      : Promise.race([
          workerReadyPromise,
          new Promise((_, r) => setTimeout(() => r(new Error('Timed out waiting for Python worker to initialize.')), 60000)),
        ]);

    readyCheck
      .then(() => {
        if (!pythonProcess || pythonProcess.killed) {
          return reject(new Error('Python worker is not running.'));
        }

        if (pendingRequests.size >= MAX_PENDING_REQUESTS) return reject(new Error('Too many requests. Please wait a moment.'));
        const reqId = crypto.randomUUID();
        const timer = setTimeout(() => {
          if (pendingRequests.has(reqId)) {
            pendingRequests.delete(reqId);
            // Cooperative cancellation signal to worker process (R6)
            if (pythonProcess && !pythonProcess.killed) {
              try {
                pythonProcess.stdin.write(JSON.stringify({
                  id: crypto.randomUUID(),
                  action: 'cancel',
                  token: IPC_SESSION_TOKEN,
                  scope: 'admin',
                  data: { cancel_id: reqId }
                }) + '\n');
              } catch (e) {}
            }
            reject(new Error(`Request '${action}' timed out after ${timeoutMs}ms.`));
          }
        }, timeoutMs);

        pendingRequests.set(reqId, {
          resolve: (res) => { clearTimeout(timer); resolve(res); },
          reject: (err) => { clearTimeout(timer); reject(err); },
        });

        const payload = JSON.stringify({
          id: reqId,
          action,
          token: IPC_SESSION_TOKEN,
          scope: reqScope,
          data
        }) + '\n';
        pythonProcess.stdin.write(payload, 'utf-8');
      })
      .catch((err) => {
        reject(err);
      });
  });
}

/** Runs one operation of the contract. The input must already have passed checkInput. */
function runOperation(operation, input) {
  return sendIpcRequest(operation.action, input, operation.timeoutMs);
}

// One narrow channel per operation for the preload script (UF-02)
registerOperations({ ipcMain, getMainWindow: () => mainWindow, run: runOperation, safeMessage: sanitizeErrorMessage, log });

// --- API of the page: app://urbanflow/api/... (UF-02: same operations and checks as the preload channels) ---
const API_ROUTES = [
  { method: 'GET', path: /^\/api\/health$/, operation: OPERATIONS['get-health'] },
  { method: 'GET', path: /^\/api\/copyright$/, operation: OPERATIONS['get-copyright'] },
  { method: 'GET', path: /^\/api\/directions$/, operation: OPERATIONS['get-directions'] },
  { method: 'GET', path: /^\/api\/reports\/([a-zA-Z0-9]+)$/, operation: OPERATIONS['get-report'] },
  { method: 'POST', path: /^\/api\/simulate$/, operation: OPERATIONS.simulate },
  { method: 'POST', path: /^\/api\/calculate-signal-plan$/, operation: OPERATIONS['calculate-signal-plan'] },
  { method: 'PUT', path: /^\/api\/reports\/([a-zA-Z0-9]+)\/cycle$/, operation: OPERATIONS['update-report-cycle'] },
  { method: 'PUT', path: /^\/api\/reports\/([a-zA-Z0-9]+)\/counts$/, operation: OPERATIONS['update-report-counts'] },
  { method: 'POST', path: /^\/api\/vit\/control$/, operation: VIT_CONTROL },
  { method: 'GET', path: /^\/api\/camera-zones$/, operation: CAMERA_ZONES },
  { method: 'PUT', path: /^\/api\/camera-zones\/([A-Za-z]+)$/, operation: SAVE_CAMERA_ZONE, param: 'direction' },
];

/** The request with a body that stops with an error after maxBytes. */
function limitBody(req, maxBytes) {
  let total = 0;
  const limiter = new TransformStream({
    transform(chunk, controller) {
      total += chunk.byteLength;
      if (total > maxBytes) controller.error(new UploadError('Request is too large.', 413));
      else controller.enqueue(chunk);
    },
  });
  return new Response(req.body ? req.body.pipeThrough(limiter) : null, {
    headers: { 'content-type': req.headers.get('content-type') || '' },
  });
}

async function readJson(req) {
  try {
    return await limitBody(req, MAX_JSON_BYTES).json();
  } catch (err) {
    if (err instanceof UploadError) throw err;
    throw new ContractError('Malformed JSON in request body.');
  }
}

async function readForm(req, maxBytes) {
  try {
    return await limitBody(req, maxBytes).formData();
  } catch (err) {
    if (err instanceof UploadError) throw err;
    throw new ContractError('Malformed multipart form-data in upload request.');
  }
}

const isUploadedFile = (value) => Boolean(value) && typeof value !== 'string' && Boolean(value.name);

/** Saves the uploads, has them analysed and removes them again. The page never names a path. */
async function analyseUpload(req, pathname) {
  const defaults = { junction_name: null, green_budget: 120, yellow_seconds: 3, all_red_seconds: 0 };
  const staged = [];
  try {
    if (pathname === '/api/analyse-multi-video') {
      const form = await readForm(req, 4 * MAX_VIDEO_UPLOAD_SIZE + FORM_OVERHEAD);
      const settings = checkFormSettings(MULTI_VIDEO_SETTINGS, form, { ...defaults, sample_fps: 2 });
      const videos = {};
      for (const side of ['north', 'south', 'east', 'west']) {
        const file = form.get(`${side}_file`) || form.get(side);
        if (!isUploadedFile(file)) continue;
        videos[side] = await stageUpload(UPLOAD_DIR, file, {
          extensions: VIDEO_EXTS, maxBytes: MAX_VIDEO_UPLOAD_SIZE, label: ` for ${side}`, log,
        });
        staged.push(videos[side]);
      }
      if (staged.length === 0) throw new ContractError('At least one directional video must be uploaded.');
      return await sendIpcRequest('analyse-multi-video', { videos, ...settings }, 600000);
    }

    const isVideo = pathname === '/api/analyse-video';
    const form = await readForm(req, MAX_UPLOAD_SIZE + FORM_OVERHEAD);
    const settings = checkFormSettings(UPLOAD_SETTINGS, form, defaults);
    const file = form.get('file');
    if (!isUploadedFile(file)) throw new ContractError('No file uploaded.');
    staged.push(await stageUpload(UPLOAD_DIR, file, {
      extensions: isVideo ? VIDEO_EXTS : IMAGE_EXTS, maxBytes: MAX_UPLOAD_SIZE, log,
    }));
    // Whole-clip video tracking takes longer than single-frame analysis did.
    return await sendIpcRequest(isVideo ? 'analyse-video' : 'analyse-image', { file_path: staged[0], ...settings }, isVideo ? 330000 : 180000);
  } finally {
    staged.forEach(removeFile); // the engine has made its own copy by now
  }
}

/** A picture of a junction camera. The engine checks the fields and reads the picture from a temporary file. */
async function cameraPicture(req, pathname) {
  const form = await readForm(req, MAX_CAMERA_PICTURE_SIZE + FORM_OVERHEAD);
  const isCheck = pathname === '/api/vit/camera-check';
  const data = {};
  for (const key of isCheck ? ['session', 'camera', 'frame_time'] : ['zone']) {
    const value = form.get(key);
    if (typeof value === 'string' && value.length <= 2000) data[key] = value;
  }
  const file = form.get('file');
  if (!isUploadedFile(file) && !isCheck) throw new ContractError('No file uploaded.');
  try {
    if (isUploadedFile(file)) {
      data.file_path = await stageUpload(UPLOAD_DIR, file, { extensions: IMAGE_EXTS, maxBytes: MAX_CAMERA_PICTURE_SIZE, log });
    }
    return await sendIpcRequest(isCheck ? 'camera-check' : 'camera-count', data, isCheck ? 20000 : 90000);
  } finally {
    if (data.file_path) removeFile(data.file_path);
  }
}

/** Answers one API request, or returns null when there is no such route. */
async function handleApi(req, pathname) {
  if (req.method === 'POST' && ['/api/analyse-image', '/api/analyse-video', '/api/analyse-multi-video'].includes(pathname)) {
    return analyseUpload(req, pathname);
  }
  if (req.method === 'POST' && ['/api/vit/camera-check', '/api/vit/camera-count'].includes(pathname)) {
    return cameraPicture(req, pathname);
  }
  for (const { method, path: pattern, operation, param = 'report_id' } of API_ROUTES) {
    const match = req.method === method && pathname.match(pattern);
    if (!match) continue;
    const input = method === 'GET' ? {} : await readJson(req);
    if (match[1]) {
      if (Object.prototype.toString.call(input) !== '[object Object]') throw new ContractError('Invalid request: an object is required.');
      input[param] = match[1]; // the address decides which report or camera, not the body
    }
    return runOperation(operation, checkInput(operation.input, input));
  }
  return null;
}

// --- Custom app:// Protocol Handler (Zero Network Ports) ---
function registerProtocolHandler() {
  protocol.handle('app', async (req) => {
    try {
      if (!isAllowedOrigin(req.url)) { // scheme, host, port and no user name (UF-15)
        log('Rejected unauthorized app address');
        return createErrorResponse('Forbidden Host: unauthorized host origin.', 403);
      }
      const rawPathname = new URL(req.url).pathname;
      log(`[app://] ${req.method} ${rawPathname}`);

      if (rawPathname.startsWith('/api/')) {
        try {
          const result = await handleApi(req, rawPathname);
          if (result === null) {
            return createErrorResponse(`API route not found: ${req.method} ${rawPathname}`, 404);
          }
          return new Response(JSON.stringify(result), {
            headers: applySecurityHeaders({ 'content-type': 'application/json; charset=utf-8' }),
          });
        } catch (err) {
          log('API request failed:', err && err.message);
          const status = err instanceof ContractError ? 400 : err instanceof UploadError ? err.status : mapExceptionToStatus(err);
          return createErrorResponse(err && err.message, status);
        }
      }

      // Files and the page can only be read
      if (req.method !== 'GET' && req.method !== 'HEAD') {
        return createErrorResponse('This address can only be read.', 405, { allow: 'GET, HEAD' });
      }

      if (rawPathname.startsWith(VIT_SIM_PATH)) return vitSimResponse(rawPathname);

      // Static uploaded media files (/uploads/...) with traversal & XSS protection (Finding 2 & 4)
      if (rawPathname.startsWith('/uploads/')) {
        const uploadSubPath = rawPathname.substring('/uploads'.length);
        const file = readApprovedMedia(UPLOAD_DIR, uploadSubPath, ALLOWED_UPLOAD_EXTS, req.headers.get('range'));
        if (file) {
          return new Response(req.method === 'HEAD' ? null : file.body, {
            status: file.status,
            headers: {
              ...file.headers,
              'content-type': mimeTypes[file.ext] || 'application/octet-stream',
              'content-disposition': `inline; filename="${file.name.replace(/[^\w.-]/g, '_')}"`,
              'x-content-type-options': 'nosniff',
              'content-security-policy': "default-src 'none'; sandbox",
              // Private media: a kept copy would stay after the picture was deleted (UF-20)
              'cache-control': 'private, no-store',
            },
          });
        }
        return new Response('Not Found', {
          status: 404,
          headers: applySecurityHeaders({ 'content-type': 'text/plain' })
        });
      }

      // Static frontend assets from dist/client with strict traversal protection (Finding 2)
      if (rawPathname !== '/' && rawPathname !== '' && rawPathname !== '/index.html') {
        const file = readApprovedFile(CLIENT_DIR, rawPathname, ALLOWED_CLIENT_EXTS);
        if (file) {
          return new Response(file.data, {
            headers: applySecurityHeaders({
              'content-type': mimeTypes[file.ext] || 'application/octet-stream',
              'cache-control': 'public, max-age=31536000, immutable',
            }),
          });
        }
        // Only an address of a page may show the page. Everything else is a refused or missing file (UF-15)
        if (!/^\/[\w/-]*$/.test(rawPathname)) {
          return new Response('Not Found', {
            status: 404,
            headers: applySecurityHeaders({ 'content-type': 'text/plain' })
          });
        }
      }

      // Fallback: serve index.html (SPA entry)
      if (fs.existsSync(INDEX_HTML)) {
        const html = fs.readFileSync(INDEX_HTML, 'utf-8');
        return new Response(html, {
          headers: applySecurityHeaders({
            'content-type': 'text/html; charset=utf-8',
            'content-security-policy': pagePolicy(html),
            'cache-control': 'no-cache',
          }),
        });
      }

      return new Response('Application bundle missing index.html.', {
        status: 500,
        headers: applySecurityHeaders({ 'content-type': 'text/plain' })
      });
    } catch (err) {
      log('[Protocol Error]', err);
      return createErrorResponse(err.message || 'Internal Server Error', mapExceptionToStatus(err));
    }
  });
}

/** Navigation rules for every window (Finding 9, UF-02): stay in the app, ask before opening other sites. */
function lockNavigation(contents) {
  const openOutside = (url) => {
    const parentWindow = BrowserWindow.fromWebContents(contents) || mainWindow;
    openExternalUrl(url, { parentWindow, logger: log }).catch((err) => {
      log('Error in external URL handling:', err && err.message ? err.message : err);
    });
  };
  contents.on('will-attach-webview', (event) => {
    event.preventDefault();
    log('Blocked unauthorized webview attachment.');
  });
  contents.on('will-navigate', (event, url) => {
    const isCampus = isAllowedOrigin(url) && new URL(url).pathname.startsWith(VIT_SIM_PATH);
    if (isAllowedOrigin(url) && !isCampus) return;
    event.preventDefault();
    if (isCampus) return; // only shown in its frame
    log('Prevented unauthorized navigation to:', url);
    openOutside(url);
  });
  contents.on('will-frame-navigate', (details) => {
    const parent = details.frame && details.frame.parent;
    const inApp = Boolean(parent) && parent.parent === null && parent.origin === APP_ORIGIN;
    if (details.isMainFrame || (inApp && isAllowedFrame(details.url))) return;
    details.preventDefault();
    log('Prevented unauthorized frame navigation.');
  });
  contents.on('will-redirect', (event, url) => {
    if (isAllowedOrigin(url)) return;
    event.preventDefault();
    log('Prevented unauthorized redirect to:', url);
  });
  // Windows are never opened by a page; other sites go to the user's browser after validation.
  contents.setWindowOpenHandler(({ url }) => {
    openOutside(url);
    return { action: 'deny' };
  });
}

function createSplash() {
  splashWindow = new BrowserWindow({
    width: 460,
    height: 300,
    frame: false,
    resizable: false,
    center: true,
    show: true,
    alwaysOnTop: true,
    backgroundColor: '#0c0e12',
    icon: ICON_PATH,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  });

  const splashHtml = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  body {
    background: #0c0e12;
    color: #f0f2f5;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100vh;
    border: 2px solid #232833;
    border-radius: 12px;
    overflow: hidden;
    position: relative;
  }
  .lights { display: flex; gap: 12px; margin-bottom: 16px; }
  .dot { width: 14px; height: 14px; border-radius: 50%; animation: pulse 1.4s ease-in-out infinite alternate; }
  .red { background: #ef4444; box-shadow: 0 0 12px #ef4444aa; animation-delay: 0s; }
  .yellow { background: #f59e0b; box-shadow: 0 0 12px #f59e0baa; animation-delay: 0.25s; }
  .green { background: #10b981; box-shadow: 0 0 12px #10b981aa; animation-delay: 0.5s; }

  @keyframes pulse {
    0% { opacity: 0.4; transform: scale(0.9); }
    100% { opacity: 1; transform: scale(1.15); }
  }

  h1 { font-size: 24px; font-weight: 700; letter-spacing: 0.5px; color: #f5be28; margin-bottom: 4px; }
  p { font-size: 11px; font-weight: 600; color: #8b949e; text-transform: uppercase; letter-spacing: 1.5px; margin-bottom: 24px; }
  .progress-wrap { width: 320px; height: 6px; background: #1c2128; border-radius: 6px; overflow: hidden; position: relative; border: 1px solid #30363d; }
  .progress-bar { position: absolute; top: 0; left: 0; bottom: 0; width: 45%; background: linear-gradient(90deg, #10b981, #f5be28, #ef4444); border-radius: 6px; animation: slide 1.4s ease-in-out infinite; }
  @keyframes slide {
    0% { left: -45%; width: 30%; }
    50% { width: 55%; }
    100% { left: 100%; width: 30%; }
  }
  .status { margin-top: 14px; font-size: 11px; color: #6e7681; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
</style>
</head>
<body>
  <div class="lights">
    <div class="dot red"></div>
    <div class="dot yellow"></div>
    <div class="dot green"></div>
  </div>
  <h1>Urban Flow</h1>
  <p>Adaptive Traffic Signal System</p>
  <div class="progress-wrap"><div class="progress-bar"></div></div>
  <div class="status">Starting local AI engine & signal planner (Portless)...</div>
</body>
</html>`;

  splashWindow.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(splashHtml));
}

function createWindow() {
  log('createWindow() called');
  mainWindow = new BrowserWindow({
    width: 1480,
    height: 920,
    minWidth: 1080,
    minHeight: 720,
    title: 'Urban Flow - Adaptive Traffic Signal System',
    backgroundColor: '#0c0e12',
    icon: ICON_PATH,
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      nodeIntegrationInSubFrames: false,
      nodeIntegrationInWorker: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
      webviewTag: false,
      allowRunningInsecureContent: false,
      spellcheck: false,
      devTools: process.env.NODE_ENV === 'development',
    },
  });

  const appUrl = 'app://urbanflow/';

  let isMainShown = false;
  const showMainWindow = () => {
    if (isMainShown) return;
    isMainShown = true;
    log('showMainWindow executing...');

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
      mainWindow.focus();
      log('mainWindow is now VISIBLE and focused.');
    }

    if (splashWindow && !splashWindow.isDestroyed()) {
      setTimeout(() => {
        try {
          if (splashWindow && !splashWindow.isDestroyed()) {
            splashWindow.close();
            splashWindow = null;
            log('splashWindow closed smoothly.');
          }
        } catch (e) {}
      }, 400);
    }
  };

  mainWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    log(`[Renderer Console] ${message} (${sourceId}:${line})`);
  });

  mainWindow.webContents.on('render-process-gone', (event, details) => {
    log(`[Renderer Process Gone] reason: ${details.reason}, exitCode: ${details.exitCode}`);
  });

  mainWindow.once('ready-to-show', () => {
    log('mainWindow ready-to-show event fired!');
    showMainWindow();
  });

  mainWindow.webContents.on('did-finish-load', () => {
    log('mainWindow webContents did-finish-load!');
    showMainWindow();
  });

  setTimeout(() => {
    if (!isMainShown) {
      log('Fallback timer: showing mainWindow');
      showMainWindow();
    }
  }, 4000);

  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription, url, isMainFrame) => {
    log(`mainWindow did-fail-load: ${errorCode} ${errorDescription}`);
    if (!isMainFrame) return; // a frame that fails must not reload the app around it
    setTimeout(() => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.loadURL(appUrl);
      }
    }, 1500);
  });

  // Block DevTools keyboard shortcuts in production
  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (process.env.NODE_ENV !== 'development') {
      if (input.key === 'F12' || ((input.control || input.meta) && input.shift && input.key.toLowerCase() === 'i')) {
        event.preventDefault();
      }
    }
  });

  mainWindow.on('closed', () => {
    log('mainWindow closed');
    mainWindow = null;
  });

  log('Loading portless URL into mainWindow:', appUrl);
  mainWindow.loadURL(appUrl).catch((err) => {
    log('mainWindow.loadURL error:', err && err.stack ? err.stack : err);
  });
}

function cleanupProcesses() {
  if (isQuitting) return;
  isQuitting = true;
  log('cleanupProcesses() running...');

  if (pythonProcess && !pythonProcess.killed) {
    try {
      pythonProcess.kill();
    } catch (e) {}
    pythonProcess = null;
  }
}

app.whenReady().then(async () => {
  log('app.whenReady() fired - initializing portless engine...');
  // Security rules first: they must already hold for the first window and the first request (UF-02)
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback, details) => {
    // The app's own page may fill the screen, for the campus simulation. Nothing else is allowed.
    if (permission === 'fullscreen' && mainWindow && webContents === mainWindow.webContents && details.isMainFrame) return callback(true);
    log('Blocked permission request for:', permission);
    callback(false);
  });
  session.defaultSession.setPermissionCheckHandler(() => false);
  guardAppRequests(session.defaultSession, () => mainWindow, log);
  app.on('web-contents-created', (event, contents) => lockNavigation(contents));
  registerProtocolHandler();
  createSplash();
  startPythonWorker();

  const timeoutPromise = new Promise((resolve) => setTimeout(resolve, 6000));
  await Promise.race([workerReadyPromise, timeoutPromise]).catch(() => {});
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('before-quit', () => {
  log('before-quit event');
  cleanupProcesses();
  setTimeout(() => {
    try { app.exit(0); } catch (e) {}
    process.exit(0);
  }, 1000).unref();
});

app.on('window-all-closed', () => {
  log('window-all-closed event');
  if (mainWindow && !mainWindow.isDestroyed()) {
    log('Ignoring window-all-closed because mainWindow still exists.');
    return;
  }
  cleanupProcesses();
  if (process.platform !== 'darwin') {
    app.quit();
    setTimeout(() => {
      try { app.exit(0); } catch (e) {}
      process.exit(0);
    }, 1000).unref();
  }
});

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    sanitizeErrorMessage,
    mapExceptionToStatus,
    createErrorResponse,
    applySecurityHeaders,
    pagePolicy,
    isAllowedOrigin,
    resolveContainedPath,
    verifyMagicBytes,
    writeChunkWithBackpressure,
    sendIpcRequest,
    TRUSTED_EXTERNAL_DOMAINS,
    isMatchingDomain,
    validateExternalUrl,
    openExternalUrl,
  };
}
