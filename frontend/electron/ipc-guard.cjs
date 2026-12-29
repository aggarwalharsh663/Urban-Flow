/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

/**
 * Who may talk to the main process (UF-02).
 *
 * Only the top frame of the main window, showing app://urbanflow, is trusted. Frames inside it (such as the
 * simulator), other windows, workers and unknown senders are refused, on the preload channels and on app://.
 */

const { CHANNEL_PREFIX, OPERATIONS, ContractError, checkInput } = require('./ipc-contract.cjs');

const APP_ORIGIN = 'app://urbanflow';
const SIMULATOR_ORIGIN = 'http://127.0.0.1:8765';
const VIT_SIM_PATH = '/vit-sim/'; // the VIT campus simulation. Its files are public and only read

function isAllowedOrigin(urlStr) {
  try {
    const parsed = new URL(urlStr);
    return parsed.protocol === 'app:' && parsed.hostname === 'urbanflow'
      && !parsed.port && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

/** Pages that may be shown in a frame of the app: the local simulator and the sandboxed VIT campus simulation. */
function isAllowedFrame(urlStr) {
  if (urlStr === 'about:blank') return true;
  try {
    if (isAllowedOrigin(urlStr)) return new URL(urlStr).pathname === `${VIT_SIM_PATH}index.html`;
    return new URL(urlStr).origin === SIMULATOR_ORIGIN;
  } catch {
    return false;
  }
}

function contentsOf(window) {
  return window && !window.isDestroyed() ? window.webContents : null;
}

/** True only for a preload call from the top frame of the main window. Unknown senders are refused. */
function isTrustedSender(event, mainWindow) {
  const contents = contentsOf(mainWindow);
  const frame = event && event.senderFrame;
  return Boolean(contents && frame)
    && event.sender === contents
    && frame.parent === null
    && isAllowedOrigin(frame.url);
}

/** The same rule for app:// requests, using the details of session.webRequest. */
function isTrustedRequest(details, mainWindow) {
  const contents = contentsOf(mainWindow);
  if (!contents || details.webContentsId !== contents.id || !isAllowedOrigin(details.url)) return false;
  const { pathname } = new URL(details.url);
  if (details.resourceType === 'mainFrame') {
    // Opening the page, not calling the API. The simulation is only shown in its frame: a page in the top frame is trusted.
    return !pathname.startsWith('/api/') && !pathname.startsWith(VIT_SIM_PATH);
  }
  const frame = details.frame;
  // The sandboxed simulation has no origin of its own. It may read its files, and nothing else of the app.
  if (pathname.startsWith(VIT_SIM_PATH) && details.method === 'GET' && frame && frame.parent && frame.origin === 'null') {
    return frame.parent.parent === null && frame.parent.origin === APP_ORIGIN;
  }
  return Boolean(frame) && frame.parent === null && frame.origin === APP_ORIGIN;
}

/** Cancels every app:// request that does not come from the trusted page, before the handler sees it. */
function guardAppRequests(session, getMainWindow, log) {
  session.webRequest.onBeforeRequest({ urls: ['app://*/*'] }, (details, callback) => {
    let trusted = false;
    try {
      trusted = isTrustedRequest(details, getMainWindow());
    } catch (err) {
      log('Sender check failed:', err.message);
    }
    if (!trusted) log('Blocked app:// request from an untrusted sender, type:', details.resourceType);
    callback({ cancel: !trusted });
  });
}

/**
 * Registers one channel per operation. This is the only place that uses ipcMain.
 * Answers are { ok: true, result } or { ok: false, error }, so no internal error reaches the page.
 */
function registerOperations({ ipcMain, getMainWindow, run, safeMessage, log }) {
  for (const [name, operation] of Object.entries(OPERATIONS)) {
    ipcMain.handle(CHANNEL_PREFIX + name, async (event, ...args) => {
      try {
        if (!isTrustedSender(event, getMainWindow())) {
          log('Rejected IPC call from an untrusted sender:', name);
          return { ok: false, error: 'Forbidden.' };
        }
        if (args.length > 1) throw new ContractError('Invalid request: too many arguments.');
        return { ok: true, result: await run(operation, checkInput(operation.input, args[0])) };
      } catch (err) {
        log(`IPC operation ${name} failed:`, err && err.message);
        return { ok: false, error: safeMessage(err && err.message) };
      }
    });
  }
}

module.exports = {
  APP_ORIGIN,
  VIT_SIM_PATH,
  isAllowedOrigin,
  isAllowedFrame,
  isTrustedSender,
  isTrustedRequest,
  guardAppRequests,
  registerOperations,
};
