/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

/**
 * All file access that a page can cause (UF-02).
 *
 * Reading: only plain files inside the folder given by the main process, with an allowed extension, and
 * never through a symbolic link or junction. Writing: only uploads, under names chosen here.
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { writeChunkWithBackpressure } = require('./stream-utils.cjs');

const BLOCKED_ENDINGS = ['.env', '.py', '.pt', '.lock', '.cs', '.bat', '.vbs'];
const WINDOWS_DEVICE = /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i;

class UploadError extends Error {
  constructor(message, status) {
    super(message);
    this.name = 'UploadError';
    this.status = status;
  }
}

// Anti-Path-Traversal containment validator (Finding 2)
function safeDecodeURI(uri) {
  let current = uri;
  for (let i = 0; i < 5; i++) {
    let decoded;
    try {
      decoded = decodeURIComponent(current);
    } catch {
      return null; // Malformed URI encoding
    }
    if (decoded === current) return current;
    current = decoded;
  }
  return null; // Still encoded after five rounds: nobody sends that by accident
}

function resolveContainedPath(baseDir, requestedPath, allowedExtensions = null) {
  // Fail-closed if allowedExtensions is omitted, null, empty, or not a Set (Item 3)
  if (!(allowedExtensions instanceof Set) || allowedExtensions.size === 0) return null;
  if (typeof requestedPath !== 'string') return null;

  const decoded = safeDecodeURI(requestedPath);
  if (decoded === null) return null;
  // Reject control characters, backslashes, and colons (drives and alternate data streams)
  if (/[\x00-\x1f\\:]/.test(decoded)) return null;

  const parts = decoded.split('/').filter((p) => p && p !== '.');
  if (parts.some((p) => p === '..' || WINDOWS_DEVICE.test(p))) return null;

  const resolved = path.resolve(baseDir, parts.join(path.sep));
  const relative = path.relative(baseDir, resolved);
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) return null;

  const baseName = path.basename(resolved).toLowerCase();
  if (baseName.startsWith('.') || BLOCKED_ENDINGS.some((ending) => baseName.endsWith(ending))) return null;
  if (!allowedExtensions.has(path.extname(resolved).toLowerCase())) return null;
  return resolved;
}

/** Returns { data: read(fd, size), ext, name } of an approved file, or null when it does not exist or is not approved. */
function readApproved(baseDir, requestedPath, allowedExtensions, read) {
  const target = resolveContainedPath(baseDir, requestedPath, allowedExtensions);
  if (!target) return null;
  let fd;
  try {
    // The real location must be exactly the requested one: a link anywhere below the folder changes it
    const real = fs.realpathSync.native(target);
    const expected = path.join(fs.realpathSync.native(baseDir), path.relative(baseDir, target));
    if (real.toLowerCase() !== expected.toLowerCase()) return null;
    fd = fs.openSync(real, 'r');
    const opened = fs.fstatSync(fd, { bigint: true });
    const named = fs.lstatSync(target, { bigint: true });
    // Same file as the one just checked, so it cannot be swapped for a link in between
    if (!opened.isFile() || named.isSymbolicLink() || opened.ino !== named.ino || opened.dev !== named.dev) return null;
    return { data: read(fd, Number(opened.size)), ext: path.extname(target).toLowerCase(), name: path.basename(target) };
  } catch {
    return null;
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
}

const readApprovedFile = (baseDir, requestedPath, allowedExtensions) => (
  readApproved(baseDir, requestedPath, allowedExtensions, (fd) => fs.readFileSync(fd)));

const MEDIA_PART = 1024 * 1024; // the most of one video or picture that is in memory at a time (UF-24)

/** Bytes of an open file from start on, at most MEDIA_PART of them. */
function readPart(fd, start, end) {
  const buffer = Buffer.allocUnsafe(Math.max(0, Math.min(MEDIA_PART, end - start)));
  return buffer.subarray(0, fs.readSync(fd, buffer, 0, buffer.length, start));
}

/** The asked bytes as [start, end), 'refused' when the file has none of them, null for the whole file. */
function parseRange(range, size) {
  const match = /^bytes=(\d*)-(\d*)$/.exec(range || '');
  if (!match || (!match[1] && !match[2])) return null;
  if (!match[1]) return Number(match[2]) && size ? [Math.max(0, size - Number(match[2])), size] : 'refused';
  const start = Number(match[1]);
  const end = match[2] ? Math.min(size, Number(match[2]) + 1) : size;
  if (match[2] && Number(match[2]) < start) return null;
  return start < size ? [start, end] : 'refused';
}

/**
 * An approved picture or video as { status, headers, body, ext, name }, or null. The body is a stream that reads one
 * part at a time, when the page wants it. Every part is checked and opened anew, so no file stays open when the page
 * stops listening. `range` is the Range header of a video player.
 */
function readApprovedMedia(baseDir, requestedPath, allowedExtensions, range = null) {
  const file = readApproved(baseDir, requestedPath, allowedExtensions, (fd, size) => size);
  if (!file) return null;
  const { data: size, ext, name } = file;
  const asked = parseRange(range, size);
  const headers = { 'accept-ranges': 'bytes' };
  if (asked === 'refused') {
    return { status: 416, headers: { ...headers, 'content-range': `bytes */${size}` }, body: null, ext, name };
  }
  let [next, end] = asked || [0, size];
  headers['content-length'] = String(end - next);
  if (asked) headers['content-range'] = `bytes ${next}-${end - 1}/${size}`;
  const body = new ReadableStream({
    pull(controller) {
      if (next >= end) { controller.close(); return; }
      const part = readApproved(baseDir, requestedPath, allowedExtensions, (fd) => readPart(fd, next, end));
      if (!part || !part.data.length) { controller.error(new Error('The file is gone.')); return; }
      next += part.data.length;
      controller.enqueue(part.data);
    },
  }, { highWaterMark: 0 });
  return { status: asked ? 206 : 200, headers, body, ext, name };
}

// Magic bytes validator (Finding 4 & 7)
function verifyMagicBytes(buffer, ext) {
  if (!buffer || buffer.length < 4) return false;
  if (ext === '.jpg' || ext === '.jpeg') {
    return buffer[0] === 0xFF && buffer[1] === 0xD8 && buffer[2] === 0xFF;
  }
  if (ext === '.png') {
    return (
      buffer.length >= 8 &&
      buffer[0] === 0x89 && buffer[1] === 0x50 && buffer[2] === 0x4E && buffer[3] === 0x47 &&
      buffer[4] === 0x0D && buffer[5] === 0x0A && buffer[6] === 0x1A && buffer[7] === 0x0A
    );
  }
  if (ext === '.mp4') {
    return buffer.length >= 8 && buffer.slice(4, 8).toString('latin1') === 'ftyp';
  }
  if (ext === '.avi') {
    return buffer.length >= 12 && buffer.slice(0, 4).toString('latin1') === 'RIFF' && buffer.slice(8, 12).toString('latin1') === 'AVI ';
  }
  return false;
}

function removeFile(filePath) {
  try { fs.unlinkSync(filePath); } catch { /* already gone */ }
}

/**
 * Saves one uploaded file in uploadDir and returns its path. The name is random, the file must be new, and
 * its content must match its extension. `label` names the file in error messages, e.g. " for north".
 */
async function stageUpload(uploadDir, file, { extensions, maxBytes, label = '', log }) {
  const tooLarge = () => new UploadError(`Upload${label} exceeds ${maxBytes / (1024 * 1024)} MB limit.`, 413);
  if (file.size > maxBytes) throw tooLarge();
  const ext = path.extname(file.name || '').toLowerCase();
  if (!extensions.has(ext)) {
    throw new UploadError(`Unsupported file type${label}. Allowed: ${[...extensions].join(', ')}`, 400);
  }

  const target = path.join(uploadDir, `${crypto.randomUUID()}${ext}`);
  const output = fs.createWriteStream(target, { flags: 'wx', mode: 0o600 });
  let outputError = null;
  output.on('error', (err) => { outputError = err; });
  const reader = file.stream().getReader();
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const chunk = Buffer.from(value);
      if (total === 0 && !verifyMagicBytes(chunk, ext)) break;
      total += chunk.length;
      if (total > maxBytes) throw tooLarge();
      await writeChunkWithBackpressure(output, chunk);
    }
    if (total === 0) throw new UploadError(`File content${label} does not match expected format for ${ext}.`, 400);
    await new Promise((resolve, reject) => { output.end((err) => (err ? reject(err) : resolve())); });
    if (outputError) throw outputError;
    return target;
  } catch (err) {
    await reader.cancel().catch(() => {});
    if (!output.closed) {
      await new Promise((resolve) => { output.once('close', resolve); output.destroy(); });
    }
    removeFile(target);
    if (err instanceof UploadError) throw err;
    log('Upload stream error:', err.message);
    throw new UploadError(`The upload${label} could not be saved.`, 500);
  }
}

module.exports = {
  UploadError,
  resolveContainedPath,
  readApprovedFile,
  readApprovedMedia,
  verifyMagicBytes,
  stageUpload,
  removeFile,
};
