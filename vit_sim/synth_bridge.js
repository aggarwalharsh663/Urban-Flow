/* Urban Flow — VIT Campus Digital Twin Synthetic Data Bridge
 * Loaded only when `?synth=1` is present in the URL.
 * Reuses existing Three.js scene, VPK variants, traffic simulation, Signal Construction Mode,
 * and CCTV camera infrastructure without modifying default interactive simulation behavior.
 */
(function initUrbanFlowSynthBridge() {
  const E = window.__simSynthEnv;
  if (!E) {
    console.error('[SynthBridge] __simSynthEnv missing');
    return;
  }
  const {
    THREE, scene, camera, renderer, cctvCam, jcCam,
    nodes, edges, und, veh, parked, peds, bldMeshes,
    canopyTiles, trunkTiles, palmTiles, palmTrunkTiles,
    VPK, VT, VTI, varOf, spawn, prepNext, stepSignals, stepVeh, posVeh, stepPeds, drawVehicles,
    sigState, tlsNodes, customSigs, customJuncs, customCams,
    placeSignalAt, removeSignal, setCam, setTime, setQuality,
    renderPlacedCam, recCv, recCtx, getRecSize, setRecSize,
    setTarget, setSigMode, setRaining, setSeed, getSimState,
    setBlink, setSimT, resetSim, setDeterministicRng, setHudVisible, renderMain,
    RY, ROUNDABOUTS, compass, sky, stars, updateGrass, V3, M4
  } = E;

  // Deterministic variant geometry cache: hullPts + probePts + localBox per (ti, vr)
  const variantGeoCache = new Map();
  const LIVE_SLOTS = new Set(['shirt', 'helm', 'live']);

  function buildVariantGeo(ti, vr) {
    const key = `${ti}:${vr}`;
    if (variantGeoCache.has(key)) return variantGeoCache.get(key);
    const V = VPK.VARS[ti][vr];
    const localBox = new THREE.Box3();
    const allVerts = [];
    const tmpP = new THREE.Vector3();

    for (const s of V.meshes) {
      const posAttr = s.m.geometry && s.m.geometry.attributes && s.m.geometry.attributes.position;
      if (!posAttr) continue;
      for (let i = 0; i < posAttr.count; i++) {
        tmpP.fromBufferAttribute(posAttr, i);
        localBox.expandByPoint(tmpP);
        allVerts.push([tmpP.x, tmpP.y, tmpP.z, LIVE_SLOTS.has(s.slot) ? 1 : 0]);
      }
    }

    const min = localBox.min, max = localBox.max;
    const dx = Math.max(0.05, max.x - min.x);
    const dy = Math.max(0.05, max.y - min.y);
    const dz = Math.max(0.05, max.z - min.z);

    // Stratify actual mesh vertices across 8 x 6 x 10 spatial grid for tight contoured silhouette
    const GX = 8, GY = 6, GZ = 10;
    const bins = new Map();
    const extremes = [
      null, null, null, null, null, null
    ]; // -x, +x, -y, +y, -z, +z
    for (const pt of allVerts) {
      const [x, y, z] = pt;
      if (!extremes[0] || x < extremes[0][0]) extremes[0] = pt;
      if (!extremes[1] || x > extremes[1][0]) extremes[1] = pt;
      if (!extremes[2] || y < extremes[2][1]) extremes[2] = pt;
      if (!extremes[3] || y > extremes[3][1]) extremes[3] = pt;
      if (!extremes[4] || z < extremes[4][2]) extremes[4] = pt;
      if (!extremes[5] || z > extremes[5][2]) extremes[5] = pt;

      const ix = Math.min(GX - 1, Math.max(0, Math.floor(((x - min.x) / dx) * GX)));
      const iy = Math.min(GY - 1, Math.max(0, Math.floor(((y - min.y) / dy) * GY)));
      const iz = Math.min(GZ - 1, Math.max(0, Math.floor(((z - min.z) / dz) * GZ)));
      const k = `${ix},${iy},${iz}`;
      // Keep outer-most vertex per occupied grid cell so silhouette edges are exact
      const dist2 = x * x + (y - (min.y + max.y) * 0.5) ** 2 + z * z;
      const cur = bins.get(k);
      if (!cur || dist2 > cur.d2) {
        bins.set(k, { pt: [x, y, z], d2: dist2 });
      }
    }

    const hullPts = [];
    for (const e of extremes) if (e) hullPts.push([e[0], e[1], e[2]]);
    for (const entry of bins.values()) hullPts.push(entry.pt);

    // Build ~56 evenly-spaced occlusion probe points strictly on or near the vehicle solid surface
    const PX = 4, PY = 3, PZ = 5;
    const pBins = new Map();
    for (const pt of allVerts) {
      const [x, y, z] = pt;
      const ix = Math.min(PX - 1, Math.max(0, Math.floor(((x - min.x) / dx) * PX)));
      const iy = Math.min(PY - 1, Math.max(0, Math.floor(((y - min.y) / dy) * PY)));
      const iz = Math.min(PZ - 1, Math.max(0, Math.floor(((z - min.z) / dz) * PZ)));
      const k = `${ix},${iy},${iz}`;
      const cx = min.x + ((ix + 0.5) / PX) * dx;
      const cy = min.y + ((iy + 0.5) / PY) * dy;
      const cz = min.z + ((iz + 0.5) / PZ) * dz;
      const d2 = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2;
      const cur = pBins.get(k);
      if (!cur || d2 < cur.d2) pBins.set(k, { pt: [x, y, z], d2 });
    }
    const probePts = Array.from(pBins.values()).map(o => o.pt);

    const sphereR = Math.hypot(dx * 0.5, dy * 0.5, dz * 0.5);
    const entry = {
      name: V.name,
      localBox,
      min: [min.x, min.y, min.z],
      max: [max.x, max.y, max.z],
      centerLocal: [(min.x + max.x) * 0.5, (min.y + max.y) * 0.5, (min.z + max.z) * 0.5],
      sphereR,
      hullPts,
      probePts
    };
    variantGeoCache.set(key, entry);
    return entry;
  }

  // Precompute all variants immediately
  for (let ti = 0; ti < VPK.VARS.length; ti++) {
    for (let vr = 0; vr < VPK.VARS[ti].length; vr++) {
      buildVariantGeo(ti, vr);
    }
  }

  // Collect structural occluders once: bldMeshes + elevated static scene meshes (subways, parapets, ramps, gates)
  const solidOccluderEntries = [];
  const parkedOccluders = [];
  const treeCanopySpheres = [];
  const treeTrunkOBBs = [];
  let occludersReady = false;

  function ensureOccluders() {
    if (occludersReady) return;
    occludersReady = true;
    scene.updateMatrixWorld(true);
    const seen = new Set();

    // Tag dynamic signal/camera hardware groups so they occlude vehicles behind them without self-occluding checkHead
    const excludeSet = new Set([sky, stars]);
    const signalHwSet = new Set();
    for (const V of VPK.ALLV) for (const s of V.meshes) excludeSet.add(s.m);
    for (const n of tlsNodes) if (n._group) n._group.traverse(o => signalHwSet.add(o));
    for (const ms of customSigs) if (ms.group) ms.group.traverse(o => signalHwSet.add(o));
    for (const cm of customCams) if (cm.group) cm.group.traverse(o => signalHwSet.add(o));
    for (const t of trunkTiles) excludeSet.add(t.m);
    for (const c of canopyTiles) excludeSet.add(c.m);
    for (const pt of palmTrunkTiles) excludeSet.add(pt.m);
    for (const pm of palmTiles) excludeSet.add(pm.m);

    const addSolid = m => {
      if (!m || !m.isMesh || seen.has(m) || excludeSet.has(m)) return;
      if (!m.geometry || !m.geometry.attributes || !m.geometry.attributes.position) return;
      seen.add(m);
      if (!m.geometry.boundingBox) m.geometry.computeBoundingBox();
      const box = new THREE.Box3().copy(m.geometry.boundingBox).applyMatrix4(m.matrixWorld);
      const ctr = new THREE.Vector3();
      box.getCenter(ctr);
      solidOccluderEntries.push({ mesh: m, box, cx: ctr.x, cy: ctr.y, cz: ctr.z, isSignalHw: signalHwSet.has(m) });
    };

    for (const m of bldMeshes) addSolid(m);

    const tmpBox = new THREE.Box3();
    scene.traverse(o => {
      if (!o.isMesh || o.isInstancedMesh || seen.has(o) || excludeSet.has(o) || !o.visible) return;
      if (!o.geometry || !o.geometry.attributes || !o.geometry.attributes.position) return;
      const mat = o.material;
      if (mat && mat.transparent && (mat.opacity === undefined || mat.opacity < 0.7)) return;
      if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
      tmpBox.copy(o.geometry.boundingBox).applyMatrix4(o.matrixWorld);
      if (tmpBox.max.y > 0.65 && tmpBox.max.y < 140) addSolid(o);
    });

    // Extract analytical spheres for instanced canopies & trunks (1000x faster than triangle Raycaster on foliage!)
    const im = new THREE.Matrix4();
    const pos = new THREE.Vector3();
    const q = new THREE.Quaternion();
    const scl = new THREE.Vector3();
    for (const c of canopyTiles) {
      for (let i = 0; i < c.m.count; i++) {
        c.m.getMatrixAt(i, im);
        im.decompose(pos, q, scl);
        const r = Math.max(scl.x, scl.z) * 0.85;
        treeCanopySpheres.push({ x: pos.x, y: pos.y, z: pos.z, r, r2: r * r, sph: new THREE.Sphere(pos.clone(), r) });
      }
    }
    for (const p of palmTiles) {
      for (let i = 0; i < p.m.count; i++) {
        p.m.getMatrixAt(i, im);
        im.decompose(pos, q, scl);
        const r = Math.max(scl.x, scl.z) * 0.72;
        treeCanopySpheres.push({ x: pos.x, y: pos.y, z: pos.z, r, r2: r * r, sph: new THREE.Sphere(pos.clone(), r) });
      }
    }
    for (const t of trunkTiles) {
      for (let i = 0; i < t.m.count; i++) {
        t.m.getMatrixAt(i, im);
        im.decompose(pos, q, scl);
        treeTrunkOBBs.push({ x: pos.x, y0: pos.y, y1: pos.y + scl.y, z: pos.z, r: 0.35, sph: new THREE.Sphere(new THREE.Vector3(pos.x, pos.y + scl.y * 0.5, pos.z), scl.y * 0.6 + 0.5) });
      }
    }

    // Build parked vehicles OBB cache for realistic vehicle-to-vehicle occlusion (never annotated as GT!)
    const yAxis = new THREE.Vector3(0, 1, 0);
    const one = new THREE.Vector3(1, 1, 1);
    for (const p of parked) {
      const vr = varOf(p);
      const vg = buildVariantGeo(p.ti, vr);
      const mv = new THREE.Matrix4().compose(
        pos.set(p.x, RY, p.z),
        q.setFromAxisAngle(yAxis, p.yaw),
        one
      );
      const inv = new THREE.Matrix4().copy(mv).invert();
      const ctr = new THREE.Vector3(vg.centerLocal[0], vg.centerLocal[1], vg.centerLocal[2]).applyMatrix4(mv);
      parkedOccluders.push({ inv, min: vg.min, max: vg.max, cx: ctr.x, cy: ctr.y, cz: ctr.z, r: vg.sphereR });
    }
  }

  // Analytic Ray-vs-AABB in vehicle local space: returns tHit > 0 or Infinity
  const _ro = new THREE.Vector3();
  const _rd = new THREE.Vector3();
  function rayIntersectsOBB(rayOriginW, rayDirW, maxDist, obb) {
    // Fast world sphere reject
    const vx = obb.cx - rayOriginW.x;
    const vy = obb.cy - rayOriginW.y;
    const vz = obb.cz - rayOriginW.z;
    const tProj = vx * rayDirW.x + vy * rayDirW.y + vz * rayDirW.z;
    if (tProj < -obb.r || tProj - obb.r > maxDist) return false;
    const d2 = (vx * vx + vy * vy + vz * vz) - tProj * tProj;
    if (d2 > obb.r * obb.r) return false;

    // Transform origin and direction into local space
    _ro.copy(rayOriginW).applyMatrix4(obb.inv);
    _rd.copy(rayDirW).transformDirection(obb.inv);

    let tmin = 0.0;
    let tmax = maxDist;
    const orig = [_ro.x, _ro.y, _ro.z];
    const dir = [_rd.x, _rd.y, _rd.z];
    for (let a = 0; a < 3; a++) {
      if (Math.abs(dir[a]) < 1e-7) {
        if (orig[a] < obb.min[a] || orig[a] > obb.max[a]) return false;
      } else {
        const invD = 1.0 / dir[a];
        let t1 = (obb.min[a] - orig[a]) * invD;
        let t2 = (obb.max[a] - orig[a]) * invD;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
        tmin = Math.max(tmin, t1);
        tmax = Math.min(tmax, t2);
        if (tmin > tmax) return false;
      }
    }
    return tmin > 0.05 && tmin < maxDist;
  }

  const _rc = new THREE.Raycaster();
  const _rcHits = [];
  const _tmpV = new THREE.Vector3();
  const _rayDir = new THREE.Vector3();

  function rayIntersectsSphere(rayOriginW, rayDirW, maxDist, sp) {
    const vx = sp.x - rayOriginW.x;
    const vy = sp.y - rayOriginW.y;
    const vz = sp.z - rayOriginW.z;
    const tProj = vx * rayDirW.x + vy * rayDirW.y + vz * rayDirW.z;
    if (tProj < 0 || tProj - sp.r > maxDist) return false;
    const d2 = (vx * vx + vy * vy + vz * vz) - tProj * tProj;
    return d2 <= sp.r2;
  }

  // Check if pointW is occluded by structural meshes, parked cars, closer moving cars, or dense foliage
  function isPointOccluded(camPos, pointW, selfIdx, dynOBBs, camParkedOBBs, camSolids, camTrees, checkTrees = false, skipSignalHw = false) {
    _rayDir.subVectors(pointW, camPos);
    const dist = _rayDir.length();
    if (dist < 0.5) return { solid: false, tree: false };
    _rayDir.divideScalar(dist);
    const maxDist = dist - 0.14;

    // 1. Moving vehicles nearer than target
    for (let j = 0; j < dynOBBs.length; j++) {
      if (j === selfIdx) continue;
      if (dynOBBs[j].camDist - dynOBBs[j].r > dist) continue;
      if (rayIntersectsOBB(camPos, _rayDir, maxDist, dynOBBs[j])) {
        return { solid: true, tree: false };
      }
    }

    // 2. Parked vehicles
    for (let j = 0; j < camParkedOBBs.length; j++) {
      if (rayIntersectsOBB(camPos, _rayDir, maxDist, camParkedOBBs[j])) {
        return { solid: true, tree: false };
      }
    }

    // 3. Frustum-filtered buildings, elevated structural walls/subways & signal hardware (Box3 pre-check!)
    _rc.set(camPos, _rayDir);
    _rc.near = 0.25;
    _rc.far = maxDist;
    for (let j = 0; j < camSolids.length; j++) {
      const ent = camSolids[j];
      if (skipSignalHw && ent.isSignalHw) continue;
      if (!_rc.ray.intersectsBox(ent.box)) continue;
      _rcHits.length = 0;
      _rc.intersectObject(ent.mesh, false, _rcHits);
      if (_rcHits.length > 0) return { solid: true, tree: false };
    }

    // 4. Optional analytical foliage sphere check
    if (checkTrees) {
      for (let j = 0; j < camTrees.length; j++) {
        if (rayIntersectsSphere(camPos, _rayDir, maxDist, camTrees[j])) {
          return { solid: false, tree: true };
        }
      }
    }
    return { solid: false, tree: false };
  }

  // Build world transform matrix Mv matching drawVehicles EXACTLY
  const _qy = new THREE.Quaternion();
  const _eul = new THREE.Euler(0, 0, 0, 'YXZ');
  const _pv = new THREE.Vector3();
  const _one = new THREE.Vector3(1, 1, 1);
  function vehicleMatrix(v) {
    if (!v.parked) {
      _eul.set((v._p || 0) + (v._subP || 0), v.yaw, v._r || 0);
      _qy.setFromEuler(_eul);
    } else {
      _qy.setFromAxisAngle(new THREE.Vector3(0, 1, 0), v.yaw);
    }
    _pv.set(v.x, RY + (v.y || 0), v.z);
    return new THREE.Matrix4().compose(_pv, _qy, _one);
  }

  function projectToPixel(worldPt, cam, width, height, frustumMat) {
    _tmpV.copy(worldPt).applyMatrix4(cam.matrixWorldInverse);
    const zCam = -_tmpV.z; // positive in front of camera
    if (zCam <= cam.near || zCam >= cam.far) return null;
    _tmpV.copy(worldPt).applyMatrix4(frustumMat); // NDC [-1, 1]
    const px = (_tmpV.x * 0.5 + 0.5) * width;
    const py = (-_tmpV.y * 0.5 + 0.5) * height;
    return [px, py, zCam];
  }

  // Extract visibility-aware ground truth vehicle + traffic light annotations for `cam`
  function extractAnnotations(cam, width, height, opts = {}) {
    ensureOccluders();
    cam.aspect = width / height;
    cam.updateMatrixWorld(true);
    cam.updateProjectionMatrix();

    const projScreenMat = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse);
    const frustum = new THREE.Frustum().setFromProjectionMatrix(projScreenMat);
    const camPos = cam.position;
    const maxRange = opts.maxRange || 240;

    // Pre-build OBB list for all active moving vehicles within maxRange
    const dynList = [];
    for (const v of veh) {
      if (v.parked) continue;
      const dx = v.x - camPos.x;
      const dz = v.z - camPos.z;
      const dy = (RY + (v.y || 0)) - camPos.y;
      const camDist = Math.hypot(dx, dy, dz);
      if (camDist > maxRange + 20) continue;
      const vr = varOf(v);
      const vg = buildVariantGeo(v.ti, vr);
      const mv = vehicleMatrix(v);
      const inv = new THREE.Matrix4().copy(mv).invert();
      const ctrW = new THREE.Vector3(vg.centerLocal[0], vg.centerLocal[1], vg.centerLocal[2]).applyMatrix4(mv);
      dynList.push({
        v, vr, vg, mv, inv, min: vg.min, max: vg.max,
        cx: ctrW.x, cy: ctrW.y, cz: ctrW.z, r: vg.sphereR,
        camDist,
        sphere: new THREE.Sphere(ctrW, vg.sphereR + 0.25)
      });
    }

    // Filter static solids, parked OBBs, and tree canopies once per frame to camera frustum + range
    const camSolids = [];
    for (const s of solidOccluderEntries) {
      if (s.box.distanceToPoint(camPos) <= maxRange && frustum.intersectsBox(s.box)) camSolids.push(s);
    }
    const camTrees = [];
    for (const t of treeCanopySpheres) {
      if (Math.hypot(t.x - camPos.x, t.y - camPos.y, t.z - camPos.z) <= maxRange && frustum.intersectsSphere(t.sph)) {
        camTrees.push(t);
      }
    }
    const camParkedOBBs = [];
    const pSph = new THREE.Sphere();
    for (const p of parkedOccluders) {
      const d = Math.hypot(p.cx - camPos.x, p.cy - camPos.y, p.cz - camPos.z);
      if (d > maxRange) continue;
      pSph.set(new THREE.Vector3(p.cx, p.cy, p.cz), p.r + 0.1);
      if (frustum.intersectsSphere(pSph)) camParkedOBBs.push(p);
    }

    const vehiclesOut = [];
    const pw = new THREE.Vector3();

    for (let idx = 0; idx < dynList.length; idx++) {
      const item = dynList[idx];
      if (item.camDist > maxRange) continue;
      if (!frustum.intersectsSphere(item.sphere)) continue;

      const { v, vg, mv } = item;
      const probes = vg.probePts;
      let inFrameCount = 0;
      let solidVisibleCount = 0;
      let treeBlockedCount = 0;

      for (let i = 0; i < probes.length; i++) {
        const lp = probes[i];
        pw.set(lp[0], lp[1], lp[2]).applyMatrix4(mv);
        const proj = projectToPixel(pw, cam, width, height, projScreenMat);
        if (!proj) continue;
        const [px, py] = proj;
        if (px < 0 || px >= width || py < 0 || py >= height) continue;
        inFrameCount++;
        const occ = isPointOccluded(camPos, pw, idx, dynList, camParkedOBBs, camSolids, camTrees, true);
        if (!occ.solid) {
          if (occ.tree) treeBlockedCount++;
          else solidVisibleCount++;
        }
      }

      if (inFrameCount === 0) continue;
      // Count light leaf overlap softly only if majority isn't hidden behind solid trunks/walls
      const totalProbes = probes.length;
      const effVisible = solidVisibleCount + 0.35 * treeBlockedCount;
      const visFrac = effVisible / totalProbes;
      const inFrameVisFrac = effVisible / Math.max(1, inFrameCount);

      if (solidVisibleCount < 3 || inFrameVisFrac < 0.30 || (visFrac < 0.14 && inFrameVisFrac < 0.65)) continue;

      // Compute tight 2D bounding box from projected actual vehicle mesh vertices
      const hull = vg.hullPts;
      const ctrProj = projectToPixel(item.sphere.center, cam, width, height, projScreenMat);
      let xmin = Infinity, ymin = Infinity, xmax = -Infinity, ymax = -Infinity;
      let keptVerts = 0;

      if (inFrameVisFrac >= 0.84) {
        // Minimal/no occlusion: project full contoured vehicle silhouette & clip safely to frame boundaries
        let truncated = false;
        for (let i = 0; i < hull.length; i++) {
          const lp = hull[i];
          pw.set(lp[0], lp[1], lp[2]).applyMatrix4(mv);
          const proj = projectToPixel(pw, cam, width, height, projScreenMat);
          if (!proj) { truncated = true; continue; }
          let [px, py] = proj;
          if (px < 0 || px >= width || py < 0 || py >= height) {
            truncated = true;
            px = Math.max(0, Math.min(width - 1, px));
            py = Math.max(0, Math.min(height - 1, py));
          }
          if (px < xmin) xmin = px;
          if (px > xmax) xmax = px;
          if (py < ymin) ymin = py;
          if (py > ymax) ymax = py;
          keptVerts++;
        }
        // Extra safety: if vehicle crosses near-plane, avoid huge artifact
        if (truncated && ctrProj && (ctrProj[0] < -width * 0.6 || ctrProj[0] > width * 1.6)) continue;
      } else {
        // Partially occluded: keep ONLY unoccluded surface vertices to prevent box extending behind buildings/buses
        for (let i = 0; i < hull.length; i += 2) {
          const lp = hull[i];
          pw.set(lp[0], lp[1], lp[2]).applyMatrix4(mv);
          const proj = projectToPixel(pw, cam, width, height, projScreenMat);
          if (!proj) continue;
          const [px, py] = proj;
          if (px < 0 || px >= width || py < 0 || py >= height) continue;
          const occ = isPointOccluded(camPos, pw, idx, dynList, camParkedOBBs, camSolids, camTrees, false);
          if (occ.solid) continue;
          if (px < xmin) xmin = px;
          if (px > xmax) xmax = px;
          if (py < ymin) ymin = py;
          if (py > ymax) ymax = py;
          keptVerts++;
        }
        // Small ~1.5px quantization cushion for step=2 sparse unoccluded samples, clamped cleanly to screen
        if (keptVerts >= 3) {
          xmin = Math.max(0, xmin - 1.5);
          ymin = Math.max(0, ymin - 1.5);
          xmax = Math.min(width - 1, xmax + 1.5);
          ymax = Math.min(height - 1, ymax + 1.5);
        }
      }

      if (keptVerts < 3 || !Number.isFinite(xmin)) continue;
      xmin = Math.max(0, Math.min(width - 1, xmin));
      ymin = Math.max(0, Math.min(height - 1, ymin));
      xmax = Math.max(0, Math.min(width - 1, xmax));
      ymax = Math.max(0, Math.min(height - 1, ymax));

      const bw = xmax - xmin;
      const bh = ymax - ymin;
      if (bw < 10 || bh < 10 || bw * bh < 180) continue;
      if (visFrac < 0.18 && (bw < 34 || bh < 26)) continue;

      const truncatedFlag = xmin <= 1 || ymin <= 1 || xmax >= width - 2 || ymax >= height - 2;
      const occStatus = inFrameVisFrac >= 0.84 ? (truncatedFlag ? 'truncated' : 'visible') : 'partial';

      const xc = (xmin + xmax) / (2.0 * width);
      const yc = (ymin + ymax) / (2.0 * height);
      const wn = bw / width;
      const hn = bh / height;

      vehiclesOut.push({
        vehicle_id: v.id,
        class_id: v.ti,
        class_name: v.t.n,
        variant: vg.name,
        bbox_px: [+xmin.toFixed(2), +ymin.toFixed(2), +xmax.toFixed(2), +ymax.toFixed(2)],
        bbox_yolo: [+xc.toFixed(6), +yc.toFixed(6), +wn.toFixed(6), +hn.toFixed(6)],
        visibility_fraction: +visFrac.toFixed(3),
        in_frame_visibility: +inFrameVisFrac.toFixed(3),
        occlusion_status: occStatus,
        truncated: truncatedFlag,
        distance_m: +item.camDist.toFixed(2),
        speed_mps: +(v.v || 0).toFixed(2),
        world_pos: [+v.x.toFixed(3), +(RY + (v.y || 0)).toFixed(3), +v.z.toFixed(3)],
        yaw_rad: +v.yaw.toFixed(4)
      });
    }

    // Optional Traffic Light heads visible in this camera (separate dataset candidate)
    const signalsOut = [];
    const sigBoxHalf = [0.30, 0.72, 0.30];
    const checkHead = (hx, hy, hz, stateStr, sigType, jid) => {
      pw.set(hx, hy, hz);
      const cProj = projectToPixel(pw, cam, width, height, projScreenMat);
      if (!cProj) return;
      if (cProj[0] < 0 || cProj[0] >= width || cProj[1] < 0 || cProj[1] >= height) return;
      if (cProj[2] > 140) return;
      const occ = isPointOccluded(camPos, pw, -1, dynList, camParkedOBBs, camSolids, camTrees, false, true);
      if (occ.solid) return;
      let sx0 = Infinity, sy0 = Infinity, sx1 = -Infinity, sy1 = -Infinity;
      for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
        const pt = projectToPixel(pw.set(hx + sx * sigBoxHalf[0], hy + sy * sigBoxHalf[1], hz + sz * sigBoxHalf[2]), cam, width, height, projScreenMat);
        if (!pt) continue;
        sx0 = Math.min(sx0, pt[0]); sy0 = Math.min(sy0, pt[1]);
        sx1 = Math.max(sx1, pt[0]); sy1 = Math.max(sy1, pt[1]);
      }
      sx0 = Math.max(0, sx0); sy0 = Math.max(0, sy0);
      sx1 = Math.min(width - 1, sx1); sy1 = Math.min(height - 1, sy1);
      const bw = sx1 - sx0, bh = sy1 - sy0;
      if (bw < 6 || bh < 10) return;
      const stName = stateStr === 'R' ? 'traffic_light_red' : stateStr === 'Y' ? 'traffic_light_yellow' : 'traffic_light_green';
      signalsOut.push({
        junction_id: jid || null,
        signal_type: sigType,
        state: stateStr,
        class_name: stName,
        bbox_px: [+sx0.toFixed(2), +sy0.toFixed(2), +sx1.toFixed(2), +sy1.toFixed(2)],
        bbox_yolo: [+((sx0 + sx1) / (2 * width)).toFixed(6), +((sy0 + sy1) / (2 * height)).toFixed(6), +(bw / width).toFixed(6), +(bh / height).toFixed(6)],
        distance_m: +cProj[2].toFixed(2)
      });
    };

    for (const n of tlsNodes) {
      if (!n._heads) continue;
      for (const h of n._heads) {
        const st = sigState(h.edge);
        for (const hp of h.heads) checkHead(hp[0], hp[1], hp[2], st, 'junction_head', n.id);
      }
    }
    for (const ms of customSigs) {
      for (const hp of ms.heads) checkHead(hp[0], hp[1], hp[2], ms.state, ms.type, null);
    }

    return {
      vehicles: vehiclesOut,
      signals: signalsOut,
      active_vehicle_count: veh.length,
      camera_position: [+camPos.x.toFixed(3), +camPos.y.toFixed(3), +camPos.z.toFixed(3)],
      camera_fov: cam.fov,
      resolution: [width, height]
    };
  }

  // Helper: Configure junction signals via built-in Signal Construction Mode (no custom system!)
  function configureJunctionSignal(junctionId, overrideMode = null) {
    const n = nodes[junctionId];
    if (!n) throw new Error(`Unknown junction ${junctionId}`);
    if (!n.ctl) {
      const rec = placeSignalAt(n.x, n.z, 'junction');
      if (!rec && !n.ctl) throw new Error(`Failed placing junction signal at ${junctionId}`);
    }
    if (n.ctl) n.ctl.override = overrideMode;
    return { id: n.id, name: n.name || n.id, x: n.x, z: n.z, approaches: n.inc.length, has_ctl: !!n.ctl };
  }

  // Helper: Place or update CCTV camera using built-in Signal Construction Mode ('camera')
  function setupCctvCamera(spec) {
    const n = nodes[spec.junction_id];
    if (!n) throw new Error(`Unknown junction ${spec.junction_id}`);
    // Sort incoming approaches longest-first so approach_idx=0 always uses primary road corridor (not 5m RB stub)
    const sortedInc = [...n.inc].sort((a, b) => b.len - a.len);
    let wx = spec.x, wz = spec.z, yaw = spec.yaw;
    let chosenEdge = null;
    if (wx === undefined || wz === undefined) {
      const apprIdx = spec.approach_idx || 0;
      const e = sortedInc[apprIdx % sortedInc.length];
      chosenEdge = e;
      const maxSafeBack = Math.max(9.0, Math.min(e.len * 0.85, 36.0));
      const back = spec.back_m !== undefined ? Math.min(spec.back_m, maxSafeBack) : Math.min(e.len * 0.65, 24);
      const lat = spec.lateral_m !== undefined ? spec.lateral_m : (e.hw + 1.0);
      const sideSign = spec.side_sign !== undefined ? spec.side_sign : 1;
      wx = n.x - e.ux * back + e.lx * lat * sideSign;
      wz = n.z - e.uz * back + e.lz * lat * sideSign;
      // Guarantee camera is not inside any building polygon/wall
      if (E.bldMeshes && E.bldMeshes.length) {
        const upRc = new THREE.Raycaster(new THREE.Vector3(wx, 40, wz), new THREE.Vector3(0, -1, 0), 0.1, 45);
        const hits = upRc.intersectObjects(E.bldMeshes, false);
        if (hits.length && hits[0].point.y > 1.2) {
          // Move onto road centerline
          wx = n.x - e.ux * back;
          wz = n.z - e.uz * back;
        }
      }
      if (yaw === undefined) {
        const aimX = n.x + e.ux * (spec.aim_ahead_m !== undefined ? spec.aim_ahead_m : -1.5);
        const aimZ = n.z + e.uz * (spec.aim_ahead_m !== undefined ? spec.aim_ahead_m : -1.5);
        yaw = Math.atan2(aimX - wx, aimZ - wz);
      }
    }
    const cam = placeSignalAt(wx, wz, 'camera');
    if (!cam) throw new Error(`Failed placing CCTV camera for ${spec.camera_id}`);
    cam.yaw = yaw;
    cam.pitch = spec.pitch !== undefined ? spec.pitch : -0.24;
    cam.fov = spec.fov !== undefined ? spec.fov : 55;
    cam.mountH = spec.mount_h !== undefined ? spec.mount_h : 6.85;
    cam.synthId = spec.camera_id;
    cam.perspectiveType = spec.perspective_type || 'elevated_cctv';
    cam.junctionId = spec.junction_id;
    return {
      camera_id: spec.camera_id,
      junction_id: spec.junction_id,
      junction_name: n.name || spec.junction_id,
      approach_dir: chosenEdge ? compass(chosenEdge.yaw) : compass(yaw),
      approach_edge_len_m: chosenEdge ? +chosenEdge.len.toFixed(1) : null,
      approach_count: n.inc.length,
      perspective_type: cam.perspectiveType,
      x: +cam.x.toFixed(3),
      y: +(RY + cam.mountH).toFixed(3),
      z: +cam.z.toFixed(3),
      yaw: +cam.yaw.toFixed(4),
      pitch: +cam.pitch.toFixed(4),
      fov: cam.fov,
      cam_index: customCams.indexOf(cam)
    };
  }

  function clearCustomPlaced() {
    while (customSigs.length) removeSignal(customSigs[0]);
    while (customJuncs.length) removeSignal(customJuncs[0]);
    while (customCams.length) removeSignal(customCams[0]);
  }

  function applyCctvCam(camObj, width, height) {
    const cp = Math.cos(camObj.pitch);
    const ax = Math.sin(camObj.yaw) * cp;
    const ay = Math.sin(camObj.pitch);
    const az = Math.cos(camObj.yaw) * cp;
    const mountH = camObj.mountH !== undefined ? camObj.mountH : 6.85;
    cctvCam.fov = camObj.fov;
    cctvCam.aspect = width / height;
    cctvCam.near = 0.4;
    cctvCam.far = 1600;
    cctvCam.updateProjectionMatrix();
    cctvCam.position.set(camObj.x + ax * 1.2, RY + mountH + ay * 1.2, camObj.z + az * 1.2);
    cctvCam.up.set(0, 1, 0);
    cctvCam.lookAt(cctvCam.position.x + ax * 30, cctvCam.position.y + ay * 30, cctvCam.position.z + az * 30);
    cctvCam.updateMatrixWorld(true);
    return cctvCam;
  }

  // Deterministic scenario step + render + exact GT extraction
  let totalSimTime = 0;
  function stepDeterministic(dt, subSteps = 2) {
    const subDt = dt / subSteps;
    for (let s = 0; s < subSteps; s++) {
      stepSignals(subDt);
      const st = getSimState();
      while (veh.length < st.target) {
        if (!spawn()) break;
      }
      stepVeh(subDt);
      for (const v of veh) posVeh(v, Math.min(1, subDt * 8));
      stepPeds(subDt);
      totalSimTime += subDt;
      setSimT(st.simT + subDt);
      setBlink(st.blink + subDt);
    }
    drawVehicles(veh, dt);
    const st = getSimState();
    if (E.WX) { if (E.WX.step(dt)) E.setTime(st.tod); E.WX.setSpray(veh, E.camera.position); }
  }

  function renderCctvAndAnnotate(camIndex, width, height, scenarioMeta = {}, opts = {}) {
    const camObj = customCams[camIndex];
    if (!camObj) throw new Error(`Invalid camera index ${camIndex}`);
    applyCctvCam(camObj, width, height);

    // Move rain & sky dome to cctvCam so sky/clouds/rain fill the CCTV camera cleanly!
    sky.position.copy(cctvCam.position);
    stars.position.copy(cctvCam.position);
    if (E.rain && E.rain.visible) {
      E.rain.position.set(cctvCam.position.x, cctvCam.position.y - 25, cctvCam.position.z);
    }
    updateGrass(cctvCam.position.x, cctvCam.position.z, cctvCam.position.y);

    // Resize canvas/renderer if needed to exact output resolution
    const curW = renderer.domElement.width;
    const curH = renderer.domElement.height;
    if (curW !== width || curH !== height) {
      renderer.setPixelRatio(1);
      renderer.setSize(width, height, false);
    }

    // Sync instanced vehicle meshes & culling sphere directly around cctvCam (critical for far junctions like J88!)
    const prevCamPos = camera.position.clone();
    camera.position.copy(cctvCam.position);
    drawVehicles(veh, 0);
    renderMain(cctvCam);
    camera.position.copy(prevCamPos);

    // Capture exact synchronous rendered frame immediately before WebGL drawing buffer swaps
    let imageDataUrl = null;
    if (opts.captureImage !== false) {
      const fmt = opts.imageFormat === 'jpeg' ? 'image/jpeg' : 'image/png';
      imageDataUrl = renderer.domElement.toDataURL(fmt, opts.jpegQuality || 0.95);
    }

    // Exact visibility-aware 3D->2D projection ground truth matching cctvCam projection
    const ann = opts.skipAnnotations
      ? { vehicles: [], signals: [], active_vehicle_count: veh.length, camera_position: [+cctvCam.position.x.toFixed(3), +cctvCam.position.y.toFixed(3), +cctvCam.position.z.toFixed(3)], camera_fov: cctvCam.fov, resolution: [width, height] }
      : extractAnnotations(cctvCam, width, height, scenarioMeta);

    // Collect junction signal states
    const jn = nodes[camObj.junctionId];
    const apprStates = jn ? jn.inc.map((e, i) => ({ approach: i, dir: compass(e.yaw), state: sigState(e) })) : [];
    const st = getSimState();

    // Update vehicle class counts
    const classCounts = { car: 0, bike: 0, auto: 0, eshuttle: 0, ambulance: 0 };
    for (const a of ann.vehicles) classCounts[a.class_name] = (classCounts[a.class_name] || 0) + 1;

    return {
      frame_meta: {
        ...scenarioMeta,
        camera_id: camObj.synthId || camObj.name,
        junction_id: camObj.junctionId || null,
        junction_name: jn ? (jn.name || jn.id) : null,
        perspective_type: camObj.perspectiveType || 'cctv',
        sim_time_s: +st.simT.toFixed(3),
        time_of_day_h: +st.tod.toFixed(2),
        weather: st.raining ? 'rain' : 'clear',
        traffic_density_target: st.target,
        signal_states: apprStates,
        seed: st.seed,
        class_counts: classCounts,
        annotated_count: ann.vehicles.length
      },
      annotations: ann.vehicles,
      traffic_lights: ann.signals,
      camera_info: {
        position: ann.camera_position,
        fov: ann.camera_fov,
        resolution: ann.resolution,
        yaw: camObj.yaw,
        pitch: camObj.pitch
      },
      image_data_url: imageDataUrl
    };
  }

  // Seed scenario near specific junction so rare classes (ambulance, eshuttle) + queued states appear reliably
  function forceVehiclesNearJunction(junctionId, countsByClass) {
    const n = nodes[junctionId];
    if (!n) return 0;
    let added = 0;
    const desiredClasses = Object.entries(countsByClass || {});
    for (const [clsName, want] of desiredClasses) {
      const ti = VTI[clsName];
      if (ti === undefined) continue;
      for (let c = 0; c < want; c++) {
        // Prefer routes passing through approaches into n
        for (let k = 0; k < 16; k++) {
          const v = spawn(ti);
          if (!v) break;
          // Try redirecting or picking vehicles that traverse near n
          const appr = n.inc[(c + k) % n.inc.length];
          const outE = n.out.find(o => o !== appr.rev) || n.out[0];
          if (appr && outE && appr.seg > v.t.l + 8) {
            const oldArr = v.e.occ[v.lane];
            const oi = oldArr.indexOf(v);
            if (oi >= 0) oldArr.splice(oi, 1);
            v.e = appr;
            v.route = [appr, outE];
            v.ri = 0;
            v.lane = Math.min(appr.lanes - 1, (c + k) % appr.lanes);
            v.s = Math.max(v.t.l + 1, Math.min(appr.seg - 4 - (c % 3) * 7.5, appr.seg - 2));
            // Keep clear of already placed vehicle in same lane
            let clash = false;
            for (const o of appr.occ[v.lane]) {
              if (Math.abs(o.s - v.s) < Math.max(o.t.l, v.t.l) + 2.6) { clash = true; break; }
            }
            if (!clash) {
              appr.occ[v.lane].push(v);
              prepNext(v);
              posVeh(v, 1);
              added++;
              break;
            } else {
              // Remove failed placement
              const vi = veh.indexOf(v);
              if (vi >= 0) veh.splice(vi, 1);
            }
          }
        }
      }
    }
    drawVehicles(veh, 0);
    return added;
  }

  function listJunctionInfo(ids) {
    const list = ids ? ids.map(id => nodes[id]).filter(Boolean) : Object.values(nodes);
    return list.map(n => ({
      id: n.id,
      name: n.name || '',
      x: +n.x.toFixed(1),
      z: +n.z.toFixed(1),
      deg: n.deg,
      has_tls: !!n.ctl,
      approaches: n.inc.map((e, idx) => ({
        idx,
        from: e.from.id,
        len: +e.len.toFixed(1),
        seg: +e.seg.toFixed(1),
        lanes: e.lanes,
        oneway: !!e.oneway,
        yaw: +e.yaw.toFixed(3),
        ux: +e.ux.toFixed(4),
        uz: +e.uz.toFixed(4),
        lx: +e.lx.toFixed(4),
        lz: +e.lz.toFixed(4),
        dir: compass(e.yaw)
      }))
    }));
  }

  // Expose full automation API
  window.__simSynth = {
    version: '1.0.0',
    pauseLoop: on => { window.__simPaused = !!on; },
    setSeed: s => { setSeed(s); setDeterministicRng(true); },
    resetSim,
    setHudVisible,
    setQuality,
    setTime,
    setTarget,
    setSigMode,
    setRaining,
    setRecSize,
    getRecSize,
    getSimState,
    listJunctionInfo,
    configureJunctionSignal,
    setupCctvCamera,
    clearCustomPlaced,
    forceVehiclesNearJunction,
    stepDeterministic,
    renderCctvAndAnnotate,
    captureCanvasPngDataUrl: () => renderer.domElement.toDataURL('image/png'),
    getVariantNames: () => VPK.VARS.map((arr, ti) => ({ ti, class_name: VT[ti].n, variants: arr.map(v => v.name) })),
    // Built-in MP4 WebCodecs / MediaRecorder bridge
    startCctvMp4Recording: async camIndex => {
      if (camIndex !== undefined && customCams[camIndex]) {
        // Switch active camera index via UI button or global helper isn't needed if renderPlacedCam used,
        // so use built-in startCamRec when needed
      }
      return E.startCamRec();
    },
    stopCctvMp4Recording: () => E.stopCamRec()
  };

  console.log('[SynthBridge] Ready — classes:', VT.map(t => t.n));
})();
