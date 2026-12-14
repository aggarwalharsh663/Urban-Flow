/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// 3D Procedural Vehicle Renderer with smooth interpolation, lights, and emergency sirens
class VehicleRenderer {
  constructor(scene) {
    this.scene = scene;
    this.meshes = new Map(); // id -> { group, data, brakeMat, sirenL, sirenR }
    this.priorityMeshes = [];
    this.darkMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.72 });
    this.trimMat = new THREE.MeshStandardMaterial({ color: 0x1f2937, roughness: 0.6, metalness: 0.3 });
    this.chromeMat = new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.10, metalness: 0.96, envMapIntensity: 1.6 });
    this.glassMat = new THREE.MeshPhysicalMaterial({
      color: 0x050810,
      roughness: 0.02,
      metalness: 0.92,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      envMapIntensity: 1.85,
    });
    this.hlMat = new THREE.MeshBasicMaterial({ color: 0xfffbeb });
    this.hlGlowMat = new THREE.MeshBasicMaterial({ color: 0xfef08a, transparent: true, opacity: 0.11, depthWrite: false });
    this.shadowMat = new THREE.MeshBasicMaterial({ color: 0x020617, transparent: true, opacity: 0.42, depthWrite: false });
    this.plateMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc });
    this.riderPantsMat = new THREE.MeshStandardMaterial({ color: 0x1e3a5f, roughness: 0.8 });
    this.riderJacketMat = new THREE.MeshStandardMaterial({ color: 0x1f2937, roughness: 0.7 });
    this.helmetMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.18, metalness: 0.25 });

    // Car/Truck wheels
    this.wheelGeo = new THREE.CylinderGeometry(0.35, 0.35, 0.24, 14);
    this.wheelGeo.rotateZ(Math.PI / 2);
    this.rimGeo = new THREE.CylinderGeometry(0.21, 0.21, 0.26, 10);
    this.rimGeo.rotateZ(Math.PI / 2);

    // Realistic Torus tire + alloy hub for two-wheelers
    this.bTireGeo = new THREE.TorusGeometry(0.24, 0.065, 8, 16);
    this.bTireGeo.rotateY(Math.PI / 2);
    this.bRimGeo = new THREE.CylinderGeometry(0.18, 0.18, 0.07, 12);
    this.bRimGeo.rotateZ(Math.PI / 2);
    this.bHubGeo = new THREE.CylinderGeometry(0.06, 0.06, 0.12, 8);
    this.bHubGeo.rotateZ(Math.PI / 2);
  }

  _createVehicleMesh(v) {
    const grp = new THREE.Group();
    const col = new THREE.Color(v.col);
    const bodyMat = new THREE.MeshPhysicalMaterial({
      color: col,
      roughness: 0.14,
      metalness: 0.70,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
      envMapIntensity: 1.7,
    });
    const darkMat = this.darkMat;
    const trimMat = this.trimMat;
    const chromeMat = this.chromeMat;
    const glassMat = this.glassMat;

    const L = v.len;
    const W = v.wid;
    const H = v.hei;

    const addBox = (w, h, l, mat, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), mat);
      m.position.set(x, y, z);
      if (rx) m.rotation.x = rx;
      if (ry) m.rotation.y = ry;
      if (rz) m.rotation.z = rz;
      grp.add(m);
      return m;
    };

    const addCyl = (rt, rb, h, seg, mat, x = 0, y = 0, z = 0, rx = 0, rz = 0) => {
      const m = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, seg), mat);
      m.position.set(x, y, z);
      if (rx) m.rotation.x = rx;
      if (rz) m.rotation.z = rz;
      grp.add(m);
      return m;
    };

    if (v.vclass === "BIKE") {
      const isScooter = v.subtype === "Scooter";
      const isSport = v.subtype === "Sports Bike";
      const wheelZ = L * 0.34;
      const wheelR = isScooter ? 0.24 : 0.30;

      // 2 Realistic Torus Wheels + Alloy Hubs + Mudguards
      for (const wz of [wheelZ, -wheelZ]) {
        const tire = new THREE.Mesh(this.bTireGeo, darkMat);
        tire.position.set(0, wheelR, wz);
        if (!isScooter) tire.scale.set(1, 1.22, 1.22);
        const rim = new THREE.Mesh(this.bRimGeo, chromeMat);
        rim.position.set(0, wheelR, wz);
        const hub = new THREE.Mesh(this.bHubGeo, trimMat);
        hub.position.set(0, wheelR, wz);
        grp.add(tire, rim, hub);
      }
      // Front & Rear Fenders
      addBox(0.18, 0.05, 0.38, bodyMat, 0, wheelR * 2 + 0.03, wheelZ, -0.2);
      addBox(0.18, 0.05, 0.36, darkMat, 0, wheelR * 1.85, -wheelZ, 0.35);

      // Twin Front Telescopic Forks + Steering Stem
      for (const fx of [-0.09, 0.09]) {
        addCyl(0.025, 0.025, 0.62, 8, chromeMat, fx, 0.56, wheelZ - 0.12, -0.36);
      }

      if (isScooter) {
        // Indian Scooter (Activa/Jupiter style): flat floorboard, curved front apron, rear body cowl
        addBox(0.36, 0.08, 0.52, trimMat, 0, 0.28, 0.06);
        addBox(0.38, 0.54, 0.16, bodyMat, 0, 0.56, wheelZ - 0.14, -0.22);
        addBox(0.40, 0.30, 0.72, bodyMat, 0, 0.54, -0.22);
        addBox(0.28, 0.10, 0.56, darkMat, 0, 0.73, -0.20); // Padded seat
        // Handlebar cowl + mirrors
        addBox(0.34, 0.14, 0.16, bodyMat, 0, 0.92, wheelZ - 0.24);
        addBox(0.62, 0.04, 0.04, darkMat, 0, 0.92, wheelZ - 0.24);
        addCyl(0.035, 0.035, 0.08, 8, chromeMat, -0.24, 1.00, wheelZ - 0.22, 0, 0.2);
        addCyl(0.035, 0.035, 0.08, 8, chromeMat, 0.24, 1.00, wheelZ - 0.22, 0, -0.2);
        addBox(0.10, 0.06, 0.03, darkMat, -0.26, 1.04, wheelZ - 0.22);
        addBox(0.10, 0.06, 0.03, darkMat, 0.26, 1.04, wheelZ - 0.22);
      } else {
        // Motorcycle / Sports Bike: engine block, sculpted fuel tank, side fairing, seat, muffler
        addBox(0.26, 0.28, 0.40, trimMat, 0, 0.42, 0.04); // Engine
        addCyl(0.11, 0.13, 0.44, 10, bodyMat, 0, 0.75, 0.16, Math.PI / 2 - 0.15); // Fuel tank
        addBox(0.24, 0.09, 0.52, darkMat, 0, 0.72, -0.24, -0.06); // Seat
        if (isSport) {
          addBox(0.32, 0.34, 0.42, bodyMat, 0, 0.68, wheelZ - 0.16, -0.45); // Front fairing
          addBox(0.24, 0.16, 0.10, glassMat, 0, 0.88, wheelZ - 0.18, -0.55); // Windscreen
        } else {
          // Classic round headlight nacelle + chrome muffler
          addCyl(0.09, 0.09, 0.12, 10, chromeMat, 0, 0.78, wheelZ - 0.08, Math.PI / 2);
        }
        // Chrome exhaust muffler on right side
        addCyl(0.045, 0.04, 0.56, 8, chromeMat, 0.18, 0.34, -0.28, Math.PI / 2 - 0.12);
        // Handlebars + mirrors
        addBox(0.68, 0.035, 0.035, darkMat, 0, 0.88, wheelZ - 0.24);
        addBox(0.10, 0.06, 0.03, darkMat, -0.26, 0.98, wheelZ - 0.22);
        addBox(0.10, 0.06, 0.03, darkMat, 0.26, 0.98, wheelZ - 0.22);
      }

      // Realistic Seated Rider (legs, torso, arms, full-face helmet + visor)
      const lean = isSport ? 0.42 : (isScooter ? 0.06 : 0.16);
      // Thighs + Shins
      for (const side of [-1, 1]) {
        const lx = side * (isScooter ? 0.14 : 0.17);
        addCyl(0.075, 0.065, 0.34, 8, this.riderPantsMat, lx, 0.66, -0.04, 1.05);
        addCyl(0.06, 0.05, 0.34, 8, this.riderPantsMat, lx, 0.44, 0.10, -0.15);
      }
      // Torso + Jacket
      addCyl(0.15, 0.13, 0.46, 10, this.riderJacketMat, 0, 0.98, -0.14 + lean * 0.18, lean);
      // Arms reaching to handlebars
      for (const side of [-1, 1]) {
        addCyl(0.048, 0.04, 0.40, 8, this.riderJacketMat, side * 0.20, 0.98, 0.08, 1.15 - lean * 0.3);
      }
      // Full-face Helmet + Dark Visor
      const hY = isSport ? 1.24 : 1.32;
      const hZ = -0.10 + lean * 0.38;
      const helmet = new THREE.Mesh(new THREE.SphereGeometry(0.155, 12, 10), this.helmetMat);
      helmet.position.set(0, hY, hZ);
      helmet.scale.set(0.92, 1.0, 1.12);
      grp.add(helmet);
      addBox(0.22, 0.08, 0.12, glassMat, 0, hY + 0.01, hZ + 0.11);
    } else if (v.vclass === "BUS") {
      const isSchool = v.subtype === "School Bus";
      // Lower skirt + main body
      addBox(W, H * 0.46, L, bodyMat, 0, H * 0.35, 0).castShadow = true;
      // Dark tinted window band + vertical pillars + solid roof cap
      addBox(W * 0.98, H * 0.34, L * 0.92, glassMat, 0, H * 0.68, 0.04);
      for (let pz = -L * 0.36; pz <= L * 0.36; pz += L * 0.18) {
        addBox(W + 0.02, H * 0.35, 0.16, bodyMat, 0, H * 0.68, pz);
      }
      addBox(W * 0.98, H * 0.12, L * 0.98, bodyMat, 0, H * 0.90, 0);
      // Destination LED sign + AC units + bumpers + side mirrors
      addBox(W * 0.56, 0.18, 0.08, new THREE.MeshBasicMaterial({ color: 0xf59e0b }), 0, H * 0.84, L * 0.50);
      addBox(W * 0.52, 0.20, L * 0.28, chromeMat, 0, H * 0.98, -0.4);
      addBox(W * 1.02, 0.20, 0.18, trimMat, 0, 0.28, L * 0.50);
      addBox(W * 1.02, 0.20, 0.18, trimMat, 0, 0.28, -L * 0.50);
      addBox(0.16, 0.24, 0.10, darkMat, -W * 0.55, H * 0.58, L * 0.44);
      addBox(0.16, 0.24, 0.10, darkMat, W * 0.55, H * 0.58, L * 0.44);
      if (isSchool) {
        addBox(W + 0.03, 0.08, L * 0.94, darkMat, 0, H * 0.44, 0);
      }
    } else if (v.vclass === "TRUCK") {
      // Chassis rails + Indian highway truck cab + cargo body
      addBox(W * 0.72, 0.22, L * 0.92, trimMat, 0, 0.34, 0);
      const cabCol = v.subtype === "Delivery Truck" ? bodyMat : new THREE.MeshStandardMaterial({ color: 0xea580c, roughness: 0.32, metalness: 0.35 });
      addBox(W * 0.94, H * 0.46, L * 0.28, cabCol, 0, H * 0.36, L * 0.34).castShadow = true;
      addBox(W * 0.90, H * 0.28, L * 0.22, cabCol, 0, H * 0.72, L * 0.31);
      addBox(W * 0.86, H * 0.24, 0.08, glassMat, 0, H * 0.70, L * 0.425);
      addBox(W * 0.58, H * 0.22, 0.08, chromeMat, 0, H * 0.34, L * 0.485);
      addBox(W * 0.98, 0.20, 0.18, trimMat, 0, 0.26, L * 0.49);
      addBox(0.12, 0.26, 0.10, darkMat, -W * 0.53, H * 0.62, L * 0.38);
      addBox(0.12, 0.26, 0.10, darkMat, W * 0.53, H * 0.62, L * 0.38);
      addBox(0.10, H * 0.55, 0.10, chromeMat, -W * 0.44, H * 0.72, L * 0.20);
      // Cargo box with rear roll-up door + yellow/red Indian rear bumper bar
      addBox(W, H * 0.78, L * 0.68, bodyMat, 0, H * 0.54, -L * 0.16).castShadow = true;
      addBox(W * 0.86, H * 0.66, 0.06, chromeMat, 0, H * 0.52, -L * 0.505);
      addBox(W * 0.96, 0.16, 0.16, new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.5 }), 0, 0.28, -L * 0.50);
    } else if (v.subtype === "Ambulance") {
      addBox(W * 0.94, H * 0.42, L * 0.32, bodyMat, 0, H * 0.32, L * 0.33).castShadow = true;
      addBox(W * 0.88, H * 0.30, L * 0.24, glassMat, 0, H * 0.62, L * 0.28);
      addBox(W * 0.88, 0.08, L * 0.24, bodyMat, 0, H * 0.78, L * 0.27);
      addBox(W, H * 0.76, L * 0.66, bodyMat, 0, H * 0.52, -L * 0.16).castShadow = true;
      const redMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
      addBox(W + 0.03, 0.20, L * 0.96, redMat, 0, H * 0.38, 0);
      addBox(W + 0.05, 0.52, 0.16, redMat, 0, H * 0.66, -L * 0.16);
      addBox(W + 0.05, 0.16, 0.52, redMat, 0, H * 0.66, -L * 0.16);
      addBox(W * 1.02, 0.18, 0.18, trimMat, 0, 0.24, L * 0.50);
      addBox(W * 1.02, 0.18, 0.22, chromeMat, 0, 0.24, -L * 0.50);
    } else if (v.subtype === "Fire Truck") {
      addBox(W * 0.96, H * 0.72, L * 0.32, bodyMat, 0, H * 0.48, L * 0.33).castShadow = true;
      addBox(W * 0.90, H * 0.26, 0.08, glassMat, 0, H * 0.68, L * 0.495);
      addBox(W, H * 0.68, L * 0.66, bodyMat, 0, H * 0.48, -L * 0.16).castShadow = true;
      addBox(W + 0.03, H * 0.42, L * 0.54, chromeMat, 0, H * 0.44, -L * 0.16);
      addBox(W * 0.45, 0.16, L * 0.78, chromeMat, 0, H * 0.88, -L * 0.08);
      addBox(W * 1.02, 0.20, 0.20, chromeMat, 0, 0.28, L * 0.50);
    } else {
      // Cars (Sedan, Hatchback, SUV, Indian Kaali-Peeli / Yellow Taxi, Police)
      const isSUV = v.subtype === "SUV";
      const isHatch = v.subtype === "Hatchback";
      const cabLen = isSUV ? L * 0.64 : (isHatch ? L * 0.58 : L * 0.48);
      const cabZ = isSUV ? -L * 0.08 : (isHatch ? -L * 0.10 : -L * 0.04);

      // Lower chassis + sculpted hood/fender beltline
      addBox(W, H * 0.38, L * 0.96, bodyMat, 0, H * 0.32, 0).castShadow = true;
      // Angled front & rear windshields + cabin glass + body roof
      addBox(W * 0.84, H * 0.32, cabLen * 0.74, glassMat, 0, H * 0.68, cabZ);
      addBox(W * 0.82, 0.06, H * 0.44, glassMat, 0, H * 0.65, cabZ + cabLen * 0.44, -0.78); // Sloped front windshield
      addBox(W * 0.82, 0.06, H * 0.40, glassMat, 0, H * 0.65, cabZ - cabLen * 0.44, isSUV ? 0.28 : 0.72); // Sloped rear glass
      addBox(W * 0.86, 0.08, cabLen * 0.78, bodyMat, 0, H * 0.86, cabZ);
      // Front & rear bumpers, radiator grille, license plates & side mirrors
      addBox(W * 1.02, 0.18, 0.16, trimMat, 0, 0.24, L * 0.49);
      addBox(W * 1.02, 0.18, 0.16, trimMat, 0, 0.24, -L * 0.49);
      addBox(W * 0.46, 0.16, 0.06, chromeMat, 0, H * 0.30, L * 0.505);
      addBox(0.36, 0.11, 0.04, this.plateMat, 0, 0.25, -L * 0.515);
      addBox(0.14, 0.10, 0.08, bodyMat, -W * 0.54, H * 0.52, cabZ + cabLen * 0.35);
      addBox(0.14, 0.10, 0.08, bodyMat, W * 0.54, H * 0.52, cabZ + cabLen * 0.35);
      if (!isSUV && !isHatch) {
        // Subtle sporty lip spoiler on Sedans
        addBox(W * 0.88, 0.05, 0.14, trimMat, 0, H * 0.55, -L * 0.45);
      }

      if (v.subtype === "Taxi") {
        // Indian Kaali-Peeli / Yellow Taxi roof + black lower belt
        addBox(W + 0.02, H * 0.20, L * 0.94, darkMat, 0, H * 0.26, 0);
        addBox(0.58, 0.18, 0.28, new THREE.MeshBasicMaterial({ color: 0xfef08a }), 0, H * 0.97, cabZ);
      }
      if (v.subtype === "Police") {
        addBox(W + 0.03, H * 0.38, L * 0.38, this.plateMat, 0, H * 0.33, -0.02);
        addBox(W * 0.44, 0.26, 0.12, darkMat, 0, 0.32, L * 0.54);
      }
    }

    // 4 Wheels with metallic alloy rims for 4+ wheel vehicles
    if (v.vclass !== "BIKE") {
      const wOffX = W * 0.46;
      const wOffZ = L * 0.32;
      for (const [wx, wz] of [[-wOffX, wOffZ], [wOffX, wOffZ], [-wOffX, -wOffZ], [wOffX, -wOffZ]]) {
        const w = new THREE.Mesh(this.wheelGeo, darkMat);
        w.position.set(wx, 0.35, wz);
        const r = new THREE.Mesh(this.rimGeo, chromeMat);
        r.position.set(wx, 0.35, wz);
        grp.add(w, r);
      }
    }

    // Brake lights (single central taillight on bikes, dual on 4-wheelers)
    const brakeMat = new THREE.MeshBasicMaterial({ color: 0x7f1d1d });
    if (v.vclass === "BIKE") {
      const bRear = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.08, 0.06), brakeMat);
      bRear.position.set(0, 0.70, -L * 0.44);
      const bHead = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.11, 0.06), this.hlMat);
      bHead.position.set(0, 0.80, L * 0.36);
      grp.add(bRear, bHead);
    } else {
      const bl = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.14, 0.08), brakeMat);
      bl.position.set(-W * 0.34, H * 0.38, -L * 0.5 - 0.02);
      const br = bl.clone();
      br.position.x = W * 0.34;
      grp.add(bl, br);

      const hl = new THREE.Mesh(new THREE.BoxGeometry(0.30, 0.13, 0.08), this.hlMat);
      hl.position.set(-W * 0.34, H * 0.34, L * 0.5 + 0.02);
      const hr = hl.clone();
      hr.position.x = W * 0.34;
      grp.add(hl, hr);
    }

    // Turn-signal blinker indicator (left or right)
    let blinkerMat = null;
    if (v.turn === "LEFT" || v.turn === "RIGHT") {
      blinkerMat = new THREE.MeshBasicMaterial({ color: 0x451a03 });
      const bx = v.turn === "LEFT" ? W * 0.46 : -W * 0.46;
      const bFront = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.09, 0.10), blinkerMat);
      bFront.position.set(bx, H * 0.38, L * 0.44);
      const bRear = bFront.clone();
      bRear.position.z = -L * 0.44;
      grp.add(bFront, bRear);
    }

    // Emergency lightbar
    let sirenL = null, sirenR = null;
    if (v.emg) {
      sirenL = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.18, 0.28), new THREE.MeshBasicMaterial({ color: 0xef4444 }));
      sirenR = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.18, 0.28), new THREE.MeshBasicMaterial({ color: 0x3b82f6 }));
      sirenL.position.set(-0.26, H + 0.08, 0.2);
      sirenR.position.set(0.26, H + 0.08, 0.2);
      grp.add(sirenL, sirenR);
    }

    // Grounded contact shadow + subtle headlight pavement glow
    const shadowPlane = new THREE.Mesh(new THREE.PlaneGeometry(W * 1.15, L * 1.06), this.shadowMat);
    shadowPlane.rotation.x = -Math.PI / 2;
    shadowPlane.position.set(0, 0.015, 0);
    grp.add(shadowPlane);

    const beamPlane = new THREE.Mesh(new THREE.PlaneGeometry(W * 1.1, L * 0.9 + 2.2), this.hlGlowMat);
    beamPlane.rotation.x = -Math.PI / 2;
    beamPlane.position.set(0, 0.022, L * 0.5 + 1.2);
    grp.add(beamPlane);

    grp.position.set(v.x, 0.03, v.z);
    grp.rotation.y = v.h;
    this.scene.add(grp);
    return { group: grp, data: v, brakeMat, blinkerMat, sirenL, sirenR, targetX: v.x, targetZ: v.z, targetH: v.h, pollAge: 0 };
  }

  sync(vehiclesList, emergencyRoutes) {
    const activeIds = new Set();
    for (const v of vehiclesList) {
      activeIds.add(v.id);
      let entry = this.meshes.get(v.id);
      if (!entry) {
        entry = this._createVehicleMesh(v);
        this.meshes.set(v.id, entry);
      }
      entry.data = v;
      entry.targetX = v.x;
      entry.targetZ = v.z;
      entry.targetH = v.h;
      entry.pollAge = 0;
      entry.brakeMat.color.setHex(v.brk || v.st === "STOPPED" ? 0xff1e1e : 0x550000);
    }

    for (const [id, entry] of this.meshes.entries()) {
      if (!activeIds.has(id)) {
        this.scene.remove(entry.group);
        this.meshes.delete(id);
      }
    }

    // Update emergency priority route ground highlights
    for (const m of this.priorityMeshes) this.scene.remove(m);
    this.priorityMeshes = [];
    if (emergencyRoutes && emergencyRoutes.length > 0) {
      for (const r of emergencyRoutes) {
        const ipos = INTERSECTIONS[r.int_id];
        if (!ipos) continue;
        const geo = r.approach === "NORTH" || r.approach === "SOUTH"
          ? new THREE.PlaneGeometry(11, 70)
          : new THREE.PlaneGeometry(70, 11);
        const mat = new THREE.MeshBasicMaterial({ color: 0x22c55e, transparent: true, opacity: 0.28, side: THREE.DoubleSide });
        const strip = new THREE.Mesh(geo, mat);
        strip.rotation.x = -Math.PI / 2;
        let ox = 0, oz = 0;
        if (r.approach === "NORTH") { ox = 5.5; oz = -35; }
        if (r.approach === "SOUTH") { ox = -5.5; oz = 35; }
        if (r.approach === "WEST")  { ox = -35; oz = -5.5; }
        if (r.approach === "EAST")  { ox = 35; oz = 5.5; }
        strip.position.set(ipos.x + ox, 0.055, ipos.z + oz);
        this.scene.add(strip);
        this.priorityMeshes.push(strip);
      }
    }
  }

  animate(dt, elapsed) {
    const blink = Math.floor(elapsed * 8) % 2 === 0;
    const turnBlink = Math.floor(elapsed * 3) % 2 === 0;
    const lerpFactor = 1.0 - Math.exp(-18.0 * dt);
    for (const entry of this.meshes.values()) {
      const g = entry.group;
      entry.pollAge = (entry.pollAge || 0) + dt;
      // Bounded sub-frame prediction (<= 45ms) for 60fps smoothness without rubber-banding
      let predX = entry.targetX;
      let predZ = entry.targetZ;
      if (entry.pollAge < 0.045) {
        const spdMs = (entry.data.spd || 0) / 3.6;
        if (spdMs > 0.15) {
          predX += Math.sin(entry.targetH) * spdMs * entry.pollAge;
          predZ += Math.cos(entry.targetH) * spdMs * entry.pollAge;
        }
      }
      g.position.x += (predX - g.position.x) * lerpFactor;
      g.position.z += (predZ - g.position.z) * lerpFactor;
      let dh = ((entry.targetH - g.rotation.y + Math.PI) % (2 * Math.PI)) - Math.PI;
      if (dh < -Math.PI) dh += 2 * Math.PI;
      g.rotation.y += dh * lerpFactor;

      if (entry.blinkerMat) {
        entry.blinkerMat.color.setHex(turnBlink ? 0xf59e0b : 0x451a03);
      }
      if (entry.sirenL && entry.sirenR) {
        entry.sirenL.material.color.setHex(blink ? 0xff1111 : 0x220000);
        entry.sirenR.material.color.setHex(blink ? 0x001133 : 0x3b82f6);
      }
    }
  }

  findNearest(x, z, maxDist = 10.0) {
    let best = null;
    let bestD = maxDist;
    for (const entry of this.meshes.values()) {
      const d = Math.hypot(entry.group.position.x - x, entry.group.position.z - z);
      if (d < bestD) {
        bestD = d;
        best = entry.data;
      }
    }
    return best;
  }
}
