/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const FRONTEND_DIR = path.dirname(__filename);
const OUTPUT_PUBLIC = path.join(FRONTEND_DIR, '.output', 'public');
const DIST_CLIENT = path.join(FRONTEND_DIR, 'dist', 'client');
const SERVER_MJS = path.join(FRONTEND_DIR, '.output', 'server', 'index.mjs');

// 1. Render SSR HTML using server bundle. An error page must never become the start page (UF-22).
const serverUrl = 'file:///' + SERVER_MJS.replace(/\\/g, '/');
const { default: server } = await import(serverUrl);

const env = {
  ASSETS: {
    fetch: async () => new Response('Not Found', { status: 404 }),
  },
};

const req = new Request('http://localhost/');
const res = await server.fetch(req, env);
const html = await res.text();
if (!res.ok) throw new Error(`The start page could not be made (status ${res.status})`);

// 2. Copy public assets from .output/public to dist/client. The files of earlier builds go first: their names
// contain a hash, so they would never be overwritten and old code would be shipped for ever.
if (!fs.existsSync(path.join(OUTPUT_PUBLIC, 'assets'))) throw new Error('No new build in .output/public');
fs.rmSync(path.join(DIST_CLIENT, 'assets'), { recursive: true, force: true });
fs.cpSync(OUTPUT_PUBLIC, DIST_CLIENT, { recursive: true });
console.log('Copied .output/public -> dist/client');

const indexHtmlPath = path.join(DIST_CLIENT, 'index.html');
fs.writeFileSync(indexHtmlPath, html, 'utf-8');
console.log(`Successfully generated exact SSR index.html (${html.length} bytes)`);
