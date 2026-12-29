/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// Synchronized 4-Side Traffic Police Speed-Detection Camera Clip Recorder
class FourCamClipRecorder {
  constructor(scene) {
    this.scene = scene;
    this.width = 1920;
    this.height = 1080;
    this.recording = false;
    this.telemetry = [];
    this.startTime = 0;
    this.durationMs = 5000;
    this.speedLimitKmh = 50;

    this.offRenderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
    this.offRenderer.setSize(this.width, this.height);
    this.offRenderer.shadowMap.enabled = true;
    this.offRenderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.offRenderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.offRenderer.toneMappingExposure = 1.15;
    if (THREE.SRGBColorSpace) this.offRenderer.outputColorSpace = THREE.SRGBColorSpace;

    // Mounted at elevated CCTV gantry height (10.5m) with wider 54-deg FOV to capture full approach & intersection
    const mkCam = (pos, look) => {
      const c = new THREE.PerspectiveCamera(54, this.width / this.height, 0.5, 280);
      c.position.set(pos[0], pos[1], pos[2]);
      c.lookAt(look[0], look[1], look[2]);
      return c;
    };

    this.cameras = {
      north: mkCam([5.5, 10.5, -46],  [5.5, 0.5, -8]),
      south: mkCam([-5.5, 10.5, 46],  [-5.5, 0.5, 8]),
      east:  mkCam([46, 10.5, 5.5],   [8, 0.5, 5.5]),
      west:  mkCam([-46, 10.5, -5.5], [-8, 0.5, -5.5]),
    };

    this.canvases = {};
    this.contexts = {};
    for (const side of ["north", "south", "east", "west"]) {
      const cv = document.getElementById(`clip-cv-${side}`);
      this.canvases[side] = cv;
      this.contexts[side] = cv.getContext("2d");
    }
    this.recorders = {};
    this.chunks = {};
  }

