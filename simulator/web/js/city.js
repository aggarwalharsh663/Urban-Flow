/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// 3D GTA-Style Urban Corridor Environment, Signals, Pedestrians, Day/Night & Weather
const INTERSECTIONS = {
  INT_A: { x: 0, z: -120 },
  INT_B: { x: 0, z: 0 },
  INT_C: { x: 0, z: 120 },
  INT_D: { x: 0, z: 240 },
};

class CityBuilder {
  constructor(scene) {
    this.scene = scene;
    this.signalBulbs = {}; // intId -> { NS: {r,y,g}, EW: {r,y,g}, labelSprite }
    this.streetLights = [];
    this.windowMats = [];
    this.rainParticles = null;
    this.sunLight = null;
    this.hemiLight = null;
    this.skyDome = null;
    this.isNight = false;
    this.isRain = false;
    this.corridorGroup = new THREE.Group();
    this.scene.add(this.corridorGroup);
    this._corridorKey = JSON.stringify(INTERSECTIONS);
    this._selectionRing = null;
    this._selectedIntId = null;
    this._buildSkyDome();
    this._buildLighting();
    this._buildCorridor();
    this._buildSelectionRing();
    this._buildRain();
  }

  _buildSelectionRing() {
    const grp = new THREE.Group();
    const ringGeo = new THREE.RingGeometry(13.8, 15.2, 48);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.85,
    });
    const ring = new THREE.Mesh(ringGeo, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.08;
    grp.add(ring);

    const beamGeo = new THREE.CylinderGeometry(0.35, 0.35, 16, 12);
    const beamMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.28,
    });
    const beam = new THREE.Mesh(beamGeo, beamMat);
    beam.position.y = 8.0;
    grp.add(beam);

    grp.visible = false;
    this._selectionRing = grp;
    this.scene.add(grp);
  }

  updateSelectionHighlight(selectedIntId) {
    if (!this._selectionRing) return;
    const pos = selectedIntId ? INTERSECTIONS[selectedIntId] : null;
    if (!pos) {
      this._selectionRing.visible = false;
      this._selectedIntId = null;
      return;
    }
    this._selectedIntId = selectedIntId;
    this._selectionRing.position.set(pos.x, 0, pos.z);
    this._selectionRing.visible = true;
  }

  _buildCorridor() {
    const origScene = this.scene;
    this.scene = this.corridorGroup;
    try {
      this._buildRoadsAndMarkings();
      this._buildBuildingsAndProps();
      this._buildTrafficSignals();
    } finally {
      this.scene = origScene;
    }
  }

  syncCorridor(corridorConfig) {
    if (!corridorConfig || !corridorConfig.intersections) return;
    const nextKey = JSON.stringify(corridorConfig.intersections);
    if (nextKey === this._corridorKey) return;
    this._corridorKey = nextKey;

    for (const k of Object.keys(INTERSECTIONS)) {
      delete INTERSECTIONS[k];
    }
    for (const [iid, pos] of Object.entries(corridorConfig.intersections)) {
      INTERSECTIONS[iid] = { x: Number(pos.x) || 0, z: Number(pos.z) || 0 };
    }

    while (this.corridorGroup.children.length > 0) {
      this.corridorGroup.remove(this.corridorGroup.children[0]);
    }
    this.streetLights = [];
    this.windowMats = [];
    this.signalBulbs = {};
    this._buildCorridor();
  }

  _buildSkyDome() {
    const c = document.createElement("canvas");
    c.width = 32;
    c.height = 256;
    const ctx = c.getContext("2d");
    const grad = ctx.createLinearGradient(0, 0, 0, 256);
    grad.addColorStop(0.0, "#082f49");   // Deep zenith
    grad.addColorStop(0.32, "#0284c7");  // Rich tropical azure
    grad.addColorStop(0.47, "#f97316");  // Forza sunset orange
    grad.addColorStop(0.53, "#fde047");  // Radiant horizon gold
    grad.addColorStop(0.60, "#fed7aa");
    grad.addColorStop(1.0, "#0f172a");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 32, 256);
    const tex = new THREE.CanvasTexture(c);
    this.skyDome = new THREE.Mesh(
      new THREE.SphereGeometry(520, 28, 18),
      new THREE.MeshBasicMaterial({ map: tex, side: THREE.BackSide, fog: false })
    );
    this.skyDome.position.set(0, 0, 60);
    this.scene.add(this.skyDome);

    // Glowing sunset sun disc + corona halo
    const sunDisc = new THREE.Mesh(
      new THREE.SphereGeometry(18, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0xfffbeb, fog: false })
    );
    sunDisc.position.set(220, 145, 220);
    const sunHalo = new THREE.Mesh(
      new THREE.SphereGeometry(36, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0xfdba74, transparent: true, opacity: 0.28, fog: false })
    );
    sunHalo.position.copy(sunDisc.position);
    this.scene.add(sunDisc, sunHalo);
  }

  _buildLighting() {
    this.hemiLight = new THREE.HemisphereLight(0xfef08a, 0x1e293b, 0.92);
    this.scene.add(this.hemiLight);

    this.sunLight = new THREE.DirectionalLight(0xffe8c2, 1.48);
    this.sunLight.position.set(85, 92, 65);
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(2048, 2048);
    this.sunLight.shadow.camera.near = 10;
    this.sunLight.shadow.camera.far = 360;
    const d = 140;
    this.sunLight.shadow.camera.left = -d;
    this.sunLight.shadow.camera.right = d;
    this.sunLight.shadow.camera.top = d;
    this.sunLight.shadow.camera.bottom = -d;
    this.scene.add(this.sunLight);
  }

  _buildRoadsAndMarkings() {
    // Base city ground
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(520, 720),
      new THREE.MeshStandardMaterial({ color: 0x263238, roughness: 0.95 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(0, -0.05, 60);
    ground.receiveShadow = true;
    this.scene.add(ground);

    // High-res 512x512 damp-sheen Forza-style asphalt + roughness variation
    const aspCanvas = document.createElement("canvas");
    aspCanvas.width = 512;
    aspCanvas.height = 512;
    const actx = aspCanvas.getContext("2d");
    actx.fillStyle = "#181d24";
    actx.fillRect(0, 0, 512, 512);
    for (let i = 0; i < 4500; i++) {
      const v = 16 + (i * 19) % 26;
      actx.fillStyle = `rgb(${v},${v + 2},${v + 5})`;
      actx.fillRect((i * 73) % 512, (i * 137) % 512, 2, 2);
    }
    // Subtle worn tire-track sheen bands
    actx.fillStyle = "rgba(12, 16, 22, 0.25)";
    for (const tx of [60, 145, 225, 285, 365, 450]) {
      actx.fillRect(tx, 0, 26, 512);
    }
    const aspTex = new THREE.CanvasTexture(aspCanvas);
    aspTex.wrapS = THREE.RepeatWrapping;
    aspTex.wrapT = THREE.RepeatWrapping;
    aspTex.repeat.set(3, 85);

    const swCanvas = document.createElement("canvas");
    swCanvas.width = 128;
    swCanvas.height = 128;
    const sctx = swCanvas.getContext("2d");
    sctx.fillStyle = "#64748b";
    sctx.fillRect(0, 0, 128, 128);
    sctx.strokeStyle = "#475569";
    sctx.lineWidth = 2;
    for (let p = 0; p < 128; p += 32) {
      sctx.strokeRect(p, 0, 32, 128);
      sctx.strokeRect(0, p, 128, 32);
    }
    const swTex = new THREE.CanvasTexture(swCanvas);
    swTex.wrapS = THREE.RepeatWrapping;
    swTex.wrapT = THREE.RepeatWrapping;
    swTex.repeat.set(2, 140);

    const asphaltMat = new THREE.MeshStandardMaterial({
      map: aspTex,
      roughness: 0.74,
      metalness: 0.04,
      envMapIntensity: 0.35,
    });
    const sidewalkMat = new THREE.MeshStandardMaterial({ map: swTex, roughness: 0.88, envMapIntensity: 0.2 });
    const whiteMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc });
    const yellowMat = new THREE.MeshBasicMaterial({ color: 0xfacc15 });

    // Compute dynamic corridor bounds from active intersections
    const sortedZs = Object.values(INTERSECTIONS).map(p => p.z).sort((a, b) => a - b);
    const zFirst = sortedZs.length ? sortedZs[0] : -120;
    const zLast = sortedZs.length ? sortedZs[sortedZs.length - 1] : 240;
    const zMin = zFirst - 100;
    const zMax = zLast + 100;
    const corridorLen = (zMax - zMin) + 20;
    const corridorCenterZ = (zMin + zMax) * 0.5;

    // Main N-S Arterial (width 22m)
    const nsRoad = new THREE.Mesh(new THREE.BoxGeometry(22, 0.06, corridorLen), asphaltMat);
    nsRoad.position.set(0, 0, corridorCenterZ);
    nsRoad.receiveShadow = true;
    this.scene.add(nsRoad);

    // Sidewalks along N-S road
    for (const sx of [-13.5, 13.5]) {
      const sw = new THREE.Mesh(new THREE.BoxGeometry(5, 0.22, corridorLen), sidewalkMat);
      sw.position.set(sx, 0.08, corridorCenterZ);
      sw.receiveShadow = true;
      this.scene.add(sw);
    }

    // Build road segment intervals between intersections
    const markingSegs = [];
    const dividerSegs = [];
    let prevMark = zMin;
    let prevDiv = zMin;
    for (const iz of sortedZs) {
      if (iz - 13 > prevMark) markingSegs.push([prevMark, iz - 13]);
      if (iz - 20 > prevDiv) dividerSegs.push([prevDiv, iz - 20]);
      prevMark = iz + 13;
      prevDiv = iz + 20;
    }
    if (zMax > prevMark) markingSegs.push([prevMark, zMax]);
    if (zMax > prevDiv) dividerSegs.push([prevDiv, zMax]);

    // Double yellow center lines & solid white curb edge lines (stopping cleanly at intersections)
    for (const [zStart, zEnd] of markingSegs) {
      const segLen = zEnd - zStart;
      const zMid = (zStart + zEnd) * 0.5;
      for (const ox of [-0.24, 0.24]) {
        const line = new THREE.Mesh(new THREE.PlaneGeometry(0.20, segLen), yellowMat);
        line.rotation.x = -Math.PI / 2;
        line.position.set(ox, 0.042, zMid);
        this.scene.add(line);
      }
      for (const ex of [-10.7, 10.7]) {
        const edge = new THREE.Mesh(new THREE.PlaneGeometry(0.20, segLen), whiteMat);
        edge.rotation.x = -Math.PI / 2;
        edge.position.set(ex, 0.042, zMid);
        this.scene.add(edge);
      }
    }

    // Indian black-and-yellow painted concrete road dividers & reflector bollards between intersections
    const divCanvas = document.createElement("canvas");
    divCanvas.width = 128;
    divCanvas.height = 32;
    const dctx = divCanvas.getContext("2d");
    dctx.fillStyle = "#facc15";
    dctx.fillRect(0, 0, 64, 32);
    dctx.fillStyle = "#111827";
    dctx.fillRect(64, 0, 64, 32);
    const divTex = new THREE.CanvasTexture(divCanvas);
    divTex.wrapS = THREE.RepeatWrapping;
    divTex.wrapT = THREE.RepeatWrapping;

    const medianMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.85 });
    const hazardMat = new THREE.MeshStandardMaterial({ color: 0xfacc15, emissive: 0x713f12, emissiveIntensity: 0.35, roughness: 0.4 });
    const addDivider = (cx, cz, len, isNS) => {
      const tex = divTex.clone();
      tex.needsUpdate = true;
      tex.repeat.set(Math.max(2, Math.round(len / 2.2)), 1);
      const railMat = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.6 });

      const base = new THREE.Mesh(
        new THREE.BoxGeometry(isNS ? 0.82 : len, 0.24, isNS ? len : 0.82),
        medianMat
      );
      base.position.set(cx, 0.12, cz);
      base.receiveShadow = true;
      const rail = new THREE.Mesh(
        new THREE.BoxGeometry(isNS ? 0.38 : Math.max(1, len - 0.6), 0.46, isNS ? Math.max(1, len - 0.6) : 0.38),
        railMat
      );
      rail.position.set(cx, 0.44, cz);
      rail.castShadow = true;
      const topFence = new THREE.Mesh(
        new THREE.BoxGeometry(isNS ? 0.08 : Math.max(1, len - 0.8), 0.08, isNS ? Math.max(1, len - 0.8) : 0.08),
        hazardMat
      );
      topFence.position.set(cx, 0.96, cz);
      this.scene.add(base, rail, topFence);
      for (const s of [-1, 1]) {
        const endOff = s * (len * 0.5 - 0.35);
        const bollard = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.85, 8), hazardMat);
        bollard.position.set(cx + (isNS ? 0 : endOff), 0.45, cz + (isNS ? endOff : 0));
        this.scene.add(bollard);
      }
    };

    for (const [zStart, zEnd] of dividerSegs) {
      addDivider(0, (zStart + zEnd) * 0.5, zEnd - zStart, true);
    }

    // Lane dividers N-S (at +-4.0 and +-7.5)
    for (let z = zMin; z <= zMax; z += 7.5) {
      let nearInt = false;
      for (const p of Object.values(INTERSECTIONS)) {
        if (Math.abs(z - p.z) < 16) nearInt = true;
      }
      if (nearInt) continue;
      for (const lx of [-4.0, -7.5, 4.0, 7.5]) {
        const dash = new THREE.Mesh(new THREE.PlaneGeometry(0.22, 3.8), whiteMat);
        dash.rotation.x = -Math.PI / 2;
        dash.position.set(lx, 0.043, z);
        this.scene.add(dash);
      }
    }

    // Helper to paint crisp lane arrows on pavement (RHD: drive on left)
    const paintArrow = (x, z, rotY, type) => {
      const grp = new THREE.Group();
      const stem = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 2.2), whiteMat);
      stem.rotation.x = -Math.PI / 2;
      grp.add(stem);
      if (type === "STRAIGHT" || type === "STRAIGHT_LEFT") {
        const head = new THREE.Mesh(new THREE.ConeGeometry(0.55, 0.9, 3), whiteMat);
        head.rotation.x = -Math.PI / 2;
        head.rotation.z = Math.PI;
        head.position.set(0, 0, -1.3);
        grp.add(head);
      }
      if (type === "RIGHT") {
        const arm = new THREE.Mesh(new THREE.PlaneGeometry(1.1, 0.3), whiteMat);
        arm.rotation.x = -Math.PI / 2;
        arm.position.set(0.45, 0, -0.7);
        const head = new THREE.Mesh(new THREE.ConeGeometry(0.45, 0.75, 3), whiteMat);
        head.rotation.x = -Math.PI / 2;
        head.rotation.z = Math.PI / 2;
        head.position.set(1.1, 0, -0.7);
        grp.add(arm, head);
      }
      if (type === "STRAIGHT_LEFT") {
        const arm = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.28), whiteMat);
        arm.rotation.x = -Math.PI / 2;
        arm.position.set(-0.45, 0, -0.3);
        const head = new THREE.Mesh(new THREE.ConeGeometry(0.4, 0.65, 3), whiteMat);
        head.rotation.x = -Math.PI / 2;
        head.rotation.z = -Math.PI / 2;
        head.position.set(-0.95, 0, -0.3);
        grp.add(arm, head);
      }
      grp.position.set(x, 0.048, z);
      grp.rotation.y = rotY;
      this.scene.add(grp);
    };

    // E-W Cross Streets at each intersection
    for (const [iid, pos] of Object.entries(INTERSECTIONS)) {
      const ewRoad = new THREE.Mesh(new THREE.BoxGeometry(280, 0.065, 22), asphaltMat);
      ewRoad.position.set(0, 0.002, pos.z);
      ewRoad.receiveShadow = true;
      this.scene.add(ewRoad);

      // E-W sidewalks
      for (const sz of [-13.5, 13.5]) {
        const sw = new THREE.Mesh(new THREE.BoxGeometry(280, 0.22, 5), sidewalkMat);
        sw.position.set(0, 0.08, pos.z + sz);
        sw.receiveShadow = true;
        this.scene.add(sw);
      }

      // E-W center double yellow & solid white edge lines (stopping cleanly at intersection box)
      for (const [xStart, xEnd] of [[-135, -13], [13, 135]]) {
        const segLen = xEnd - xStart;
        const xMid = (xStart + xEnd) * 0.5;
        for (const oz of [-0.24, 0.24]) {
          const line = new THREE.Mesh(new THREE.PlaneGeometry(segLen, 0.20), yellowMat);
          line.rotation.x = -Math.PI / 2;
          line.position.set(xMid, 0.043, pos.z + oz);
          this.scene.add(line);
        }
        for (const ez of [-10.7, 10.7]) {
          const edge = new THREE.Mesh(new THREE.PlaneGeometry(segLen, 0.20), whiteMat);
          edge.rotation.x = -Math.PI / 2;
          edge.position.set(xMid, 0.043, pos.z + ez);
          this.scene.add(edge);
        }
      }

      // E-W raised road dividers on both sides of the intersection
      for (const [xStart, xEnd] of [[-135, -20], [20, 135]]) {
        addDivider((xStart + xEnd) * 0.5, pos.z, xEnd - xStart, false);
      }

      // E-W lane dashes
      for (let x = -130; x <= 130; x += 7.5) {
        if (Math.abs(x) < 16) continue;
        for (const lz of [-4.0, -7.5, 4.0, 7.5]) {
          const dash = new THREE.Mesh(new THREE.PlaneGeometry(3.8, 0.22), whiteMat);
          dash.rotation.x = -Math.PI / 2;
          dash.position.set(x, 0.043, pos.z + lz);
          this.scene.add(dash);
        }
      }

      // Pavement lane arrows on all 4 approaches before stop line (RHD: drive on left)
      // Southbound (coming from North, x > 0, moving +Z -> rotY = Math.PI)
      paintArrow(2.25, pos.z - 21, Math.PI, "RIGHT");
      paintArrow(5.75, pos.z - 21, Math.PI, "STRAIGHT");
      paintArrow(9.25, pos.z - 21, Math.PI, "STRAIGHT_LEFT");
      // Northbound (coming from South, x < 0, moving -Z -> rotY = 0)
      paintArrow(-2.25, pos.z + 21, 0, "RIGHT");
      paintArrow(-5.75, pos.z + 21, 0, "STRAIGHT");
      paintArrow(-9.25, pos.z + 21, 0, "STRAIGHT_LEFT");
      // Eastbound (coming from West, z < 0, moving +X -> rotY = -Math.PI / 2)
      paintArrow(-21, pos.z - 2.25, -Math.PI / 2, "RIGHT");
      paintArrow(-21, pos.z - 5.75, -Math.PI / 2, "STRAIGHT");
      paintArrow(-21, pos.z - 9.25, -Math.PI / 2, "STRAIGHT_LEFT");
      // Westbound (coming from East, z > 0, moving -X -> rotY = Math.PI / 2)
      paintArrow(21, pos.z + 2.25, Math.PI / 2, "RIGHT");
      paintArrow(21, pos.z + 5.75, Math.PI / 2, "STRAIGHT");
      paintArrow(21, pos.z + 9.25, Math.PI / 2, "STRAIGHT_LEFT");

      // Stop lines & Zebra crosswalks (white stop bar at +-15.0m, crosswalk at +-12.5m)
      for (const s of [-15.0, 15.0]) {
        const stopNS = new THREE.Mesh(new THREE.PlaneGeometry(10.6, 0.65), whiteMat);
        stopNS.rotation.x = -Math.PI / 2;
        stopNS.position.set(s < 0 ? 5.5 : -5.5, 0.048, pos.z + s);
        this.scene.add(stopNS);

        const stopEW = new THREE.Mesh(new THREE.PlaneGeometry(0.65, 10.6), whiteMat);
        stopEW.rotation.x = -Math.PI / 2;
        stopEW.position.set(s, 0.048, pos.z + (s < 0 ? -5.5 : 5.5));
        this.scene.add(stopEW);
      }

      // Crosswalks
      for (let k = -9; k <= 9; k += 2.0) {
        for (const cz of [-12.5, 12.5]) {
          const stripe = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 2.4), whiteMat);
          stripe.rotation.x = -Math.PI / 2;
          stripe.position.set(k, 0.045, pos.z + cz);
          this.scene.add(stripe);
        }
        for (const cx of [-12.5, 12.5]) {
          const stripe = new THREE.Mesh(new THREE.PlaneGeometry(2.4, 0.9), whiteMat);
          stripe.rotation.x = -Math.PI / 2;
          stripe.position.set(cx, 0.045, pos.z + k);
          this.scene.add(stripe);
        }
      }
    }

    // Side road & parking area near INT_B
    const parkLot = new THREE.Mesh(new THREE.BoxGeometry(30, 0.05, 24), new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.9 }));
    parkLot.position.set(34, 0.01, -34);
    this.scene.add(parkLot);
    for (let px = 23; px <= 45; px += 4.2) {
      const slot = new THREE.Mesh(new THREE.PlaneGeometry(0.15, 5.5), whiteMat);
      slot.rotation.x = -Math.PI / 2;
      slot.position.set(px, 0.04, -27);
      this.scene.add(slot);
    }
  }

  _buildBuildingsAndProps() {
    // Procedural Indian urban facade textures (reused across buildings for 60fps)
    const makeFacadeMat = (wallHex, winHex, isGlassTower = false) => {
      const c = document.createElement("canvas");
      c.width = 256;
      c.height = 512;
      const ctx = c.getContext("2d");
      ctx.fillStyle = wallHex;
      ctx.fillRect(0, 0, 256, 512);

      const rows = 10;
      const cols = 4;
      const rowH = 512 / rows;
      const colW = 256 / cols;
      for (let r = 0; r < rows - 1; r++) {
        // Floor slab ledge
        ctx.fillStyle = "rgba(0,0,0,0.14)";
        ctx.fillRect(0, r * rowH + rowH - 5, 256, 5);
        for (let col = 0; col < cols; col++) {
          const x = col * colW + 10;
          const y = r * rowH + 10;
          const w = colW - 20;
          const h = rowH - 22;
          ctx.fillStyle = "#1e293b";
          ctx.fillRect(x - 2, y - 2, w + 4, h + 4);
          ctx.fillStyle = isGlassTower ? "#38bdf8" : winHex;
          ctx.fillRect(x, y, w, h);
          // Window mullion
          ctx.fillStyle = "rgba(255,255,255,0.22)";
          ctx.fillRect(x + w * 0.48, y, 2, h);
        }
      }
      // Ground floor commercial shutter / storefront band
      ctx.fillStyle = "#334155";
      ctx.fillRect(0, 512 - rowH, 256, rowH);

      const tex = new THREE.CanvasTexture(c);
      tex.wrapS = THREE.RepeatWrapping;
      tex.wrapT = THREE.RepeatWrapping;
      return new THREE.MeshStandardMaterial({ map: tex, roughness: isGlassTower ? 0.25 : 0.78, metalness: isGlassTower ? 0.4 : 0.05 });
    };

    const facadeMats = [
      makeFacadeMat("#f5e6d3", "#93c5fd", false), // Warm sandstone / cream
      makeFacadeMat("#fde68a", "#bae6fd", false), // Pastel ochre
      makeFacadeMat("#fed7aa", "#7dd3fc", false), // Terracotta peach
      makeFacadeMat("#e2e8f0", "#60a5fa", false), // Off-white residential
      makeFacadeMat("#1e293b", "#38bdf8", true),  // Modern glass corporate
    ];
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.9 });
    const tankMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45 });
    const tankBlueMat = new THREE.MeshStandardMaterial({ color: 0x0284c7, roughness: 0.45 });
    const awningCols = [0xdc2626, 0x16a34a, 0xea580c, 0x2563eb, 0xd97706];
    const shopNames = ["MEDICAL STORE", "CHAI & SNACKS", "SUPERMARKET", "MOBILE CARE", "BAKERY & SWEETS", "BANK & ATM"];

    const makeShopSign = (label, bgHex) => {
      const c = document.createElement("canvas");
      c.width = 256;
      c.height = 64;
      const ctx = c.getContext("2d");
      ctx.fillStyle = bgHex;
      ctx.fillRect(0, 0, 256, 64);
      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 4;
      ctx.strokeRect(4, 4, 248, 56);
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 24px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, 128, 34);
      return new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(c) });
    };
    const shopSignMats = [
      makeShopSign(shopNames[0], "#b91c1c"),
      makeShopSign(shopNames[1], "#c2410c"),
      makeShopSign(shopNames[2], "#15803d"),
      makeShopSign(shopNames[3], "#1d4ed8"),
      makeShopSign(shopNames[4], "#b45309"),
      makeShopSign(shopNames[5], "#0f172a"),
    ];

    // City blocks around the 4 intersections
    const zBlocks = [-180, -60, 60, 180, 300];
    const xCols = [-75, -36, 36, 75];

    for (const bz of zBlocks) {
      for (const bx of xCols) {
        if (Math.abs(bx - 36) < 2 && Math.abs(bz + 60) < 30) continue; // Keep parking lot clear
        const seed = Math.abs(bx * 13 + bz * 17);
        const w = 18 + (Math.abs(bx * 7 + bz * 3) % 10);
        const d = 22 + (Math.abs(bx * 5 + bz * 11) % 14);
        const h = 14 + (seed % 34);
        const fMat = facadeMats[seed % facadeMats.length];

        const bldg = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), fMat);
        bldg.position.set(bx, h / 2, bz);
        bldg.castShadow = true;
        bldg.receiveShadow = true;
        this.scene.add(bldg);

        // Rooftop parapet + Syntex-style water tanks
        const parapet = new THREE.Mesh(new THREE.BoxGeometry(w + 0.4, 0.9, d + 0.4), roofMat);
        parapet.position.set(bx, h + 0.45, bz);
        this.scene.add(parapet);

        const tank = new THREE.Mesh(
          new THREE.CylinderGeometry(0.95, 0.95, 2.0, 10),
          seed % 2 === 0 ? tankMat : tankBlueMat
        );
        tank.position.set(bx + (bx < 0 ? -w * 0.25 : w * 0.25), h + 1.8, bz - d * 0.22);
        this.scene.add(tank);

        // Stepped upper crown / penthouse on taller towers for a rich GTA-style skyline
        if (h > 30) {
          const crownH = 5 + (seed % 7);
          const crown = new THREE.Mesh(new THREE.BoxGeometry(w * 0.62, crownH, d * 0.62), fMat);
          crown.position.set(bx, h + crownH * 0.5, bz);
          crown.castShadow = true;
          this.scene.add(crown);
          const neonCol = seed % 2 === 0 ? 0x38bdf8 : 0xf43f5e;
          const neonTrim = new THREE.Mesh(
            new THREE.BoxGeometry(w * 0.64, 0.35, d * 0.64),
            new THREE.MeshBasicMaterial({ color: neonCol })
          );
          neonTrim.position.set(bx, h + crownH + 0.1, bz);
          this.scene.add(neonTrim);
        }

        // Street-facing shop awnings & Indian shop signboards on inner avenue buildings
        if (Math.abs(bx) < 45) {
          const faceX = bx < 0 ? bx + w * 0.5 + 0.65 : bx - w * 0.5 - 0.65;
          const awning = new THREE.Mesh(
            new THREE.BoxGeometry(1.4, 0.22, d * 0.72),
            new THREE.MeshStandardMaterial({ color: awningCols[seed % awningCols.length], roughness: 0.6 })
          );
          awning.position.set(faceX, 3.6, bz);
          awning.rotation.z = bx < 0 ? -0.22 : 0.22;
          this.scene.add(awning);

          const sign = new THREE.Mesh(new THREE.BoxGeometry(0.18, 1.3, 6.2), shopSignMats[seed % shopSignMats.length]);
          sign.position.set(bx < 0 ? bx + w * 0.5 + 0.15 : bx - w * 0.5 - 0.15, 4.6, bz);
          this.scene.add(sign);
        }
      }
    }

    // Indian Green Overhead Highway Direction Gantry before INT_B (placed at z=-58m, clear of radar cameras)
    const gantryMat = new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.7, roughness: 0.35 });
    for (const gx of [-12.2, 12.2]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.26, 7.6, 8), gantryMat);
      post.position.set(gx, 3.8, -58);
      this.scene.add(post);
    }
    const beam = new THREE.Mesh(new THREE.BoxGeometry(25.2, 0.35, 0.35), gantryMat);
    beam.position.set(0, 7.4, -58);
    this.scene.add(beam);

    const gCanvas = document.createElement("canvas");
    gCanvas.width = 512;
    gCanvas.height = 128;
    const gctx = gCanvas.getContext("2d");
    gctx.fillStyle = "#15803d";
    gctx.fillRect(0, 0, 512, 128);
    gctx.strokeStyle = "#ffffff";
    gctx.lineWidth = 6;
    gctx.strokeRect(6, 6, 500, 116);
    gctx.fillStyle = "#ffffff";
    gctx.font = "bold 24px Segoe UI, sans-serif";
    gctx.textAlign = "center";
    gctx.fillText("CONNAUGHT PLACE ↑   |   MG ROAD →", 256, 52);
    gctx.fillStyle = "#fde047";
    gctx.font = "bold 20px Segoe UI, sans-serif";
    gctx.fillText("← RING ROAD   •   NH-48 CORRIDOR", 256, 94);
    const gBoard = new THREE.Mesh(
      new THREE.BoxGeometry(11.5, 2.7, 0.22),
      new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(gCanvas) })
    );
    gBoard.position.set(0, 7.2, -58);
    this.scene.add(gBoard);

    // Trees & Streetlights along main corridor
    const trunkMat = new THREE.MeshStandardMaterial({ color: 0x78350f });
    const leafMat = new THREE.MeshStandardMaterial({ color: 0x15803d, roughness: 0.85 });
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.7, roughness: 0.3 });

    for (let z = -200; z <= 320; z += 24) {
      let skip = false;
      for (const p of Object.values(INTERSECTIONS)) {
        if (Math.abs(z - p.z) < 18) skip = true;
      }
      if (skip) continue;

      for (const sx of [-15.2, 15.2]) {
        const tx = sx + (sx < 0 ? -1.2 : 1.2);
        if (Math.abs(z) % 48 === 0) {
          // Tall GTA-6-style Tropical Palm Tree
          const pTrunk = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.34, 6.2, 7), trunkMat);
          pTrunk.position.set(tx, 3.1, z + 6);
          pTrunk.castShadow = true;
          this.scene.add(pTrunk);
          for (let a = 0; a < 6; a++) {
            const frond = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.08, 2.8), leafMat);
            const ang = (a / 6) * Math.PI * 2;
            frond.position.set(tx + Math.sin(ang) * 1.1, 6.1, z + 6 + Math.cos(ang) * 1.1);
            frond.rotation.y = ang;
            frond.rotation.x = 0.32;
            frond.castShadow = true;
            this.scene.add(frond);
          }
        } else {
          // Multi-cluster organic foliage tree (no lollipop spheres)
          const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.30, 2.8, 7), trunkMat);
          trunk.position.set(tx, 1.4, z + 6);
          trunk.castShadow = true;
          this.scene.add(trunk);
          const leafMat2 = new THREE.MeshStandardMaterial({ color: 0x166534, roughness: 0.85 });
          for (const [ox, oy, oz, r, m] of [
            [0, 3.6, 0, 1.45, leafMat],
            [-0.75, 3.1, 0.45, 1.05, leafMat2],
            [0.75, 3.2, -0.45, 1.10, leafMat],
            [0.15, 4.3, 0.25, 0.95, leafMat2],
          ]) {
            const cl = new THREE.Mesh(new THREE.DodecahedronGeometry(r, 1), m);
            cl.position.set(tx + ox, oy, z + 6 + oz);
            cl.castShadow = true;
            this.scene.add(cl);
          }
        }

        // Streetlight pole
        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.14, 6.5, 6), poleMat);
        pole.position.set(sx, 3.25, z);
        this.scene.add(pole);
        const arm = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.12, 0.12), poleMat);
        arm.position.set(sx + (sx < 0 ? 0.8 : -0.8), 6.4, z);
        this.scene.add(arm);
        const bulbMat = new THREE.MeshBasicMaterial({ color: 0xfef08a });
        const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.22, 8, 8), bulbMat);
        bulb.position.set(sx + (sx < 0 ? 1.5 : -1.5), 6.25, z);
        this.scene.add(bulb);
        this.streetLights.push(bulb);
      }
    }
  }

  _buildTrafficSignals() {
    const poleMat = new THREE.MeshStandardMaterial({ color: 0xeab308, metalness: 0.45, roughness: 0.35 });
    const housingMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.5 });
    const backplateMat = new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.6 });

    const createSignalHead = (parent, lx, ly, lz, rotY) => {
      const head = new THREE.Group();
      const back = new THREE.Mesh(new THREE.BoxGeometry(0.95, 2.15, 0.12), backplateMat);
      const box = new THREE.Mesh(new THREE.BoxGeometry(0.75, 1.95, 0.55), housingMat);
      head.add(back, box);

      const rMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
      const yMat = new THREE.MeshBasicMaterial({ color: 0x332200 });
      const gMat = new THREE.MeshBasicMaterial({ color: 0x003311 });

      const rMesh = new THREE.Mesh(new THREE.SphereGeometry(0.24, 10, 10), rMat);
      const yMesh = new THREE.Mesh(new THREE.SphereGeometry(0.24, 10, 10), yMat);
      const gMesh = new THREE.Mesh(new THREE.SphereGeometry(0.24, 10, 10), gMat);
      rMesh.position.set(0, 0.58, 0.24);
      yMesh.position.set(0, 0.0, 0.24);
      gMesh.position.set(0, -0.58, 0.24);
      // Duplicate lenses on opposite side + top beacon for overhead Traffic Control visibility
      const r2 = rMesh.clone(); r2.position.z = -0.24;
      const y2 = yMesh.clone(); y2.position.z = -0.24;
      const g2 = gMesh.clone(); g2.position.z = -0.24;
      const topMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
      const topBeacon = new THREE.Mesh(new THREE.SphereGeometry(0.42, 10, 10), topMat);
      topBeacon.position.set(0, 1.25, 0);
      head.add(rMesh, yMesh, gMesh, r2, y2, g2, topBeacon);

      head.position.set(lx, ly, lz);
      head.rotation.y = rotY;
      parent.add(head);
      return { rMat, yMat, gMat, topMat };
    };

    for (const [iid, pos] of Object.entries(INTERSECTIONS)) {
      this.signalBulbs[iid] = { N: [], S: [], E: [], W: [], N_L: [], S_L: [], E_L: [], W_L: [], sprite: null };

      // 4 near-side city cantilever mast-arm poles positioned right at the white stop line (+-15.2m, RHD)
      const mastConfigs = [
        // Facing Northbound traffic (coming from SOUTH on x < 0 side, stop line at z = +15.0)
        { px: -12.2, pz: 15.2, armDx: 10.5, armDz: 0, rotY: 0, key: "S", leftKey: "S_L" },
        // Facing Southbound traffic (coming from NORTH on x > 0 side, stop line at z = -15.0)
        { px: 12.2, pz: -15.2, armDx: -10.5, armDz: 0, rotY: Math.PI, key: "N", leftKey: "N_L" },
        // Facing Eastbound traffic (coming from WEST on z < 0 side, stop line at x = -15.0)
        { px: -15.2, pz: -12.2, armDx: 0, armDz: 10.5, rotY: -Math.PI / 2, key: "W", leftKey: "W_L" },
        // Facing Westbound traffic (coming from EAST on z > 0 side, stop line at x = +15.0)
        { px: 15.2, pz: 12.2, armDx: 0, armDz: -10.5, rotY: Math.PI / 2, key: "E", leftKey: "E_L" },
      ];

      for (const cfg of mastConfigs) {
        const grp = new THREE.Group();
        grp.position.set(pos.x + cfg.px, 0, pos.z + cfg.pz);

        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.24, 6.8, 10), poleMat);
        pole.position.y = 3.4;
        grp.add(pole);

        const armLen = Math.hypot(cfg.armDx, cfg.armDz);
        const arm = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.14, armLen, 8), poleMat);
        arm.position.set(cfg.armDx * 0.5, 6.5, cfg.armDz * 0.5);
        if (cfg.armDx !== 0) arm.rotation.z = Math.PI / 2;
        else arm.rotation.x = Math.PI / 2;
        grp.add(arm);

        // Main through signal head (over middle lane) & Left-turn signal head (near tip of arm)
        const thruHead = createSignalHead(grp, cfg.armDx * 0.55, 5.5, cfg.armDz * 0.55, cfg.rotY);
        const leftHead = createSignalHead(grp, cfg.armDx * 0.92, 5.5, cfg.armDz * 0.92, cfg.rotY);
        this.signalBulbs[iid][cfg.key].push(thruHead);
        this.signalBulbs[iid][cfg.leftKey].push(leftHead);

        this.scene.add(grp);
      }

      // Floating 3D info panel above intersection
      const canvas = document.createElement("canvas");
      canvas.width = 512;
      canvas.height = 160;
      const tex = new THREE.CanvasTexture(canvas);
      const spriteMat = new THREE.SpriteMaterial({ map: tex, transparent: true });
      const sprite = new THREE.Sprite(spriteMat);
      sprite.position.set(pos.x, 11.5, pos.z);
      sprite.scale.set(9.2, 2.8, 1);
      this.scene.add(sprite);
      this.signalBulbs[iid].sprite = { sprite, canvas, ctx: canvas.getContext("2d"), tex, lastText: "" };
    }
  }

  _buildRain() {
    const count = 1600;
    const geo = new THREE.BufferGeometry();
    const pos = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      pos[i * 3] = (Math.random() - 0.5) * 180;
      pos[i * 3 + 1] = Math.random() * 55;
      pos[i * 3 + 2] = (Math.random() - 0.5) * 260;
    }
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const mat = new THREE.PointsMaterial({ color: 0x93c5fd, size: 0.35, transparent: true, opacity: 0.65 });
    this.rainParticles = new THREE.Points(geo, mat);
    this.rainParticles.visible = false;
    this.scene.add(this.rainParticles);
  }

  updateSignals(signalsData) {
    if (!signalsData) return;
    for (const [iid, info] of Object.entries(signalsData)) {
      const entry = this.signalBulbs[iid];
      if (!entry) continue;
      const st = info.states || {};
      const applyLens = (list, col) => {
        const hex = col === "GREEN" ? 0x22c55e : (col === "YELLOW" ? 0xfacc15 : 0xff2222);
        for (const b of list || []) {
          b.rMat.color.setHex(col === "RED" ? 0xff2222 : 0x330000);
          b.yMat.color.setHex(col === "YELLOW" ? 0xfacc15 : 0x332200);
          b.gMat.color.setHex(col === "GREEN" ? 0x22c55e : 0x003311);
          if (b.topMat) b.topMat.color.setHex(hex);
        }
      };
      applyLens(entry.N, st.NORTH_THRU || "RED");
      applyLens(entry.S, st.SOUTH_THRU || "RED");
      applyLens(entry.E, st.EAST_THRU || "RED");
      applyLens(entry.W, st.WEST_THRU || "RED");
      applyLens(entry.N_L, st.NORTH_LEFT || "RED");
      applyLens(entry.S_L, st.SOUTH_LEFT || "RED");
      applyLens(entry.E_L, st.EAST_LEFT || "RED");
      applyLens(entry.W_L, st.WEST_LEFT || "RED");

      // Update floating 3D sprite panel
      const sp = entry.sprite;
      let line1 = `${iid} • ${info.phase || ""}`;
      let line2 = `Remaining: ${info.remaining ?? 0}s`;
      let bg = "rgba(15, 23, 42, 0.85)";
      const nsGreen = st.NORTH_THRU === "GREEN" || st.SOUTH_THRU === "GREEN";
      const ewGreen = st.EAST_THRU === "GREEN" || st.WEST_THRU === "GREEN";
      let border = nsGreen ? "#22c55e" : (ewGreen ? "#38bdf8" : "#eab308");
      if (info.emergency && info.emergency_banner) {
        line1 = `EMERGENCY PRIORITY (${info.emergency_banner.approach})`;
        line2 = `${info.emergency_banner.subtype.toUpperCase()} ETA: ${info.emergency_banner.eta}s`;
        bg = "rgba(153, 27, 27, 0.92)";
        border = "#ef4444";
      }
      const key = `${line1}|${line2}|${border}`;
      if (sp.lastText !== key) {
        sp.lastText = key;
        const ctx = sp.ctx;
        ctx.clearRect(0, 0, 512, 160);
        ctx.fillStyle = bg;
        ctx.strokeStyle = border;
        ctx.lineWidth = 6;
        ctx.beginPath();
        ctx.roundRect(8, 8, 496, 144, 18);
        ctx.fill();
        ctx.stroke();

        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 28px Segoe UI, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(line1, 256, 62);
        ctx.fillStyle = info.emergency ? "#fde047" : "#38bdf8";
        ctx.font = "bold 32px Segoe UI, sans-serif";
        ctx.fillText(line2, 256, 114);
        sp.tex.needsUpdate = true;
      }
    }
  }

  updateEnvironment(dt, isNight, isRain, playerPos) {
    this.isNight = isNight;
    this.isRain = isRain;
    this.sunLight.intensity = isNight ? 0.25 : 1.48;
    this.hemiLight.intensity = isNight ? 0.36 : 0.92;
    if (this.skyDome) this.skyDome.visible = !isNight && !isRain;
    this.scene.background = new THREE.Color(isNight ? 0x050814 : (isRain ? 0x475569 : 0x38bdf8));
    this.scene.fog = new THREE.FogExp2(isNight ? 0x050814 : (isRain ? 0x475569 : 0xfed7aa), isRain ? 0.0055 : 0.0016);
    for (const m of this.windowMats) {
      m.emissiveIntensity = isNight ? 0.95 : 0.12;
    }

    // Animate rain
    if (this.rainParticles) {
      this.rainParticles.visible = isRain;
      if (isRain) {
        this.rainParticles.position.set(playerPos.x, 0, playerPos.z);
        const arr = this.rainParticles.geometry.attributes.position.array;
        for (let i = 0; i < arr.length; i += 3) {
          arr[i + 1] -= 38 * dt;
          if (arr[i + 1] < 0) arr[i + 1] = 55;
        }
        this.rainParticles.geometry.attributes.position.needsUpdate = true;
      }
    }
  }
}
