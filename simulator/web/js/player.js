/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// GTA-style Player Character & 4 Camera Modes (Third-Person, First-Person, Free-Fly, Top-Down Traffic Control)
class PlayerController {
  constructor(scene, camera, domElement) {
    this.scene = scene;
    this.camera = camera;
    this.dom = domElement;

    this.mode = "free"; // free | third | top
    this.pos = new THREE.Vector3(-14.5, 0.2, 22);
    this.velY = 0;
    this.grounded = true;
    this.yaw = -0.46;
    this.pitch = -0.16;

    this.freePos = new THREE.Vector3(-24, 9.5, 34);
    this.topPos = new THREE.Vector3(0, 115, 0);

    this.keys = {};
    this._walkPhase = 0;
    this._buildCharacterMesh();
    this._bindEvents();
    this.setMode("free");
  }

  _buildCharacterMesh() {
    this.charGroup = new THREE.Group();
    const jacketMat = new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.7 });
    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.8 });
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xfdba74, roughness: 0.7 });

    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.72, 0.3), jacketMat);
    torso.position.y = 1.15;
    torso.castShadow = true;

    const head = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.32, 0.32), skinMat);
    head.position.y = 1.72;
    head.castShadow = true;

    this.legL = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.75, 0.22), pantsMat);
    this.legL.position.set(-0.14, 0.4, 0);
    this.legR = this.legL.clone();
    this.legR.position.x = 0.14;

    this.armL = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.65, 0.18), jacketMat);
    this.armL.position.set(-0.38, 1.12, 0);
    this.armR = this.armL.clone();
    this.armR.position.x = 0.38;

    this.charGroup.add(torso, head, this.legL, this.legR, this.armL, this.armR);
    this.charGroup.position.copy(this.pos);
    this.scene.add(this.charGroup);
  }

  _bindEvents() {
    window.addEventListener("keydown", (e) => {
      if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
      this.keys[e.code] = true;
    });
    window.addEventListener("keyup", (e) => {
      this.keys[e.code] = false;
    });

    this.dom.addEventListener("click", () => {
      if (this.mode !== "top" && document.pointerLockElement !== this.dom) {
        this.dom.requestPointerLock?.();
      }
    });

    window.addEventListener("mousemove", (e) => {
      if (document.pointerLockElement === this.dom && this.mode !== "top") {
        this.yaw -= e.movementX * 0.0024;
        this.pitch = Math.max(-1.35, Math.min(1.1, this.pitch - e.movementY * 0.0022));
      }
    });

    this.dom.addEventListener("wheel", (e) => {
      if (this.mode === "top") {
        this.topPos.y = Math.max(35, Math.min(260, this.topPos.y + e.deltaY * 0.08));
      }
    }, { passive: true });
  }

  setMode(mode) {
    this.mode = mode;
    if (mode === "top" && document.pointerLockElement) {
      document.exitPointerLock?.();
    }
    this.charGroup.visible = (mode === "third" || mode === "top");
    const crosshair = document.getElementById("crosshair");
    if (crosshair) crosshair.style.display = (mode === "free") ? "block" : "none";
  }

  update(dt) {
    const fwdX = -Math.sin(this.yaw);
    const fwdZ = -Math.cos(this.yaw);
    const rightX = Math.cos(this.yaw);
    const rightZ = -Math.sin(this.yaw);

    let moveF = (this.keys["KeyW"] ? 1 : 0) - (this.keys["KeyS"] ? 1 : 0);
    let moveR = (this.keys["KeyD"] ? 1 : 0) - (this.keys["KeyA"] ? 1 : 0);
    const sprint = this.keys["ShiftLeft"] || this.keys["ShiftRight"];

    if (this.mode === "free") {
      const spd = sprint ? 42 : 18;
      const up = (this.keys["Space"] ? 1 : 0) - (this.keys["KeyC"] || this.keys["ControlLeft"] ? 1 : 0);
      this.freePos.x += (fwdX * moveF + rightX * moveR) * spd * dt;
      this.freePos.z += (fwdZ * moveF + rightZ * moveR) * spd * dt;
      this.freePos.y = Math.max(2, this.freePos.y + (up + moveF * Math.sin(this.pitch)) * spd * dt);
      this.camera.position.copy(this.freePos);
      this.camera.lookAt(
        this.freePos.x + fwdX * Math.cos(this.pitch),
        this.freePos.y + Math.sin(this.pitch),
        this.freePos.z + fwdZ * Math.cos(this.pitch)
      );
      return;
    }

    if (this.mode === "top") {
      const spd = sprint ? 75 : 38;
      const panZ = (this.keys["KeyS"] ? 1 : 0) - (this.keys["KeyW"] ? 1 : 0);
      const panX = (this.keys["KeyD"] ? 1 : 0) - (this.keys["KeyA"] ? 1 : 0);
      this.topPos.x = Math.max(-130, Math.min(130, this.topPos.x + panX * spd * dt));
      this.topPos.z = Math.max(-200, Math.min(300, this.topPos.z + panZ * spd * dt));
      this.camera.position.copy(this.topPos);
      this.camera.lookAt(this.topPos.x, 0, this.topPos.z - 0.01);
      return;
    }

    // Character movement (third / first person)
    const speed = sprint ? 13.0 : 6.2;
    const len = Math.hypot(moveF, moveR);
    if (len > 0) {
      moveF /= len;
      moveR /= len;
      this.pos.x += (fwdX * moveF + rightX * moveR) * speed * dt;
      this.pos.z += (fwdZ * moveF + rightZ * moveR) * speed * dt;
      this.pos.x = Math.max(-140, Math.min(140, this.pos.x));
      this.pos.z = Math.max(-220, Math.min(340, this.pos.z));
      this.charGroup.rotation.y = Math.atan2(fwdX * moveF + rightX * moveR, fwdZ * moveF + rightZ * moveR);
      this._walkPhase += dt * (sprint ? 14 : 9);
      const swing = Math.sin(this._walkPhase) * 0.55;
      this.legL.rotation.x = swing;
      this.legR.rotation.x = -swing;
      this.armL.rotation.x = -swing * 0.7;
      this.armR.rotation.x = swing * 0.7;
    } else {
      this.legL.rotation.x = 0;
      this.legR.rotation.x = 0;
      this.armL.rotation.x = 0;
      this.armR.rotation.x = 0;
    }

    // Jump & gravity
    if (this.keys["Space"] && this.grounded) {
      this.velY = 6.8;
      this.grounded = false;
    }
    this.velY -= 18.0 * dt;
    this.pos.y += this.velY * dt;
    if (this.pos.y <= 0.2) {
      this.pos.y = 0.2;
      this.velY = 0;
      this.grounded = true;
    }

    this.charGroup.position.copy(this.pos);

    // Third-person GTA orbit camera
    const dist = 6.8;
    const camX = this.pos.x - fwdX * dist * Math.cos(this.pitch);
    const camY = Math.max(1.2, this.pos.y + 2.6 - Math.sin(this.pitch) * dist);
    const camZ = this.pos.z - fwdZ * dist * Math.cos(this.pitch);
    this.camera.position.set(camX, camY, camZ);
    this.camera.lookAt(this.pos.x, this.pos.y + 1.4, this.pos.z);
  }
}