  start(durationSeconds = 5) {
    if (this.recording) return;
    this.durationMs = durationSeconds * 1000;
    this.telemetry = [];
    this.chunks = { north: [], south: [], east: [], west: [] };
    this.recorders = {};
    this.greenRecordedMs = { north: 0, south: 0, east: 0, west: 0 };
    this.sideDone = { north: false, south: false, east: false, west: false };
    this.finishedBlobs = {};
    this._blobPromises = {};

    document.getElementById("modal-clips").classList.add("open");
    document.getElementById("clips-downloads").innerHTML = "";
    document.getElementById("clips-status").textContent =
      `Waiting for GREEN lights to record ${durationSeconds}s per direction...`;

    const mp4Candidates = ["video/mp4;codecs=avc1", "video/mp4"];
    const webmCandidates = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"];
    const mp4Mime = mp4Candidates.find(m => MediaRecorder.isTypeSupported(m));
    const webmMime = webmCandidates.find(m => MediaRecorder.isTypeSupported(m)) || "video/webm";
    const mime = mp4Mime || webmMime;
    this.recordedMime = mime;
    this.recordedExt = mp4Mime ? "mp4" : "webm";

    for (const side of ["north", "south", "east", "west"]) {
      const stream = this.canvases[side].captureStream(30);
      const rec = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 12000000 });
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) this.chunks[side].push(e.data);
      };
      this._blobPromises[side] = new Promise((resolve) => {
        rec.onstop = () => {
          const blob = new Blob(this.chunks[side], { type: this.recordedMime || "video/webm" });
          this.finishedBlobs[side] = blob;
          resolve(blob);
        };
      });
      this.recorders[side] = rec;
    }

    this.startTime = performance.now();
    this.lastFrameTime = this.startTime;
    this.recording = true;
  }

  _findRadarTarget(side, vehicles) {
    if (!vehicles || !vehicles.length) return null;
    const app = side.toUpperCase();
    let best = null;
    let bestDist = 999;
    for (const v of vehicles) {
      if (v.approach !== app) continue;
      // Within 55m of INT_B on that approach
      const d = Math.hypot(v.x, v.z);
      if (d > 10 && d < 58 && d < bestDist) {
        bestDist = d;
        best = v;
      }
    }
    return best;
  }

  _drawPoliceOverlay(ctx, side, latestState, elapsedMs) {
    const w = 480;
    const h = 270;
    ctx.save();
    ctx.scale(this.width / w, this.height / h);
    const tSim = latestState ? latestState.sim_time.toFixed(2) : "0.00";
    const nowStr = new Date().toISOString().replace("T", " ").slice(0, 19);
    const blinkRec = Math.floor(elapsedMs / 400) % 2 === 0;

    // Top enforcement header bar
    ctx.fillStyle = "rgba(8, 12, 18, 0.78)";
    ctx.fillRect(0, 0, w, 24);
    ctx.fillStyle = "#e2e8f0";
    ctx.font = "bold 11px Consolas, monospace";
    ctx.fillText(`POLICE RADAR CAM • ${side.toUpperCase()} [INT_B]`, 8, 16);

    // REC dot & timestamp
    if (blinkRec) {
      ctx.fillStyle = "#ef4444";
      ctx.beginPath();
      ctx.arc(w - 155, 12, 4, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(`${nowStr} | t=${tSim}s`, w - 145, 16);

    // Center radar detection zone brackets
    const bx = w * 0.30, by = h * 0.32, bw = w * 0.40, bh = h * 0.44;
    ctx.strokeStyle = "rgba(34, 197, 94, 0.65)";
    ctx.lineWidth = 1.5;
    const arm = 14;
    ctx.beginPath();
    // Top-left
    ctx.moveTo(bx, by + arm); ctx.lineTo(bx, by); ctx.lineTo(bx + arm, by);
    // Top-right
    ctx.moveTo(bx + bw - arm, by); ctx.lineTo(bx + bw, by); ctx.lineTo(bx + bw, by + arm);
    // Bottom-left
    ctx.moveTo(bx, by + bh - arm); ctx.lineTo(bx, by + bh); ctx.lineTo(bx + arm, by + bh);
    // Bottom-right
    ctx.moveTo(bx + bw - arm, by + bh); ctx.lineTo(bx + bw, by + bh); ctx.lineTo(bx + bw, by + bh - arm);
    ctx.stroke();

    // Bottom telemetry & speed-trap readout bar
    ctx.fillStyle = "rgba(8, 12, 18, 0.80)";
    ctx.fillRect(0, h - 28, w, 28);

    const target = this._findRadarTarget(side, latestState?.vehicles);
    ctx.font = "bold 11px Consolas, monospace";
    ctx.fillStyle = "#facc15";
    ctx.fillText(`LIMIT ${this.speedLimitKmh} KM/H`, 8, h - 10);

    if (target) {
      const over = target.spd > this.speedLimitKmh;
      ctx.fillStyle = over ? "#ef4444" : "#22c55e";
      const tag = over ? "OVERSPEED" : "OK";
      ctx.fillText(
        `TARGET: ${target.id} (${target.subtype}) | ${target.spd.toFixed(1)} KM/H [${tag}]`,
        118,
        h - 10
      );
    } else {
      ctx.fillStyle = "#94a3b8";
      ctx.fillText("RADAR: SCANNING LANE ZONE...", 118, h - 10);
    }
    ctx.restore();
  }

  captureFrame(latestState) {
    if (!this.recording) return;

    const now = performance.now();
    const dtMs = Math.min(100, Math.max(0, now - (this.lastFrameTime || now)));
    this.lastFrameTime = now;

    const sigStates = latestState?.signals?.INT_B?.states || {};
    const secTarget = (this.durationMs / 1000).toFixed(0);

    for (const side of ["north", "south", "east", "west"]) {
      if (this.sideDone[side]) continue;

      const isGreen = sigStates[`${side.toUpperCase()}_THRU`] === "GREEN";
      const rec = this.recorders[side];
      const ctx = this.contexts[side];

      if (isGreen) {
        this.offRenderer.render(this.scene, this.cameras[side]);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(this.offRenderer.domElement, 0, 0);
        this._drawPoliceOverlay(ctx, side, latestState, this.greenRecordedMs[side]);

        if (rec.state === "inactive") rec.start(100);
        else if (rec.state === "paused") rec.resume();

        this.greenRecordedMs[side] += dtMs;
        if (this.greenRecordedMs[side] >= this.durationMs) {
          this.sideDone[side] = true;
          if (rec.state !== "inactive") rec.stop();
        }
      } else {
        if (rec.state === "recording") rec.pause();
        // Live preview on canvas while recorder is paused/inactive (not written to MP4)
        this.offRenderer.render(this.scene, this.cameras[side]);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(this.offRenderer.domElement, 0, 0);
        this._drawPoliceOverlay(ctx, side, latestState, this.greenRecordedMs[side]);
        ctx.save();
        ctx.scale(this.width / 480, this.height / 270);
        ctx.fillStyle = "rgba(185, 28, 28, 0.85)";
        ctx.fillRect(140, 120, 200, 28);
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 12px Consolas, monospace";
        ctx.textAlign = "center";
        ctx.fillText("PAUSED • WAITING FOR GREEN", 240, 138);
        ctx.restore();
      }
    }

    const doneCount = Object.values(this.sideDone).filter(Boolean).length;
    const btn = document.getElementById("btn-capture-clips");
    if (btn) btn.textContent = `⏺ GREEN Rec (${doneCount}/4)`;
    const prog = ["north", "east", "south", "west"]
      .map(s => `${s[0].toUpperCase()}:${(Math.min(this.durationMs, this.greenRecordedMs[s]) / 1000).toFixed(1)}/${secTarget}s`)
      .join(" • ");
    document.getElementById("clips-status").textContent = `Recording only during GREEN per direction — ${prog}`;

    if (latestState) {
      this.telemetry.push({
        sim_time: latestState.sim_time,
        queues_int_b: latestState.metrics?.queues_by_int?.INT_B || {},
        dir_counts: latestState.metrics?.dir_counts || {},
        signal_phase: latestState.signals?.INT_B?.phase || "",
      });
    }

    if (doneCount === 4) {
      this.stopAndSave();
    }
  }

  async stopAndSave() {
    if (!this.recording) return;
    this.recording = false;
    const btn = document.getElementById("btn-capture-clips");
    if (btn) btn.textContent = "🎥 Record 4-Side Clips";
    document.getElementById("clips-status").textContent = "Encoding and saving 4 GREEN-phase police radar MP4 clips...";

    const dlBox = document.getElementById("clips-downloads");
    dlBox.innerHTML = "";

    const linksBySide = {};
    const stopPromises = Object.entries(this.recorders).map(async ([side, rec]) => {
      let blob = this.finishedBlobs[side];
      if (!blob) {
        if (this.sideDone[side] || rec.state !== "inactive") {
          if (rec.state !== "inactive") rec.stop();
          blob = await this._blobPromises[side];
        } else {
          return [side, null];
        }
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${side}.${this.recordedExt}`;
      a.className = "btn gold";
      a.textContent = `⬇ Download ${side.toUpperCase()}.${this.recordedExt}`;
      dlBox.appendChild(a);
      linksBySide[side] = a;

      const dataUrl = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onloadend = () => resolve(reader.result);
        reader.readAsDataURL(blob);
      });
      return [side, dataUrl];
    });

    const results = await Promise.all(stopPromises);
    const payload = { format: this.recordedExt, telemetry: this.telemetry };
    for (const [side, dataUrl] of results) {
      if (dataUrl) payload[side] = dataUrl;
    }

    const res = await postJSON("/api/save_clips", payload);
    if (res.ok) {
      if (res.urls) {
        for (const [side, dlUrl] of Object.entries(res.urls)) {
          if (linksBySide[side]) {
            // The file needs the signed-in session, which a plain link cannot send
            const file = await simFetch(dlUrl).catch(() => null);
            if (!file || !file.ok) continue;
            linksBySide[side].href = URL.createObjectURL(await file.blob());
            linksBySide[side].download = `${side}.mp4`;
            linksBySide[side].textContent = `⬇ Download ${side.toUpperCase()}.mp4`;
          }
        }
      }
      document.getElementById("clips-status").textContent =
        `Saved ${res.files.join(", ")} in simulator/data/clips/${res.clip_name}`;
      showToast("4-side police speed-cam MP4 clips saved!");
    } else {
      document.getElementById("clips-status").textContent =
        `Not saved on the server: ${res.msg || "unknown error"} (download buttons above still work).`;
    }
  }
}
