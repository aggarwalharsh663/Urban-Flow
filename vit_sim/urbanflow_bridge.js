/* Urban Flow <-> VIT campus simulation bridge.
 * Loaded only with ?urbanflow=1 (the simulation embedded in the Urban Flow app).
 *   sim -> app : what every signalised approach sees (vehicles, waiting time), light states, network metrics
 *   app -> sim : which approach gets green and for how long, for every junction
 * The simulation enforces minimum green, yellow and all-red itself, and drops back to its
 * fixed timers if the app stops answering.
 */
(function () {
  const E = window.__simUFEnv;
  if (!E) { console.error('[UrbanFlow] simulation hooks missing'); return; }
  const { THREE, scene, camera, veh, edges, tlsNodes, sigState, greenT, ambNear } = E;

  const DETECT_M = 90;      // detector zone length on each approach
  const WINDOW_S = 60;      // rolling metrics window, in simulated seconds
  const LINK_LOST_S = 8;    // real seconds without a command before falling back
  const REPORT_S = 0.6;     // real seconds between reports to the app

  document.body.classList.add('uf');
  const css = document.createElement('style');
  css.textContent = `
  body.uf #title,body.uf #stats,body.uf #help,body.uf .tag.j,body.uf #jcRec{display:none!important}
  body.uf #dock .grp:nth-child(2),body.uf #dock .grp:nth-child(4),body.uf #dock .grp:nth-child(5)>:not(#qual){display:none}
  #ufBanner{top:14px;left:14px;padding:10px 14px;display:flex;align-items:center;gap:12px;font:600 13px 'Chakra Petch',sans-serif;border-left:5px solid var(--r)}
  #ufBanner b{display:block;font-size:17px;line-height:1.15}
  #ufBanner span{color:var(--dim)}
  #ufBanner.on{border-left-color:var(--g)}
  #ufBanner.lost{border-left-color:var(--y)}
  .ufTag{position:absolute;left:0;top:0;display:none;align-items:center;gap:6px;padding:3px 8px;border-radius:6px;white-space:nowrap;
    font:700 12px 'Chakra Petch',sans-serif;color:#fff;background:rgba(8,12,18,.84);border:1px solid rgba(255,255,255,.22);font-variant-numeric:tabular-nums;will-change:transform}
  .ufTag i{width:10px;height:10px;border-radius:50%;flex:none}
  .ufTag em{font-style:normal;color:#cfd8e2;font-weight:600}
  body.ufFar .tag{display:none!important}
  #ufKey{display:flex;gap:10px;margin-top:4px;font-size:12px}
  #ufKey i{display:inline-block;width:14px;height:5px;margin-right:5px;vertical-align:middle}
  body:not(.ufFar) #ufKey{display:none}
  .ufTag.on{border-color:var(--g)}
  .ufTag.emg{border-color:var(--r);box-shadow:0 0 0 2px var(--r)}`;
  document.head.appendChild(css);

  const banner = document.createElement('div');
  banner.id = 'ufBanner'; banner.className = 'panel'; banner.setAttribute('role', 'status');
  document.body.appendChild(banner);
  const tagLayer = document.getElementById('labels');

  // An approach road is often drawn as several short edges: follow it upstream to cover the whole detector zone.
  function detectorZone(e) {
    const zone = [{ e, ahead: 0 }], seen = new Set([e]);
    let cur = e, ahead = e.seg;
    while (ahead < DETECT_M) {
      const n = cur.from;
      if (n.ctl) break;
      const up = n.inc.filter(x => x !== cur.rev && !seen.has(x));
      if (up.length !== 1) break;
      ahead += n.jr * 2;
      zone.push({ e: up[0], ahead });
      ahead += up[0].seg; seen.add(up[0]); cur = up[0];
    }
    return zone;
  }

  const junctions = tlsNodes.map((n, i) => {
    const el = document.createElement('div');
    el.className = 'ufTag'; el.innerHTML = '<i></i><b></b><em></em>';
    tagLayer.appendChild(el);
    return {
      n, el, id: n.id, name: n.name || 'Junction ' + (i + 1),
      pos: new THREE.Vector3(n.x, 9, n.z),
      approaches: n.ctl.appr.map(e => ({
        e, zone: detectorZone(e), wait: 0,
        // compass bearing of the side the traffic comes FROM (map: +x east, +z south)
        from: (Math.atan2(-e.ux, e.uz) * 180 / Math.PI + 360) % 360
      })),
      cmd: null
    };
  });
  const byId = new Map(junctions.map(j => [j.id, j]));

  // Queue colour painted on each approach road, so congestion is readable from above.
  const QUEUE = [0x33e27a, 0xffc233, 0xff4b4b];
  for (const j of junctions) for (const a of j.approaches) {
    a.mat = new THREE.MeshBasicMaterial({ color: QUEUE[0], transparent: true, opacity: 0.9, depthTest: false, depthWrite: false, fog: false });
    a.strips = [];
    for (const z of a.zone) {
      const len = Math.min(z.e.seg, DETECT_M - z.ahead);
      if (len < 2) continue;
      const m = new THREE.Mesh(new THREE.PlaneGeometry(9, len), a.mat);
      const d = z.e.j0 + z.e.seg - len / 2, o = z.e.oneway ? 0 : 3.5;
      m.geometry.rotateX(-Math.PI / 2);
      m.position.set(z.e.from.x + z.e.ux * d + z.e.lx * o, 1.2, z.e.from.z + z.e.uz * d + z.e.lz * o);
      m.rotation.y = z.e.yaw; m.renderOrder = 5; m.visible = false;
      scene.add(m); a.strips.push(m);
    }
  }
  let far = null;
  function drawQueues() {
    const f = camera.position.y > 200;
    if (f !== far) {
      far = f; document.body.classList.toggle('ufFar', f);
      for (const j of junctions) for (const a of j.approaches) for (const m of a.strips) m.visible = f;
    }
    if (f) for (const j of junctions) for (const a of j.approaches) {
      const q = readApproach(a).stopped;
      a.mat.color.setHex(QUEUE[q >= 5 ? 2 : q >= 2 ? 1 : 0]);
    }
  }

  let active = false, lost = false, sinceCmd = 0, sinceReport = 0, sampleT = 0;
  let samples = [], measured = 0;

  const post = msg => { if (window.parent !== window) window.parent.postMessage({ source: 'vit-sim', ...msg }, location.origin); };

  function engage(j) {
    const s = j.n.ctl;
    if (s.uf) return;
    const st = sigState(s.appr[s.p]), g = greenT(s.appr[s.p]);
    s.uf = { st: st === 'R' ? 'A' : st, next: (s.p + 1) % s.appr.length, want: null };
    if (st === 'Y') s.t -= g; else if (st === 'R') s.t = 0;
  }
  function release(j) {                       // hand back to the fixed timer without skipping the yellow
    const s = j.n.ctl, u = s.uf;
    if (!u) return;
    const g = greenT(s.appr[s.p]);
    s.t = u.st === 'G' ? Math.min(s.t, g) : u.st === 'Y' ? g + s.t : g + 3;
    s.uf = null; j.cmd = null;
  }
  function resetMetrics() { samples = []; measured = 0; }

  function setActive(on) {
    if (on === active) return;
    active = on; lost = false; sinceCmd = 0;
    if (!on) junctions.forEach(release);
    resetMetrics(); drawBanner(); report();
  }

  function applyCommands(list) {
    if (!active || !Array.isArray(list)) return;
    let used = 0;
    for (const c of list) {
      const j = c && byId.get(c.id);
      if (!j || !Number.isInteger(c.approach) || c.approach < 0 || c.approach >= j.n.ctl.appr.length) continue;
      engage(j); used++;
      const s = j.n.ctl;
      if (s.uf.st === 'G') s.uf.want = c.approach;
      j.cmd = { green: Number(c.green_seconds) || 0, emergency: !!c.emergency };
    }
    if (used) { sinceCmd = 0; if (lost) { lost = false; resetMetrics(); } }
  }

  function readApproach(a) {
    let vehicles = 0, stopped = 0, wait = 0;
    for (const z of a.zone) for (const lane of z.e.occ) for (const v of lane) {
      const d = z.ahead + z.e.seg - v.s;
      if (v.s > z.e.seg || d > DETECT_M) continue;
      vehicles++;
      if (v.v < 0.5) { stopped++; wait = Math.max(wait, v.wait); }
    }
    return { from_deg: Math.round(a.from), vehicles, stopped, wait_seconds: Math.round(wait), emergency: ambNear(a.e), light: sigState(a.e) };
  }

  function sample() {
    let speed = 0, waiting = 0, waitSum = 0;
    for (const v of veh) { speed += v.v; if (v.v < 0.3) { waiting++; waitSum += v.wait; } }
    samples.push({ t: E.getSimT(), speed: speed / Math.max(1, veh.length) * 3.6, waiting, wait: waiting ? waitSum / waiting : 0, done: E.getDone(), gaveUp: E.getGaveUp() });
    while (samples.length > WINDOW_S + 1) samples.shift();
    measured++;
  }
  function metrics() {
    if (samples.length < 2) return null;
    const avg = k => samples.reduce((a, s) => a + s[k], 0) / samples.length;
    const a = samples[0], b = samples[samples.length - 1], mins = Math.max(1e-6, (b.t - a.t) / 60);
    return { seconds: measured, vehicles: veh.length, speed_kmh: avg('speed'), waiting: avg('waiting'), wait_seconds: avg('wait'),
      trips_per_min: (b.done - a.done) / mins, stuck_per_min: (b.gaveUp - a.gaveUp) / mins };
  }

  function report() {
    post({
      type: 'state', active, link_lost: lost, controlled: junctions.filter(j => j.n.ctl.uf).length, total: junctions.length, metrics: metrics(),
      junctions: junctions.map(j => {
        const s = j.n.ctl;
        return { id: j.id, name: j.name, current: s.p, phase: s.uf ? s.uf.st : sigState(s.appr[s.p]) === 'R' ? 'A' : sigState(s.appr[s.p]),
          elapsed: +s.t.toFixed(1), approaches: j.approaches.map(readApproach) };
      })
    });
  }

  const KEY = '<div id="ufKey"><span><i style="background:#33e27a"></i>0-1 stopped</span><span><i style="background:#ffc233"></i>2-4</span><span><i style="background:#ff4b4b"></i>5 or more</span></div>';
  function drawBanner() {
    const n = junctions.filter(j => j.n.ctl.uf).length;
    const cls = 'panel' + (lost ? ' lost' : active ? ' on' : '');
    const html = lost ? '<div><b>Link to Urban Flow lost</b><span>Lights are back on fixed timers</span></div>'
      : active ? `<div><b>Urban Flow is on</b><span>${n} of ${junctions.length} junctions automated</span></div>`
        : `<div><b>Fixed timers</b><span>${junctions.length} junctions, lights ignore the traffic</span></div>`;
    if (banner.className !== cls) banner.className = cls;
    if (banner._h !== html) { banner._h = html; banner.innerHTML = html.replace(/<\/div>$/, KEY + '</div>'); }
  }

  const v3 = new THREE.Vector3(), COL = { G: '#33e27a', Y: '#ffc233', R: '#ff4b4b' };
  function drawTags() {
    const hide = E.getMode() === 'map' || E.getMode() === 'juncam';
    for (const j of junctions) {
      const d = camera.position.distanceTo(j.pos);
      v3.copy(j.pos).project(camera);
      const vis = !hide && v3.z < 1 && Math.abs(v3.x) < 1 && Math.abs(v3.y) < 1 && d < 2200;
      if (vis !== j.vis) { j.vis = vis; j.el.style.display = vis ? 'flex' : 'none'; }
      if (!vis) continue;
      j.el.style.transform = `translate(${((v3.x + 1) / 2 * innerWidth).toFixed(1)}px,${((1 - v3.y) / 2 * innerHeight).toFixed(1)}px) translate(-50%,-100%)`;
      const s = j.n.ctl, st = sigState(s.appr[s.p]), left = s.uf ? (j.cmd && st === 'G' ? Math.max(0, Math.ceil(j.cmd.green - s.t)) : null)
        : st === 'G' ? Math.max(0, Math.ceil(greenT(s.appr[s.p]) - s.t)) : null;
      const near = d < 420, key = st + left + near + !!s.uf + (j.cmd && j.cmd.emergency);
      if (key === j.key) continue;
      j.key = key;
      j.el.className = 'ufTag' + (s.uf ? ' on' : '') + (j.cmd && j.cmd.emergency ? ' emg' : '');
      j.el.children[0].style.background = COL[st];
      j.el.children[1].textContent = left == null ? '' : s.uf && left === 0 ? 'held' : left + 's';
      j.el.children[2].textContent = near ? j.name.replace(/ jn$/, '') : '';
    }
  }

  // called by the simulation's main loop every frame
  window.__ufTick = function (dt, rdt) {
    sampleT += dt; if (sampleT >= 1) { sampleT %= 1; sample(); }
    if (active && !lost) {
      sinceCmd += rdt;
      if (sinceCmd > LINK_LOST_S) { lost = true; junctions.forEach(release); resetMetrics(); }
    }
    sinceReport += rdt; if (sinceReport >= REPORT_S) { sinceReport = 0; report(); drawBanner(); drawQueues(); }
    drawTags();
  };

  function focus(id) {
    const j = byId.get(id);
    if (!j) return;
    if (E.getMode() === 'juncam') { E.showJunction(j.n); return; }
    if (E.getMode() !== 'orbit') E.setCam('orbit');
    E.orbT.tgt.set(j.n.x, 0, j.n.z); E.orbT.dist = 130; E.orbT.ph = 0.85;
  }
  function overview() {
    if (E.getMode() !== 'orbit') E.setCam('orbit');
    let x0 = 1e9, x1 = -1e9, z0 = 1e9, z1 = -1e9;
    for (const j of junctions) { x0 = Math.min(x0, j.n.x); x1 = Math.max(x1, j.n.x); z0 = Math.min(z0, j.n.z); z1 = Math.max(z1, j.n.z); }
    E.orbT.tgt.set((x0 + x1) / 2, 0, (z0 + z1) / 2); E.orbT.dist = 1050; E.orbT.ph = 0.8; E.orbT.th = 0;
  }

  addEventListener('message', ev => {
    if (ev.origin !== location.origin || ev.source !== window.parent || !ev.data || ev.data.source !== 'urban-flow') return;
    const m = ev.data;
    if (m.type === 'mode') setActive(!!m.active);
    else if (m.type === 'commands') applyCommands(m.commands);
    else if (m.type === 'focus') focus(m.id);
    else if (m.type === 'overview') overview();
    else if (m.type === 'pause') window.__simPaused = !!m.paused;
    else if (m.type === 'hello') { post({ type: 'ready', total: junctions.length }); report(); }
  });

  window.__uf = { setActive, applyCommands, metrics, junctions, focus, overview };
  // start on Low so signals and traffic stay smooth on laptop graphics; the menu can raise it
  document.getElementById('qual').value = 'low'; E.setQuality('low');
  dispatchEvent(new Event('resize')); // the frame may have changed size while loading
  overview(); drawBanner(); post({ type: 'ready', total: junctions.length });
})();
