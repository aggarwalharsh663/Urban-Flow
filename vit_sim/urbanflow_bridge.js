/* Urban Flow <-> VIT campus simulation bridge.
 * Loaded only with ?urbanflow=1 (the simulation embedded in the Urban Flow app).
 *   sim -> app : what every signalised approach sees (vehicles, waiting time), light states, network metrics
 *   app -> sim : which approach gets green and for how long, for every junction
 *   cameras    : each approach has a camera at the traffic light. Its pictures go to the app, which judges
 *                them; a junction with a camera that cannot be trusted runs on its fixed timer.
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
  const CAMERA_M = 30;      // length of the counting area the camera watches behind the stop line
  const PATROL_S = 1.5;     // real seconds between camera checks (one camera at a time)
  const GREEN_PATH_M = 220; // junctions this far ahead of an ambulance prepare for it
  const session = 's' + Date.now().toString(36) + Math.floor(Math.random() * 1e6).toString(36);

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
  .ufTag.fault{border-color:var(--y);box-shadow:0 0 0 2px var(--y)}
  .ufZone{position:absolute;inset:0;width:100%;height:100%}
  .ufZone polygon{fill:rgba(255,212,0,.14);stroke:#ffd400;stroke-width:2;vector-effect:non-scaling-stroke}
  .ufCount{position:absolute;left:10px;top:34px;padding:3px 8px;border-radius:4px;background:#ffd400;color:#111;font:700 13px 'Chakra Petch',sans-serif}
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
  // The counting area on the ground: this road's own lanes, from the stop line backwards. Parking, footpath,
  // the opposite side and the other roads are outside it.
  function countingArea(a) {
    const left = [], right = [];
    for (const z of a.zone) {
      if (z.ahead >= CAMERA_M) break;
      const e = z.e, lw = e.isSub3 ? 2.85 : E.LW, lo = (e.oneway ? -e.lanes * lw / 2 : 0) - 0.2, hi = (e.oneway ? e.lanes * lw / 2 : e.lanes * lw) + 0.3;
      const front = z.ahead === 0 ? e.seg + 1 : e.seg, back = Math.max(0, e.seg - (CAMERA_M - z.ahead));
      for (const s of [front, back]) {
        const x = e.from.x + e.ux * (e.j0 + s), y = e.from.z + e.uz * (e.j0 + s);
        left.push([x + e.lx * hi, y + e.lz * hi]); right.push([x + e.lx * lo, y + e.lz * lo]);
      }
    }
    return left.concat(right.reverse());
  }
  function lookPoint(a) { // 9 m behind the stop line, following the road
    for (const z of a.zone) if (z.ahead + z.e.seg >= 9 || z === a.zone[a.zone.length - 1]) {
      const e = z.e, s = Math.max(0, e.seg - Math.max(0, 9 - z.ahead)), lo = e.oneway ? 0 : e.lanes * E.LW / 2;
      return [e.from.x + e.ux * (e.j0 + s) + e.lx * lo, e.from.z + e.uz * (e.j0 + s) + e.lz * lo];
    }
  }
  const cameras = [], byEdge = new Map();
  for (const j of junctions) j.approaches.forEach((a, i) => {
    a.camera = `${j.id}:${i}`; a.area = countingArea(a); a.look = lookPoint(a); a.fault = null;
    cameras.push(a); byEdge.set(a.e, a);
  });
  const byCamera = new Map(cameras.map(a => [a.camera, a]));
  const p3 = new THREE.Vector3();
  const areaOnPicture = (a, cam) => a.area.map(([x, z]) => { p3.set(x, 0.05, z).project(cam); return [(p3.x + 1) / 2, (1 - p3.y) / 2]; });
  const waitingIn = a => { // the true number inside the counting area, to compare with the camera
    let n = 0;
    for (const z of a.zone) for (const lane of z.e.occ) for (const v of lane) if (v.s <= z.e.seg && z.ahead + z.e.seg - v.s <= CAMERA_M) n++;
    return n;
  };
  window.__ufLook = e => byEdge.get(e)?.look;
  window.__ufCell = (rct, cam) => {
    const a = byEdge.get(rct.e), svg = rct.el?.querySelector('.ufZone');
    if (!a || !svg) return;
    cam.updateMatrixWorld(true);
    if (!svg.hasAttribute('viewBox')) svg.setAttribute('viewBox', '0 0 1000 1000');
    svg.firstChild.setAttribute('points', areaOnPicture(a, cam).map(p => p.map(v => (v * 1000).toFixed(1)).join()).join(' '));
    rct.el.querySelector('.ufCount').textContent = `${waitingIn(a)} waiting on this road`;
  };

  // One picture from an approach camera. Runs before the frame is drawn, so nothing flickers.
  const pic = document.createElement('canvas'), pg = pic.getContext('2d');
  function takePicture(a, w, h) {
    const r = E.renderer, cam = E.jcCam, keep = camera.position.clone(), strips = [];
    for (const j of junctions) for (const q of j.approaches) for (const m of q.strips) if (m.visible) { m.visible = false; strips.push(m); }
    E.faceCam(a.e, cam, a.look); cam.aspect = w / h; cam.updateProjectionMatrix(); cam.updateMatrixWorld(true);
    const pr = r.getPixelRatio();
    try {
      r.setPixelRatio(1); r.setSize(w, h, false);
      camera.position.copy(cam.position); E.drawVehicles(veh);
      E.WX.view(cam, 0, 0, w, h, cameras.indexOf(a) + 1);
      pic.width = w; pic.height = h; pg.filter = 'none'; pg.drawImage(r.domElement, 0, 0, w, h);
    } finally {
      camera.position.copy(keep); r.setPixelRatio(pr); r.setSize(innerWidth, innerHeight, false); r.setViewport(0, 0, innerWidth, innerHeight);
      for (const m of strips) m.visible = true;
    }
    return areaOnPicture(a, cam);
  }
  // Demonstration faults are put on the picture itself: the app has to notice them, it is not told.
  function spoil(kind) {
    const w = pic.width, h = pic.height;
    if (kind === 'blocked') {
      const g = pg.createLinearGradient(0, 0, w, h); g.addColorStop(0, '#2a2f26'); g.addColorStop(1, '#343a2f');
      pg.fillStyle = g; pg.fillRect(0, 0, w, h);
    } else if (kind === 'dark') { pg.fillStyle = '#030303'; pg.fillRect(0, 0, w, h); }
    else if (kind === 'blurred') {
      const c = document.createElement('canvas'); c.width = w; c.height = h; c.getContext('2d').drawImage(pic, 0, 0);
      const b = Math.round(w / 32); // drawn a little larger, because the blur fades out at the edges
      pg.filter = `blur(${b}px)`; pg.drawImage(c, -2 * b, -2 * b, w + 4 * b, h + 4 * b); pg.filter = 'none';
    }
  }
  const toBlob = q => new Promise(r => pic.toBlob(r, 'image/jpeg', q));
  let patrol = 0, nextCam = 0, patrolT = 0, busyCam = false, suspects = new Set(), wanted = null;
  async function checkCamera(a) {
    const msg = { type: 'camera', session, camera: a.camera, frame_time: +(performance.now() / 1000).toFixed(3), picture: null };
    if (a.fault === 'frozen' && a.frozen) { msg.frame_time = a.frozen.t; msg.picture = a.frozen.b; }
    else if (a.fault !== 'offline') {
      takePicture(a, 480, 270); spoil(a.fault);
      msg.picture = await toBlob(0.9);
      if (a.fault === 'frozen') a.frozen = { t: msg.frame_time, b: msg.picture };
    }
    post(msg);
  }
  async function countPicture(req) {
    const a = byCamera.get(req.camera);
    if (!a) return;
    const zone = takePicture(a, 1280, 720), actual = waitingIn(a);
    spoil(a.fault);
    post({ type: 'count', request: req.request, camera: a.camera, zone, actual, picture: await toBlob(0.92) });
  }
  function cameraTick(rdt) {
    patrolT += rdt;
    if (busyCam || (!wanted && patrolT < PATROL_S)) return;
    busyCam = true;
    const done = () => { busyCam = false; };
    if (wanted) { const w = wanted; wanted = null; countPicture(w).then(done, done); return; }
    patrolT = 0;
    // look again at doubtful cameras first, but keep the round through all the others going
    const doubt = cameras.filter(a => a.fault || suspects.has(a.camera));
    const a = doubt.length && ++patrol % 4 ? doubt[patrol % doubt.length] : cameras[nextCam++ % cameras.length];
    checkCamera(a).then(done, done);
  }
  function setFault(camera, kind) {
    const a = byCamera.get(camera);
    if (a) { a.fault = ['offline', 'frozen', 'blocked', 'dark', 'blurred'].includes(kind) ? kind : null; a.frozen = null; report(); }
  }

  // Green path: every signalised road the ambulance will use soon, and how far away it still is.
  function ambulanceRoads() {
    const roads = new Map();
    for (const v of veh) {
      if (v.t.n !== 'ambulance') continue;
      let e = v.e, d = e.seg - v.s;
      for (let i = v.ri; e && d < GREEN_PATH_M; ) {
        if (d >= 0 && byEdge.has(e)) roads.set(e, Math.min(roads.get(e) ?? 1e9, d));
        const next = v.route[++i];
        if (!next) break;
        d += e.j1 + next.j0 + next.seg; e = next;
      }
    }
    return roads;
  }
  let amb = null;
  function sendAmbulance() {
    if (amb && veh.includes(amb.v)) { E.followVehicle(amb.v); return; }
    const lights = v => v.route.filter(e => byEdge.has(e)).length, drop = v => { veh.splice(veh.indexOf(v), 1); const l = v.e.occ[v.lane]; l.splice(l.indexOf(v), 1); };
    let best = null;
    for (let i = 0; i < 30; i++) {
      const v = E.spawn(E.VTI.ambulance);
      if (!v) continue;
      if (!best || lights(v) > lights(best)) { if (best) drop(best); best = v; } else drop(v);
      if (lights(best) >= 6) break;
    }
    if (!best) return;
    amb = { v: best, t0: E.getSimT(), lights: lights(best), stopped: 0 };
    E.followVehicle(best); report();
  }
  function ambulanceTick(dt) {
    if (!amb) return;
    if (amb.v.v < 0.5) amb.stopped += dt;
    if (veh.includes(amb.v)) return;
    post({ type: 'ambulance', done: true, mode, lights: amb.lights, seconds: Math.round(E.getSimT() - amb.t0), stopped: Math.round(amb.stopped) });
    amb = null; if (E.getMode() === 'follow') overview();
  }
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

  let mode = 'fixed'; // fixed: timers only | watch: the app only suggests | on: the app controls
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

  function setMode(m) {
    if (!['fixed', 'watch', 'on'].includes(m) || m === mode) return;
    const on = m === 'on';
    mode = m; active = on; lost = false; sinceCmd = 0;
    if (!on) junctions.forEach(j => { release(j); j.cmd = null; });
    resetMetrics(); drawBanner(); report();
  }

  const setActive = on => setMode(on ? 'on' : 'fixed');

  function applyCommands(list) {
    if (!active || !Array.isArray(list)) return;
    let used = 0;
    for (const c of list) {
      const j = c && byId.get(c.id);
      if (!j || !Number.isInteger(c.approach) || c.approach < 0 || c.approach >= j.n.ctl.appr.length) continue;
      used++;
      if (c.mode === 'fixed') { release(j); j.cmd = { fixed: true }; continue; } // a camera here cannot be trusted
      engage(j);
      const s = j.n.ctl;
      if (s.uf.st === 'G') s.uf.want = c.approach;
      j.cmd = { green: Number(c.green_seconds) || 0, emergency: !!c.emergency };
    }
    if (used) { sinceCmd = 0; if (lost) { lost = false; resetMetrics(); } }
  }

  function readApproach(a, roads) {
    let vehicles = 0, stopped = 0, wait = 0;
    for (const z of a.zone) for (const lane of z.e.occ) for (const v of lane) {
      const d = z.ahead + z.e.seg - v.s;
      if (v.s > z.e.seg || d > DETECT_M) continue;
      vehicles++;
      if (v.v < 0.5) { stopped++; wait = Math.max(wait, v.wait); }
    }
    return { from_deg: Math.round(a.from), vehicles, stopped, wait_seconds: Math.round(wait), emergency: roads ? roads.has(a.e) : ambNear(a.e), emergency_m: roads?.has(a.e) ? Math.round(roads.get(a.e)) : null, light: sigState(a.e) };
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

  const direction = a => ['North', 'East', 'South', 'West'][Math.round(a.from / 90) % 4];
  function snapshot(now = E.getSimT()) {
    const roads = ambulanceRoads();
    for (const j of junctions) j.approaches.forEach((a, i) => { if (!(a.greenAt <= now) || (i === j.n.ctl.p && sigState(a.e) === 'G')) a.greenAt = now; });
    return {
      type: 'state', session, mode, active, link_lost: lost, controlled: junctions.filter(j => j.n.ctl.uf).length, total: junctions.length, metrics: metrics(),
      junctions: junctions.map(j => {
        const s = j.n.ctl;
        return { id: j.id, name: j.name, current: s.p, phase: s.uf ? s.uf.st : sigState(s.appr[s.p]) === 'R' ? 'A' : sigState(s.appr[s.p]),
          elapsed: +s.t.toFixed(1), approaches: j.approaches.map(a => ({ ...readApproach(a, roads), red_seconds: Math.round(now - a.greenAt), camera: a.camera, side: direction(a), demo_fault: a.fault })) };
      }),
      ambulance: amb ? { lights: amb.lights, seconds: Math.round(E.getSimT() - amb.t0), stopped: Math.round(amb.stopped) } : null
    };
  }
  const report = () => post(snapshot());

  const KEY = '<div id="ufKey"><span><i style="background:#33e27a"></i>0-1 stopped</span><span><i style="background:#ffc233"></i>2-4</span><span><i style="background:#ff4b4b"></i>5 or more</span></div>';
  function drawBanner() {
    const n = junctions.filter(j => j.n.ctl.uf).length;
    const cls = 'panel' + (lost ? ' lost' : active ? ' on' : '');
    const html = lost ? '<div><b>Link to Urban Flow lost</b><span>Lights are back on fixed timers</span></div>'
      : active ? `<div><b>Urban Flow is on</b><span>${n} of ${junctions.length} junctions automated</span></div>`
        : mode === 'watch' ? '<div><b>Watch only</b><span>Lights stay on fixed timers, Urban Flow only suggests</span></div>'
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
      const near = d < 420, key = st + left + near + !!s.uf + (j.cmd && j.cmd.fixed) + (j.cmd && j.cmd.emergency);
      if (key === j.key) continue;
      j.key = key;
      j.el.className = 'ufTag' + (s.uf ? ' on' : '') + (j.cmd && j.cmd.emergency ? ' emg' : '') + (j.cmd && j.cmd.fixed ? ' fault' : '');
      j.el.children[0].style.background = COL[st];
      j.el.children[1].textContent = left == null ? '' : s.uf && left === 0 ? 'held' : left + 's';
      j.el.children[2].textContent = (j.cmd && j.cmd.fixed ? 'camera fault ' : '') + (near ? j.name.replace(/ jn$/, '') : '');
    }
  }

  // called by the simulation's main loop every frame
  window.__ufTick = function (dt, rdt) {
    sampleT += dt; if (sampleT >= 1) { sampleT %= 1; sample(); }
    if (active && !lost) {
      sinceCmd += rdt;
      if (sinceCmd > LINK_LOST_S) { lost = true; junctions.forEach(release); resetMetrics(); }
    }
    ambulanceTick(dt); cameraTick(rdt);
    sinceReport += rdt; if (sinceReport >= REPORT_S) { sinceReport = 0; report(); drawBanner(); drawQueues(); }
    drawTags();
  };

  // The campus pauses while it is scrolled out of view, but its cameras must keep working.
  setInterval(() => { if (window.__simPaused && window.parent !== window) { cameraTick(0.5); report(); } }, 500);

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
    if (m.type === 'mode') setMode(m.mode);
    else if (m.type === 'suspects' && Array.isArray(m.cameras)) suspects = new Set(m.cameras);
    else if (m.type === 'fault') setFault(m.camera, m.kind);
    else if (m.type === 'count') wanted = { camera: m.camera, request: m.request };
    else if (m.type === 'ambulance') sendAmbulance();
    else if (m.type === 'cameras') { const j = byId.get(m.id); if (j) { E.setCam('juncam'); E.showJunction(j.n); } }
    else if (m.type === 'commands') applyCommands(m.commands);
    else if (m.type === 'focus') focus(m.id);
    else if (m.type === 'overview') overview();
    else if (m.type === 'pause') window.__simPaused = !!m.paused;
    else if (m.type === 'hello') { post({ type: 'ready', total: junctions.length }); report(); }
  });

  window.__uf = { setMode, snapshot, takePicture, areaOnPicture, waitingIn, cameras, pic, setFault, sendAmbulance, setActive, applyCommands, metrics, junctions, focus, overview };
  document.getElementById('qual').value = 'high'; E.setQuality('high');   // Medium; index.html falls back to Low by itself on a slow computer
  dispatchEvent(new Event('resize')); // the frame may have changed size while loading
  overview(); drawBanner(); post({ type: 'ready', total: junctions.length });
})();
