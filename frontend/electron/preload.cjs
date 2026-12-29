/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

const { contextBridge, ipcRenderer } = require('electron');

// The page gets these named functions and nothing else: no generic call, no channel names, no file paths,
// no tokens (R2, SEC-RES-05, UF-02). A sandboxed preload cannot load other files, so the channel names are
// repeated here; ipc_security.test.mjs checks that they match ipc-contract.cjs.
async function call(channel, input) {
  const answer = await ipcRenderer.invoke(channel, input);
  if (!answer.ok) throw new Error(answer.error);
  return answer.result;
}

contextBridge.exposeInMainWorld('urbanflow', {
  isDesktop: true,
  platform: process.platform,
  getHealth: () => call('urbanflow:get-health'),
  getCopyright: () => call('urbanflow:get-copyright'),
  getDirections: () => call('urbanflow:get-directions'),
  getReport: (reportId) => call('urbanflow:get-report', { report_id: reportId }),
  simulate: (plan) => call('urbanflow:simulate', plan),
  calculateSignalPlan: (plan) => call('urbanflow:calculate-signal-plan', plan),
  updateReportCycle: (reportId, timing) => call('urbanflow:update-report-cycle', { ...timing, report_id: reportId }),
  updateReportCounts: (reportId, change) => call('urbanflow:update-report-counts', { ...change, report_id: reportId }),
});
