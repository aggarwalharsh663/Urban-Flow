/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// Main Three.js Application Loop, Raycasting, Keyboard Shortcuts & Backend Sync
(function () {
  const container = document.getElementById("canvas-container");
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(62, window.innerWidth / window.innerHeight, 0.3, 650);

  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  if (THREE.SRGBColorSpace) renderer.outputColorSpace = THREE.SRGBColorSpace;
  container.appendChild(renderer.domElement);

  // Forza Horizon / GTA 6 style PBR sky + sun environment reflection map
  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    const envScene = new THREE.Scene();
    const envSkyCanvas = document.createElement("canvas");
    envSkyCanvas.width = 64;
    envSkyCanvas.height = 128;
    const ectx = envSkyCanvas.getContext("2d");
    const egrad = ectx.createLinearGradient(0, 0, 0, 128);
    egrad.addColorStop(0.0, "#0c4a6e");
    egrad.addColorStop(0.40, "#0284c7");
    egrad.addColorStop(0.52, "#fb923c");
    egrad.addColorStop(0.58, "#fef08a");
    egrad.addColorStop(1.0, "#1e293b");
    ectx.fillStyle = egrad;
    ectx.fillRect(0, 0, 64, 128);
    const envTex = new THREE.CanvasTexture(envSkyCanvas);
    const envSphere = new THREE.Mesh(
      new THREE.SphereGeometry(50, 16, 12),
      new THREE.MeshBasicMaterial({ map: envTex, side: THREE.BackSide })
    );
    const envSun = new THREE.Mesh(
      new THREE.SphereGeometry(4.5, 12, 12),
      new THREE.MeshBasicMaterial({ color: 0xfff7ed })
    );
    envSun.position.set(28, 18, 22);
    envScene.add(envSphere, envSun);
    scene.environment = pmrem.fromScene(envScene, 0.035).texture;
    pmrem.dispose();
  } catch (_) {}

  const city = new CityBuilder(scene);
  const vehicles = new VehicleRenderer(scene);
  const player = new PlayerController(scene, camera, renderer.domElement);
  const recorder = new FourCamClipRecorder(scene);
  const ui = new UIController(player, city);

  const clipBtn = document.getElementById("btn-capture-clips");
  if (clipBtn) clipBtn.addEventListener("click", () => recorder.start(5));

  window.addEventListener("resize", () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  // Keyboard shortcuts
  const speeds = [0.25, 0.5, 1, 2, 5, 10];
  let speedIdx = 2;

  window.addEventListener("keydown", async (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
    if (e.code === "Digit1") ui.setCameraMode("free");
    if (e.code === "Digit2") ui.setCameraMode("third");
    if (e.code === "Digit3" || e.code === "Digit4") ui.setCameraMode("top");
    if (e.code === "KeyP") ui.togglePause();
    if (e.code === "KeyR") {
      await postJSON("/api/sim_control", { restart: true });
      showToast("Scenario Restarted");
    }
    if (e.key === "+" || e.key === "=") {
      speedIdx = Math.min(speeds.length - 1, speedIdx + 1);
      document.getElementById("speed-select").value = String(speeds[speedIdx]);
      await postJSON("/api/sim_control", { speed_mult: speeds[speedIdx] });
      showToast(`Simulation Speed: ${speeds[speedIdx]}x`);
    }
    if (e.key === "-" || e.key === "_") {
      speedIdx = Math.max(0, speedIdx - 1);
      document.getElementById("speed-select").value = String(speeds[speedIdx]);
      await postJSON("/api/sim_control", { speed_mult: speeds[speedIdx] });
      showToast(`Simulation Speed: ${speeds[speedIdx]}x`);
    }
    if (e.code === "KeyE") {
      // Interact: toggle N-S / E-W at nearest intersection
      const sig = latestState?.signals?.[ui.selectedInt];
      const nextAct = sig?.states?.NORTH_THRU === "GREEN" ? "EW_GREEN" : "NS_GREEN";
      const res = await postJSON("/api/signal_manual", { int_id: ui.selectedInt, action: nextAct });
      if (res.msg) showToast(`[E] ${res.msg}`);
    }
    if (e.code === "Escape") {
      const anyOpen = document.querySelector(".modal-backdrop.open");
      if (anyOpen) closeModals();
      else document.getElementById("modal-scenarios").classList.add("open");
    }
  });

  // Hover raycasting in top-down Traffic Control Mode
  const raycaster = new THREE.Raycaster();
  const mouseNDC = new THREE.Vector2();
  const groundPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const hoverPt = new THREE.Vector3();

  window.addEventListener("mousemove", (e) => {
    mouseNDC.x = (e.clientX / window.innerWidth) * 2 - 1;
    mouseNDC.y = -(e.clientY / window.innerHeight) * 2 + 1;
  });

  let latestState = null;
  async function pollState() {
    try {
      const res = await simFetch("/api/state");
      latestState = await res.json();
      if (latestState.corridor) city.syncCorridor(latestState.corridor);
      city.updateSelectionHighlight(latestState.selected_junction || ui.selectedInt);
      vehicles.sync(latestState.vehicles || [], latestState.emergency_routes || []);
      city.updateSignals(latestState.signals);

      let nearest = null;
      if (player.mode === "top") {
        raycaster.setFromCamera(mouseNDC, camera);
        if (raycaster.ray.intersectPlane(groundPlane, hoverPt)) {
          nearest = vehicles.findNearest(hoverPt.x, hoverPt.z, 8.0);
        }
      } else {
        nearest = vehicles.findNearest(player.pos.x, player.pos.z, 12.0);
      }
      ui.updateFromState(latestState, nearest);
    } catch (err) {
      if (!(err instanceof TypeError)) console.error("pollState error:", err);
    }
    setTimeout(pollState, 33);
  }
  pollState();

  const clock = new THREE.Clock();
  function animate() {
    requestAnimationFrame(animate);
    const dt = Math.min(0.05, clock.getDelta());
    const elapsed = clock.elapsedTime;
    player.update(dt);
    vehicles.animate(dt, elapsed);
    city.updateEnvironment(dt, city.isNight, city.isRain, player.pos);
    renderer.render(scene, camera);
    recorder.captureFrame(latestState);
  }
  animate();
})();
