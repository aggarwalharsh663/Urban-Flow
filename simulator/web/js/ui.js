/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// UI Controller: Dashboard, Traffic Generator, Signal Matrix, Scenarios, Custom Builder, Comparison & Replay
const MOVEMENTS = [
  "NORTH_THRU", "NORTH_LEFT", "NORTH_RIGHT",
  "SOUTH_THRU", "SOUTH_LEFT", "SOUTH_RIGHT",
  "EAST_THRU",  "EAST_LEFT",  "EAST_RIGHT",
  "WEST_THRU",  "WEST_LEFT",  "WEST_RIGHT",
];

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.style.display = "block";
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { t.style.display = "none"; }, 2800);
}

function closeModals() {
  document.querySelectorAll(".modal-backdrop").forEach(m => m.classList.remove("open"));
}
document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", closeModals));

async function postJSON(url, data) {
  const res = await simFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

class UIController {
  constructor(player, city) {
    this.player = player;
    this.city = city;
    this.selectedInt = "INT_B";
    this.spawnEnabled = true;
    this._genSlidersBuilt = false;
    this._initBindings();
    this._buildMovementGrid();
    this._buildGenSliders();
    this._buildCustomBuilder();
    this._loadScenarios();
  }

  _initBindings() {
    // Camera mode buttons
    document.querySelectorAll("[data-cam]").forEach(btn => {
      btn.addEventListener("click", () => this.setCameraMode(btn.dataset.cam));
    });

    // Right panel tabs
    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        ["dash", "gen", "log"].forEach(t => {
          const el = document.getElementById(`tab-${t}`);
          if (el) el.style.display = btn.dataset.tab === t ? "block" : "none";
        });
      });
    });

    // Signal mode buttons
    document.querySelectorAll(".mode-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        await postJSON("/api/signal_mode", { mode: btn.dataset.mode });
        showToast(`Signal Mode: ${btn.dataset.mode.toUpperCase()}`);
      });
    });

    // Quick signal actions
    document.querySelectorAll("[data-sig-action]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const res = await postJSON("/api/signal_manual", { int_id: this.selectedInt, action: btn.dataset.sigAction });
        if (res.msg) showToast(res.msg);
      });
    });

    const intSel = document.getElementById("int-select");
    if (intSel) intSel.addEventListener("change", async (e) => {
      this.selectedInt = e.target.value;
      await postJSON("/api/select_junction", { int_id: this.selectedInt });
    });

    // Timing sliders (optional)
    [["cfg-ns", "s"], ["cfg-ew", "s"], ["cfg-yel", "s"], ["cfg-off", "s"], ["cfg-cyc", "s"]].forEach(([id, suf]) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("input", () => {
        document.getElementById(`val-${id}`).textContent = el.value + suf;
      });
    });

    const applyTimingBtn = document.getElementById("btn-apply-timing");
    if (applyTimingBtn) applyTimingBtn.addEventListener("click", async () => {
      await postJSON("/api/signal_mode", {
        fixed: {
          ns_green: +document.getElementById("cfg-ns").value,
          ew_green: +document.getElementById("cfg-ew").value,
          yellow: +document.getElementById("cfg-yel").value,
        },
        coordinated: {
          offset: +document.getElementById("cfg-off").value,
          cycle_length: +document.getElementById("cfg-cyc").value,
          green_duration: +document.getElementById("cfg-ns").value,
          yellow_duration: +document.getElementById("cfg-yel").value,
        },
      });
      showToast("Signal timing parameters updated");
    });

    const hudBtn = document.getElementById("btn-toggle-hud");
    if (hudBtn) hudBtn.addEventListener("click", () => {
      const lp = document.getElementById("left-panel");
      const rp = document.getElementById("right-panel");
      const hide = lp.style.display !== "none";
      lp.style.display = hide ? "none" : "flex";
      rp.style.display = hide ? "none" : "flex";
    });

    // Emergency dispatch
    document.getElementById("btn-spawn-emg").addEventListener("click", async () => {
      const subtype = document.getElementById("emg-type").value;
      const approach = document.getElementById("emg-dir").value;
      const res = await postJSON("/api/spawn_emergency", { subtype, approach, turn: "STRAIGHT" });
      showToast(res.ok ? `Dispatched ${subtype} (${res.id}) from ${approach}` : "Spawn blocked");
    });

    // Presets
    document.querySelectorAll(".preset-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        document.querySelectorAll(".preset-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const res = await postJSON("/api/generator", { preset: btn.dataset.preset });
        if (res.generator) this._syncGenSliders(res.generator.rates);
        showToast(`Traffic preset: ${btn.dataset.preset.toUpperCase()}`);
      });
    });

    document.getElementById("btn-toggle-spawn").addEventListener("click", async (e) => {
      this.spawnEnabled = !this.spawnEnabled;
      e.target.textContent = this.spawnEnabled ? "Pause Spawn" : "Resume Spawn";
      await postJSON("/api/generator", { enabled: this.spawnEnabled });
    });

    // Sim controls
    document.getElementById("btn-pause").addEventListener("click", () => this.togglePause());
    document.getElementById("speed-select").addEventListener("change", (e) => {
      postJSON("/api/sim_control", { speed_mult: +e.target.value });
    });
    document.getElementById("btn-restart").addEventListener("click", () => {
      postJSON("/api/sim_control", { restart: true });
      showToast("Scenario restarted");
    });
    const dnBtn = document.getElementById("btn-daynight");
    if (dnBtn) dnBtn.addEventListener("click", () => {
      this.city.isNight = !this.city.isNight;
      postJSON("/api/sim_control", { time_of_day: this.city.isNight ? 22.0 : 13.5 });
    });
    const wBtn = document.getElementById("btn-weather");
    if (wBtn) wBtn.addEventListener("click", () => {
      this.city.isRain = !this.city.isRain;
      postJSON("/api/sim_control", { weather: this.city.isRain ? "rain" : "clear" });
    });

    // Modals
    document.getElementById("btn-scenarios").addEventListener("click", () => {
      document.getElementById("modal-scenarios").classList.add("open");
    });
    const custBtn = document.getElementById("btn-custom");
    if (custBtn) custBtn.addEventListener("click", () => {
      document.getElementById("modal-custom").classList.add("open");
    });
    const cmpBtn = document.getElementById("btn-compare");
    if (cmpBtn) cmpBtn.addEventListener("click", () => this.openCompareModal());

    // Replay
    const repBtn = document.getElementById("btn-replay");
    if (repBtn) repBtn.addEventListener("click", async () => {
      await postJSON("/api/sim_control", { replay: "start" });
      document.getElementById("replay-bar").classList.add("active");
      showToast("Replay started");
    });
    document.getElementById("rep-play").addEventListener("click", () => this.togglePause());
    document.getElementById("rep-scrub").addEventListener("input", (e) => {
      postJSON("/api/sim_control", { replay: "seek", idx: +e.target.value });
    });
    document.getElementById("rep-exit").addEventListener("click", async () => {
      await postJSON("/api/sim_control", { replay: "stop", paused: false });
      document.getElementById("replay-bar").classList.remove("active");
    });

    // Export & SUMO
    document.getElementById("btn-export-now").addEventListener("click", async () => {
      const res = await postJSON("/api/export", {});
      document.getElementById("export-result-msg").textContent =
        res.ok ? `Exported ${res.files.join(" & ")} to simulator/data/results` : `Export failed: ${res.msg}`;
    });
    document.getElementById("btn-sumo-gen").addEventListener("click", async () => {
      const res = await postJSON("/api/sumo_generate", {});
      document.getElementById("export-result-msg").textContent =
        res.ok ? `Generated ${res.config_name} in simulator/data/sumo` : `Export failed: ${res.msg}`;
    });
  }

  setCameraMode(cam) {
    this.player.setMode(cam);
    document.querySelectorAll("[data-cam]").forEach(b => b.classList.toggle("active", b.dataset.cam === cam));
    if (cam === "top") showToast("Traffic Control Mode: Overhead View (WASD pan, Scroll zoom)");
  }

  togglePause() {
    this._paused = !this._paused;
    postJSON("/api/sim_control", { paused: this._paused });
    document.getElementById("btn-pause").textContent = this._paused ? "▶ Resume (P)" : "⏸ Pause (P)";
  }

  _buildMovementGrid() {
    const grid = document.getElementById("movement-grid");
    if (!grid) return;
    grid.innerHTML = "";
    for (const m of MOVEMENTS) {
      const btn = document.createElement("button");
      btn.className = "sig-btn";
      btn.dataset.mov = m;
      const short = m.replace("NORTH_", "N ").replace("SOUTH_", "S ").replace("EAST_", "E ").replace("WEST_", "W ")
        .replace("THRU", "STR").replace("LEFT", "LFT").replace("RIGHT", "RGT");
      btn.innerHTML = `<span>${short}</span><span class="dot RED" id="dot-${m}"></span>`;
      btn.addEventListener("click", async () => {
        const dot = document.getElementById(`dot-${m}`);
        const cur = dot.classList.contains("GREEN") ? "GREEN" : "RED";
        const next = cur === "GREEN" ? "RED" : "GREEN";
        const res = await postJSON("/api/signal_manual", { int_id: this.selectedInt, movement: m, color: next });
        showToast(res.msg);
      });
      grid.appendChild(btn);
    }
  }

  _buildGenSliders() {
    const container = document.getElementById("gen-sliders");
    container.innerHTML = "";
    const dirs = ["NORTH", "SOUTH", "EAST", "WEST"];
    const classes = [["CAR", "Cars"], ["BIKE", "Bikes"], ["TRUCK", "Trucks"], ["BUS", "Buses"], ["EMERGENCY", "Emerg"]];
    for (const d of dirs) {
      const blk = document.createElement("div");
      blk.className = "dir-block";
      blk.innerHTML = `<div class="dir-header"><span>${d} (veh/min)</span></div>`;
      for (const [cls, label] of classes) {
        const row = document.createElement("div");
        row.className = "slider-row";
        row.innerHTML = `
          <span>${label}</span>
          <input type="range" min="0" max="${cls === "CAR" ? 120 : 60}" step="${cls === "EMERGENCY" ? 0.5 : 1}" value="10" data-dir="${d}" data-cls="${cls}">
          <span class="slider-val" id="gval-${d}-${cls}">10</span>
        `;
        const inp = row.querySelector("input");
        inp.addEventListener("input", () => {
          document.getElementById(`gval-${d}-${cls}`).textContent = inp.value;
          postJSON("/api/generator", { rates: { [d]: { [cls]: +inp.value } } });
        });
        blk.appendChild(row);
      }
      container.appendChild(blk);
    }
    this._genSlidersBuilt = true;
  }

  _syncGenSliders(rates) {
    if (!rates || !this._genSlidersBuilt) return;
    for (const [d, cmap] of Object.entries(rates)) {
      for (const [cls, val] of Object.entries(cmap)) {
        const inp = document.querySelector(`input[data-dir="${d}"][data-cls="${cls}"]`);
        const lbl = document.getElementById(`gval-${d}-${cls}`);
        if (inp && document.activeElement !== inp) inp.value = val;
        if (lbl) lbl.textContent = val;
      }
    }
  }

  _buildCustomBuilder() {
    const body = document.getElementById("custom-builder-body");
    let html = `<div class="scenario-grid" style="grid-template-columns:repeat(2,1fr);">`;
    for (const d of ["NORTH", "SOUTH", "EAST", "WEST"]) {
      html += `<div class="dir-block"><div class="dir-header"><span>${d} (veh/min)</span></div>`;
      for (const [cls, def] of [["CAR", 40], ["BIKE", 20], ["TRUCK", 8], ["BUS", 4]]) {
        html += `<div class="slider-row"><span>${cls}</span><input type="number" id="cust-${d}-${cls}" value="${def}" min="0" max="150" style="background:#0f172a;color:#fff;border:1px solid var(--border);border-radius:4px;padding:3px 6px;"><span>/m</span></div>`;
      }
      html += `</div>`;
    }
    html += `</div>
    <div style="display:flex;gap:16px;margin-top:10px;flex-wrap:wrap;align-items:center;">
      <div>
        <div class="stat-label">Signal Mode</div>
        <select id="cust-mode" class="btn" style="background:#0f172a;margin-top:4px;">
          <option value="fixed" selected>Fixed</option>
          <option value="coordinated">Coordinated</option>
        </select>
      </div>
      <div>
        <div class="stat-label">Emergency Vehicle</div>
        <div class="pill-group" style="margin-top:4px;">
          <input type="checkbox" id="cust-emg-en" checked>
          <select id="cust-emg-type" class="btn" style="background:#0f172a;">
            <option value="Ambulance">Ambulance</option>
            <option value="Fire Truck">Fire Truck</option>
            <option value="Police">Police</option>
          </select>
          <input type="number" id="cust-emg-cnt" value="1" min="1" max="5" style="width:48px;background:#0f172a;color:#fff;border:1px solid var(--border);border-radius:4px;padding:4px;">
          <select id="cust-emg-dir" class="btn" style="background:#0f172a;">
            <option value="SOUTH">South</option><option value="NORTH">North</option><option value="EAST">East</option><option value="WEST">West</option>
          </select>
        </div>
      </div>
    </div>`;
    body.innerHTML = html;

    document.getElementById("btn-start-custom").addEventListener("click", async () => {
      const rates = {};
      for (const d of ["NORTH", "SOUTH", "EAST", "WEST"]) {
        rates[d] = {
          CAR: +document.getElementById(`cust-${d}-CAR`).value,
          BIKE: +document.getElementById(`cust-${d}-BIKE`).value,
          TRUCK: +document.getElementById(`cust-${d}-TRUCK`).value,
          BUS: +document.getElementById(`cust-${d}-BUS`).value,
          EMERGENCY: 0,
        };
      }
      const custom = {
        signal_mode: document.getElementById("cust-mode").value,
        rates,
        emergency: document.getElementById("cust-emg-en").checked ? {
          subtype: document.getElementById("cust-emg-type").value,
          count: +document.getElementById("cust-emg-cnt").value,
          direction: document.getElementById("cust-emg-dir").value,
        } : null,
      };
      await postJSON("/api/scenario", { scenario: "custom", custom });
      closeModals();
      showToast("Custom Scenario Started!");
    });
  }

  async _loadScenarios() {
    const res = await simFetch("/api/scenarios");
    const data = await res.json();
    const grid = document.getElementById("scenario-grid");
    grid.innerHTML = "";
    for (const [id, sc] of Object.entries(data.scenarios)) {
      const card = document.createElement("div");
      card.className = "scenario-card";
      card.innerHTML = `<h4>${escapeHtml(sc.name)}</h4><p>${escapeHtml(sc.description)}</p>`;
      card.addEventListener("click", async () => {
        if (id === "custom") {
          closeModals();
          document.getElementById("modal-custom").classList.add("open");
          return;
        }
        await postJSON("/api/scenario", { scenario: id });
        closeModals();
        showToast(`Loaded: ${sc.name}`);
      });
      grid.appendChild(card);
    }
  }

  async openCompareModal() {
    document.getElementById("modal-compare").classList.add("open");
    const sumo = await (await simFetch("/api/sumo_status")).json();
    document.getElementById("sumo-status-text").textContent = sumo.available
      ? "SUMO/TraCI Ready"
      : "SUMO binary not found (using modular engine)";
  }

  updateFromState(state, nearestVeh) {
    if (!state) return;
    this._paused = state.paused;

    if (state.corridor && Array.isArray(state.corridor.corridor_order)) {
      const orderKey = state.corridor.corridor_order.join(",");
      if (orderKey !== this._lastCorridorOrderKey) {
        this._lastCorridorOrderKey = orderKey;
        const intSel = document.getElementById("int-select");
        if (intSel) {
          intSel.innerHTML = state.corridor.corridor_order
            .map(iid => `<option value="${escapeHtml(iid)}">${escapeHtml(iid)}</option>`)
            .join("");
          if (!state.corridor.corridor_order.includes(this.selectedInt)) {
            this.selectedInt = state.corridor.corridor_order[0] || "INT_B";
          }
          intSel.value = this.selectedInt;
        }
      }
    }
    if (state.selected_junction && state.selected_junction !== this._lastRemoteSelectedInt) {
      this._lastRemoteSelectedInt = state.selected_junction;
      this.selectedInt = state.selected_junction;
      const intSel = document.getElementById("int-select");
      if (intSel) intSel.value = this.selectedInt;
    }

    const mins = String(Math.floor(state.sim_time / 60)).padStart(2, "0");
    const secs = String(Math.floor(state.sim_time % 60)).padStart(2, "0");
    document.getElementById("sim-clock").textContent = `${mins}:${secs}`;
    document.getElementById("hud-scenario-label").textContent =
      `Scenario: ${state.scenario.replace(/_/g, " ").toUpperCase()} • ${state.signal_mode.toUpperCase()}`;

    document.querySelectorAll(".mode-btn").forEach(b => b.classList.toggle("active", b.dataset.mode === state.signal_mode));

    // Selected intersection signals
    const sig = state.signals?.[this.selectedInt];
    if (sig) {
      document.getElementById("sig-phase").textContent = sig.phase;
      document.getElementById("sig-rem").textContent = `${sig.remaining}s`;
      for (const m of MOVEMENTS) {
        const dot = document.getElementById(`dot-${m}`);
        if (dot) dot.className = `dot ${sig.states[m] || "RED"}`;
      }
      const emgBox = document.getElementById("emergency-alert-box");
      if (sig.emergency && sig.emergency_banner) {
        emgBox.style.display = "block";
        emgBox.innerHTML = `<b>🚑 EMERGENCY PRIORITY (${escapeHtml(sig.emergency_banner.approach)})</b><br>${escapeHtml(sig.emergency_banner.subtype)} (${escapeHtml(sig.emergency_banner.vehicle_id)}) • ETA: <b>${escapeHtml(sig.emergency_banner.eta)}s</b>`;
      } else {
        emgBox.style.display = "none";
      }
    }

    // Metrics
    const m = state.metrics || {};
    document.getElementById("m-total").textContent = `${m.total_active ?? 0} / ${m.total_vehicles ?? 0}`;
    document.getElementById("m-tput").textContent = `${m.throughput ?? 0} /hr`;
    document.getElementById("m-avgd").textContent = `${m.avg_delay ?? 0}s`;
    document.getElementById("m-maxd").textContent = `${m.max_delay ?? 0}s`;
    document.getElementById("m-avgq").textContent = `${m.avg_queue ?? 0}`;
    document.getElementById("m-maxq").textContent = `${m.max_queue ?? 0}`;
    document.getElementById("m-stops").textContent = `${m.stopped_now ?? 0} / ${m.total_stops ?? 0}`;
    document.getElementById("m-dens").textContent = `${m.density ?? 0} /km`;

    const c = m.counts || {};
    const w = m.avg_wait_by_class || {};
    document.getElementById("class-breakdown").innerHTML =
      `Cars: <b>${c.CAR || 0}</b> (${w.CAR || 0}s) • Bikes: <b>${c.BIKE || 0}</b> (${w.BIKE || 0}s)<br>` +
      `Trucks: <b>${c.TRUCK || 0}</b> (${w.TRUCK || 0}s) • Buses: <b>${c.BUS || 0}</b> (${w.BUS || 0}s) • Emerg: <b>${c.EMERGENCY || 0}</b> (${w.EMERGENCY || 0}s)`;

    const qb = m.queues_by_int?.INT_B || {};
    const dc = m.dir_counts || {};
    document.getElementById("dir-queues").innerHTML =
      `N: Q=<b>${qb.NORTH || 0}</b> (Act ${dc.NORTH || 0}) | S: Q=<b>${qb.SOUTH || 0}</b> (Act ${dc.SOUTH || 0})<br>` +
      `E: Q=<b>${qb.EAST || 0}</b> (Act ${dc.EAST || 0}) | W: Q=<b>${qb.WEST || 0}</b> (Act ${dc.WEST || 0})`;

    document.getElementById("emg-compare").innerHTML =
      `Normal Avg Travel: <b>${m.normal_travel_time || 0}s</b> vs Emergency Priority: <b style="color:var(--green)">${m.emergency_travel_time || 0}s</b>`;

    // Event log
    const logEl = document.getElementById("event-log");
    if (state.event_log) {
      logEl.innerHTML = state.event_log.slice().reverse().map(e =>
        `<div class="log-item"><span class="log-time">[${escapeHtml(e.t)}]</span>${escapeHtml(e.msg)}</div>`
      ).join("");
    }

    // Generator sync
    if (state.generator) this._syncGenSliders(state.generator.rates);

    // Replay UI
    const repBar = document.getElementById("replay-bar");
    if (state.replay_mode) {
      repBar.classList.add("active");
      const scrub = document.getElementById("rep-scrub");
      scrub.max = Math.max(1, state.replay_total - 1);
      scrub.value = state.replay_idx;
      document.getElementById("rep-label").textContent = `${state.replay_idx}/${state.replay_total}`;
    }

    // Comparison table
    const comp = state.comparison || {};
    const modes = ["fixed", "coordinated"];
    const bestDelay = Math.min(...modes.map(md => comp[md]?.avg_delay ?? 9999));
    let th = `<tr><th>Metric</th><th>FIXED</th><th>COORDINATED</th></tr>`;
    const rows = [
      ["Avg Delay (s)", "avg_delay"],
      ["Queue Length", "avg_queue"],
      ["Total Stops", "stops"],
      ["Throughput (/hr)", "throughput"],
    ];
    for (const [label, key] of rows) {
      th += `<tr><td>${label}</td>`;
      for (const md of modes) {
        const val = comp[md]?.[key];
        const isBest = key === "avg_delay" && val !== undefined && val === bestDelay;
        th += `<td class="${isBest ? "best-cell" : ""}">${val ?? "—"}</td>`;
      }
      th += `</tr>`;
    }
    document.getElementById("comp-table").innerHTML = th;

    // Vehicle Inspector
    const insp = document.getElementById("inspector-body");
    if (nearestVeh) {
      insp.innerHTML = `
        <b>Vehicle ID:</b> ${nearestVeh.id} &nbsp;|&nbsp; <b>Type:</b> ${nearestVeh.subtype}<br>
        <b>Speed:</b> ${nearestVeh.spd} km/h &nbsp;|&nbsp; <b>From:</b> ${nearestVeh.approach}<br>
        <b>Status:</b> ${nearestVeh.st} &nbsp;|&nbsp; <b>Wait Time:</b> ${nearestVeh.wt}s
      `;
    } else {
      insp.textContent = "Walk near any vehicle (or hover in Traffic Control) to inspect telemetry.";
    }
  }
}
