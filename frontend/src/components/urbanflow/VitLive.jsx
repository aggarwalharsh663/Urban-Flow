// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import { useCallback, useEffect, useRef, useState } from "react";
import { Ambulance, Camera, Download, Eye, Expand, LoaderCircle, Map as MapIcon, Power, PowerOff } from "lucide-react";
import { authFetch } from "../../lib/session";
import ProofReport from "./ProofReport.jsx";

const LIGHT = { G: "Green", Y: "Yellow", R: "Red", A: "All red" };
const METRICS = [
  { key: "speed_kmh", label: "Average speed", unit: "km/h", digits: 1, better: "up" },
  { key: "waiting", label: "Vehicles standing still", unit: "", digits: 0, better: "down" },
  { key: "wait_seconds", label: "Average wait so far", unit: "s", digits: 0, better: "down" },
  { key: "trips_per_min", label: "Trips finished", unit: "/min", digits: 0, better: "up" },
];
const MIN_BASELINE_SECONDS = 30;
const MAX_LOG_ROWS = 20000;
const MODES = [
  { id: "fixed", label: "Fixed timers", Icon: PowerOff },
  { id: "watch", label: "Watch only", Icon: Eye },
  { id: "on", label: "Urban Flow on", Icon: Power },
];
const FAULT_KINDS = [
  { id: "offline", label: "Unplug it" },
  { id: "blocked", label: "Cover the lens" },
  { id: "blurred", label: "Blur the lens" },
  { id: "dark", label: "Black picture" },
  { id: "frozen", label: "Freeze the picture" },
];
const START_LIMIT_MS = 60000;
const SIDES = ["North", "East", "South", "West"];
const shortName = (junction) => junction.name.replace(/ jn$/, "");

export async function api(path, options) {
  const response = await authFetch(path, { method: "POST", signal: AbortSignal.timeout(20000), ...options });
  if (!response.ok) {
    const detail = await response.json().then((body) => body.detail, () => null);
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status}).`);
  }
  return response.json();
}

export function pictureForm(fields, picture) {
  const form = new FormData();
  Object.entries(fields).forEach(([key, value]) => form.append(key, value));
  if (picture) form.append("file", picture, "camera.jpg");
  return form;
}

function format(value, metric) {
  return value == null ? "–" : `${value.toFixed(metric.digits)}${metric.unit && ` ${metric.unit}`}`;
}

function Metric({ metric, before, now }) {
  let change = null;
  if (before != null && now != null && before > 0) {
    const pct = Math.round(((now - before) / before) * 100);
    const good = pct === 0 ? null : (pct > 0) === (metric.better === "up");
    change = <span className={`vit-change ${good == null ? "" : good ? "good" : "bad"}`}>{pct > 0 ? "+" : ""}{pct}%</span>;
  }
  return (
    <div className="vit-metric">
      <span className="vit-metric-label">{metric.label}</span>
      <div className="vit-metric-values">
        <div><small>Fixed timers</small><strong>{format(before, metric)}</strong></div>
        <div><small>Urban Flow</small><strong>{format(now, metric)}</strong></div>
        {change}
      </div>
    </div>
  );
}

function downloadCsv(rows) {
  const cell = (value) => `"${String(value).replace(/"/g, '""')}"`;
  const head = ["Time", "Junction", "Light now", "Seconds shown", "Urban Flow suggests", "Suggested green (s)", "Same as now", "Reason"];
  const text = [head, ...rows].map((row) => row.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "urban-flow-watch-only.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function CountedPicture({ shot }) {
  const box = (item, index, className) => {
    const [x0, y0, x1, y1] = item.box;
    return <rect key={`${className}${index}`} className={className} x={x0 * 1000} y={y0 * 1000} width={(x1 - x0) * 1000} height={(y1 - y0) * 1000} />;
  };
  return (
    <figure className="vit-shot">
      <div>
        <img src={shot.url} alt={`View from the traffic light at ${shot.title}`} />
        <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
          <polygon points={shot.zone.map(([x, y]) => `${x * 1000},${y * 1000}`).join(" ")} />
          {shot.ignored_boxes.map((item, index) => box(item, index, "is-ignored"))}
          {shot.counted_boxes.map((item, index) => box(item, index, "is-counted"))}
        </svg>
      </div>
      <figcaption>
        <strong>{shot.title}: camera counted {shot.count}, really waiting {shot.actual}</strong>
        <span>Yellow area is counted. Red boxes ({shot.ignored}) are vehicles on other roads, the other side or parked, and are left out.{shot.status !== "ok" && " This picture is not good enough to trust, so its junction runs on fixed timings."}</span>
      </figcaption>
    </figure>
  );
}

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
const isCount = (value) => Number.isInteger(value) && value >= 0;
const isNumberOrNothing = (value) => value == null || isNumber(value);
const isCamera = (value) => typeof value === "string" && /^J\d{1,6}:\d$/.test(value);
const isSession = (value) => typeof value === "string" && /^[\w-]{1,40}$/.test(value);
const isPicture = (value) => value instanceof Blob && value.size <= 5_000_000;
const pickFields = (from, keys) => Object.fromEntries(keys.map((key) => [key, from[key]]));

function readApproach(a) {
  if (!a || !isNumber(a.from_deg) || !isNumber(a.wait_seconds) || !isCount(a.vehicles) || !isCount(a.stopped)) return null;
  if (!isNumberOrNothing(a.emergency_m) || !isNumberOrNothing(a.red_seconds) || !isCamera(a.camera) || !SIDES.includes(a.side)) return null;
  if (a.demo_fault != null && !FAULT_KINDS.some((fault) => fault.id === a.demo_fault)) return null;
  return { ...pickFields(a, ["from_deg", "vehicles", "stopped", "wait_seconds", "emergency_m", "red_seconds", "camera", "side"]), emergency: a.emergency === true, demo_fault: a.demo_fault ?? null };
}

function readJunction(j) {
  if (!j || typeof j.id !== "string" || !/^J\d{1,6}$/.test(j.id) || typeof j.name !== "string" || j.name.length > 100) return null;
  if (typeof j.phase !== "string" || !Object.hasOwn(LIGHT, j.phase) || !isNumber(j.elapsed)) return null;
  if (!Array.isArray(j.approaches) || j.approaches.length > 8 || !isCount(j.current) || j.current >= j.approaches.length) return null;
  const approaches = j.approaches.map(readApproach);
  return approaches.includes(null) ? null : { ...pickFields(j, ["id", "name", "current", "phase", "elapsed"]), approaches };
}

function readState(message) {
  const { session, mode, active, metrics, junctions, ambulance } = message;
  if (!isSession(session) || !MODES.some((m) => m.id === mode) || typeof active !== "boolean") return null;
  if (!isCount(message.controlled) || !isCount(message.total) || !Array.isArray(junctions) || junctions.length > 64) return null;
  const keys = ["seconds", ...METRICS.map((metric) => metric.key)];
  if (metrics != null && !keys.every((key) => isNumber(metrics[key]))) return null;
  if (ambulance != null && ![ambulance.seconds, ambulance.stopped].every(isCount)) return null;
  const clean = junctions.map(readJunction);
  if (clean.includes(null)) return null;
  return {
    type: "state", session, mode, active, link_lost: message.link_lost === true, controlled: message.controlled, total: message.total, junctions: clean,
    metrics: metrics == null ? null : pickFields(metrics, keys), ambulance: ambulance == null ? null : pickFields(ambulance, ["seconds", "stopped"]),
  };
}

/** The campus page is not trusted more than any other page: use only complete messages, and only the known fields (VM-1). */
export function readMessage(data) {
  if (data?.source !== "vit-sim") return null;
  const { type, session, camera, frame_time, picture, request, zone, actual } = data;
  if (type === "ready") return { type };
  if (type === "state") return readState(data);
  if (type === "ambulance") return [data.lights, data.seconds, data.stopped].every(isCount) ? pickFields(data, ["type", "lights", "seconds", "stopped"]) : null;
  if (type === "camera") return isSession(session) && isCamera(camera) && isNumber(frame_time) && (picture === null || isPicture(picture)) ? { type, session, camera, frame_time, picture } : null;
  if (type === "count") {
    const isPoint = (point) => Array.isArray(point) && point.length === 2 && point.every(isNumber);
    return isCount(request) && isCamera(camera) && isCount(actual) && isPicture(picture) && Array.isArray(zone) && zone.length <= 64 && zone.every(isPoint)
      ? { type, request, camera, zone, actual, picture } : null;
  }
  return null;
}

// Without "allow-same-origin" the campus page and its map library cannot reach the app or its session (FM-1).
const FRAME_RIGHTS = "allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox";

export default function VitLive({ apiReady }) {
  const stageRef = useRef(null);
  const frameRef = useRef(null);
  const modeRef = useRef("fixed");
  const busyRef = useRef(false);
  const logRef = useRef({ rows: [], last: {} });
  const requestRef = useRef(0);
  const [load, setLoad] = useState(false);
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState("fixed");
  const [state, setState] = useState(null);
  const [before, setBefore] = useState(null);
  const [plans, setPlans] = useState({});
  const [cameras, setCameras] = useState({});
  const [events, setEvents] = useState([]);
  const [logged, setLogged] = useState(0);
  const [error, setError] = useState("");
  const [cameraError, setCameraError] = useState("");
  const [picked, setPicked] = useState("");
  const [faultKind, setFaultKind] = useState("offline");
  const [shot, setShot] = useState(null);
  const [counting, setCounting] = useState(false);
  const [ambulance, setAmbulance] = useState("");
  const active = mode === "on";

  const send = useCallback((message) => {
    // The sandboxed frame has no address that could be named here. The messages hold nothing secret.
    frameRef.current?.contentWindow?.postMessage({ source: "urban-flow", ...message }, "*");
  }, []);

  // Load the 3D campus only when the section is near the screen, and pause it when it is out of view.
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") { setLoad(true); return undefined; }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setLoad(true);
      send({ type: "pause", paused: !entry.isIntersecting });
    }, { rootMargin: "200px" });
    observer.observe(stageRef.current);
    return () => observer.disconnect();
  }, [send]);

  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  useEffect(() => {
    const names = {};
    const known = {};
    const title = (camera) => names[camera] ?? camera;

    const checkCamera = async (message) => {
      if (!apiReady) return;
      const fields = { session: message.session, camera: message.camera, frame_time: message.frame_time };
      try {
        const result = await api("/api/vit/camera-check", { body: pictureForm(fields, message.picture) });
        setCameraError("");
        setCameras((all) => {
          const next = { ...all, [result.camera]: result };
          send({ type: "suspects", cameras: Object.values(next).filter((c) => c.fault || c.last_check !== "ok").map((c) => c.camera) });
          return next;
        });
        if ((known[result.camera] ?? null) !== result.fault) {
          known[result.camera] = result.fault;
          const text = result.fault ? `${title(result.camera)}: ${result.problem}. Junction moved to fixed timings.` : `${title(result.camera)}: camera works again.`;
          setEvents((all) => [{ at: new Date().toLocaleTimeString(), bad: Boolean(result.fault), text }, ...all].slice(0, 30));
        }
      } catch {
        setCameraError("Camera checks are not getting through. Retrying…");
      }
    };

    const showCount = async (message) => {
      if (message.request !== requestRef.current) return;
      try {
        const result = await api("/api/vit/camera-count", { body: pictureForm({ zone: JSON.stringify(message.zone) }, message.picture) });
        setShot({ ...result, zone: message.zone, actual: message.actual, title: title(message.camera), url: URL.createObjectURL(message.picture) });
        setCameraError("");
      } catch (problem) {
        setCameraError(problem.message);
      } finally {
        setCounting(false);
      }
    };

    const writeLog = (junctions, commands) => {
      const { rows, last } = logRef.current;
      commands.forEach((command) => {
        const junction = junctions.find((j) => j.id === command.id);
        const key = `${junction.current}${junction.phase}${command.approach}${command.mode}`;
        if (last[command.id] === key || rows.length >= MAX_LOG_ROWS) return;
        last[command.id] = key;
        const now = junction.phase === "G" ? `${command.directions[junction.current]} green` : LIGHT[junction.phase];
        const same = junction.phase === "G" && command.approach === junction.current;
        rows.push([new Date().toLocaleTimeString(), shortName(junction), now, junction.elapsed, command.mode === "fixed" ? "Fixed timings" : `${command.direction} green`, command.green_seconds, same ? "yes" : "no", command.reason]);
      });
      setLogged(rows.length);
    };

    const onMessage = async (event) => {
      if (event.origin !== "null" || event.source !== frameRef.current?.contentWindow) return;
      const message = readMessage(event.data);
      if (!message) return;
      if (message.type === "ready") {
        setReady(true);
        setError("");
        // The frame may have reloaded: tell it which mode the switch is in.
        send({ type: "mode", mode: modeRef.current });
        return;
      }
      if (message.type === "camera") { checkCamera(message); return; }
      if (message.type === "count") { showCount(message); return; }
      if (message.type === "ambulance") {
        setAmbulance(`The last ambulance passed ${message.lights} traffic lights in ${message.seconds} s and stood still for ${message.stopped} s.`);
        return;
      }
      if (message.type !== "state") return;
      message.junctions.forEach((j) => j.approaches.forEach((a) => { names[a.camera] = `${shortName(j)}, ${a.side} road`; }));
      setState(message);
      if (message.mode === "fixed" && modeRef.current === "fixed" && message.metrics) setBefore(message.metrics);
      if (message.mode === "fixed" || message.mode !== modeRef.current || busyRef.current) return;
      busyRef.current = true;
      try {
        const { commands } = await api("/api/vit/control", {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session: message.session, junctions: message.junctions }),
          signal: AbortSignal.timeout(5000),
        });
        if (modeRef.current === message.mode) {
          if (message.mode === "on") send({ type: "commands", commands });
          else writeLog(message.junctions, commands);
          setPlans(Object.fromEntries(commands.map((c) => [c.id, c])));
        }
        setError("");
      } catch {
        setError("The signal service is not answering. Retrying…");
      } finally {
        busyRef.current = false;
      }
    };
    window.addEventListener("message", onMessage);
    send({ type: "hello" });
    return () => window.removeEventListener("message", onMessage);
  }, [send, apiReady]);

  // A frame tells nobody that its page is missing or was refused. A slow computer can still get ready later.
  useEffect(() => {
    if (!load || ready) return undefined;
    const timer = setTimeout(() => setError("The campus is still loading. A busy computer can need a few minutes. If it stays like this, close Urban Flow and open it again."), START_LIMIT_MS);
    return () => clearTimeout(timer);
  }, [load, ready]);

  const choose = (next) => {
    if (next === modeRef.current) return;
    modeRef.current = next;
    setMode(next);
    setPlans({});
    setError("");
    if (next === "fixed") setBefore(null);
    if (next === "watch") { logRef.current = { rows: [], last: {} }; setLogged(0); }
    send({ type: "mode", mode: next });
  };
  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else stageRef.current?.requestFullscreen?.();
  };
  const countNow = () => {
    requestRef.current += 1;
    setCounting(true);
    send({ type: "count", camera: chosen, request: requestRef.current });
    setTimeout(() => setCounting(false), 25000);
  };

  const cameraList = (state?.junctions ?? []).flatMap((j) => j.approaches.map((a) => ({ id: a.camera, junction: j.id, label: `${shortName(j)}, ${a.side} road`, demo: a.demo_fault })));
  const chosen = picked || cameraList[0]?.id || "";
  const demoFaults = cameraList.filter((c) => c.demo);
  const checked = Object.values(cameras);
  const faulty = checked.filter((c) => c.fault);
  const baseline = before?.seconds ?? 0;
  const measuring = ready && mode === "fixed" && baseline < MIN_BASELINE_SECONDS;
  const now = active && state?.active && !state.link_lost ? state.metrics : null;
  const settled = now && now.seconds >= MIN_BASELINE_SECONDS ? now : null;
  const watched = mode === "watch" ? Object.values(plans) : [];
  const agree = watched.filter((p) => state?.junctions.find((j) => j.id === p.id)?.current === p.approach).length;

  let status = "Loading the campus…";
  if (ready && measuring) status = `Measuring traffic on fixed timers: ${baseline} of ${MIN_BASELINE_SECONDS} s`;
  else if (ready && mode === "fixed") status = "Lights run on fixed timers and ignore the traffic.";
  else if (mode === "watch") status = `Watching only. Urban Flow changes no light. It would keep ${agree} of ${watched.length} junctions as they are now.`;
  else if (state?.link_lost) status = "Link lost. Lights are back on fixed timers until Urban Flow answers.";
  else if (active) status = `Urban Flow controls ${state?.controlled ?? 0} of ${state?.total ?? 0} junctions.${settled ? "" : " Measuring the effect…"}`;

  return (
    <section className="section-block vit-live" id="vit-live">
      <div className="section-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />VIT VELLORE CAMPUS</div>
          <h2>Live campus control</h2>
          <p className="section-subtitle">Watch the campus on fixed timers, then switch Urban Flow on and see it run every light.</p>
        </div>
      </div>

      <div className="vit-stage" ref={stageRef}>
        <div className="vit-toolbar">
          <div className="vit-modes" role="group" aria-label="Signal control">
            {MODES.map(({ id, label, Icon }) => (
              <button key={id} type="button" className={mode === id ? "is-on" : ""} onClick={() => choose(id)} disabled={!ready || !apiReady || (id === "on" && measuring)} aria-pressed={mode === id}>
                <Icon size={16} />{label}
              </button>
            ))}
          </div>
          <p className="vit-status" role="status">{status}</p>
          <button className="vit-tool" type="button" onClick={() => { setAmbulance(""); send({ type: "ambulance" }); }} disabled={!ready}><Ambulance size={16} />Send ambulance</button>
          <button className="vit-tool" type="button" onClick={() => send({ type: "overview" })} disabled={!ready}><MapIcon size={15} />Whole campus</button>
          <button className="vit-tool" type="button" onClick={toggleFullscreen}><Expand size={15} />Full screen</button>
        </div>
        {error && <p className="vit-error" role="alert">{error}</p>}
        {faulty.length > 0 && <p className="vit-warning" role="alert">{faulty.length === 1 ? "1 camera needs attention. Its junction runs on fixed timings." : `${faulty.length} cameras need attention. Their junctions run on fixed timings.`}</p>}
        {(state?.ambulance || ambulance) && (
          <p className="vit-ambulance" role="status">
            {state?.ambulance ? `Ambulance on the way: ${state.ambulance.seconds} s so far, ${state.ambulance.stopped} s standing still.${active ? " The lights ahead are turning green for it." : " Lights are not helping it in this mode."}` : ambulance}
          </p>
        )}
        <div className="vit-frame">
          {load && <iframe ref={frameRef} src="/vit-sim/index.html?urbanflow=1" sandbox={FRAME_RIGHTS} title="VIT Vellore campus traffic simulation" />}
          {!ready && <div className="vit-loading"><LoaderCircle className="spin" size={22} />Loading the campus…</div>}
        </div>
        <div className="vit-metrics">
          {METRICS.map((metric) => <Metric key={metric.key} metric={metric} before={before?.[metric.key]} now={settled?.[metric.key]} />)}
        </div>
      </div>

      {state && mode === "watch" && (
        <div className="vit-panel vit-watch">
          <p><strong>Watch only</strong> {logged} suggestions written down. Nothing was changed on the road.</p>
          <button className="vit-tool" type="button" onClick={() => downloadCsv(logRef.current.rows)} disabled={!logged}><Download size={15} />Download suggestions</button>
        </div>
      )}

      {state && (
        <div className="vit-table-wrap">
          <table className="vit-table">
            <thead><tr><th>Junction</th><th>Light now</th><th>Vehicles by approach</th><th>{mode === "watch" ? "Suggested light" : "Green time"}</th><th>Decision</th></tr></thead>
            <tbody>
              {state.junctions.map((junction) => {
                const plan = mode === "fixed" ? null : plans[junction.id];
                const fixed = !plan || plan.mode === "fixed";
                return (
                  <tr key={junction.id} className={plan?.mode === "fixed" ? "is-fault" : ""}>
                    <td><button type="button" onClick={() => { send({ type: "focus", id: junction.id }); stageRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }}>{shortName(junction)}</button></td>
                    <td><span className={`vit-light light-${junction.phase}`} />{LIGHT[junction.phase]}{plan && junction.phase === "G" ? `, ${plan.directions[junction.current]}` : ""}</td>
                    <td className="vit-approaches">
                      {junction.approaches.map((approach, index) => (
                        <span key={index} className={index === junction.current && junction.phase === "G" ? "is-green" : ""}>
                          {plan ? `${plan.directions[index][0]} ` : ""}{approach.vehicles}
                        </span>
                      ))}
                    </td>
                    <td>{fixed ? "Fixed" : mode === "watch" ? `${plan.direction}, ${plan.green_seconds} s` : `${plan.green_seconds} s`}</td>
                    <td>{plan ? plan.reason : "None, timer only"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="vit-note">These counts come from the simulation&apos;s own road detectors: vehicles on that road, up to 90 m before its stop line. Parked vehicles, the opposite side and other roads are never included. All times are simulated seconds, averaged over the last 60.</p>

      {state && (
        <div className="vit-panel">
          <div className="vit-panel-head">
            <h3><Camera size={18} />Cameras</h3>
            <p>{checked.length} of {cameraList.length} checked, {checked.length - faulty.length} working, {faulty.length} faulty</p>
          </div>
          {cameraError && <p className="vit-error" role="alert">{cameraError}</p>}
          <div className="vit-camera-tools">
            <label>Camera
              <select value={chosen} onChange={(event) => setPicked(event.target.value)}>
                {cameraList.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
            </label>
            <button className="vit-tool" type="button" onClick={countNow} disabled={counting || !apiReady}>{counting ? <LoaderCircle className="spin" size={15} /> : <Camera size={15} />}{counting ? "Counting…" : "Count from the light"}</button>
            <button className="vit-tool" type="button" onClick={() => { send({ type: "cameras", id: cameraList.find((c) => c.id === chosen)?.junction }); stageRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }}><Eye size={15} />Live view</button>
            <label>Try a failure
              <select value={faultKind} onChange={(event) => setFaultKind(event.target.value)}>
                {FAULT_KINDS.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
              </select>
            </label>
            <button className="vit-tool" type="button" onClick={() => send({ type: "fault", camera: chosen, kind: faultKind })}>Break this camera</button>
            <button className="vit-tool" type="button" disabled={!demoFaults.length} onClick={() => demoFaults.forEach((c) => send({ type: "fault", camera: c.id, kind: null }))}>Repair all</button>
          </div>
          <div className="vit-camera-body">
            {shot ? <CountedPicture shot={shot} /> : <p className="vit-empty">Choose a camera and press “Count from the light” to see what it counts.</p>}
            <div className="vit-events">
              {faulty.length > 0 && <ul className="vit-faults">{faulty.map((c) => <li key={c.camera}><strong>{cameraList.find((x) => x.id === c.camera)?.label ?? c.camera}</strong> {c.problem}</li>)}</ul>}
              <h4>Alerts</h4>
              {events.length ? <ul>{events.map((e, index) => <li key={`${e.at}${index}`} className={e.bad ? "is-bad" : "is-good"}><time>{e.at}</time>{e.text}</li>)}</ul> : <p className="vit-empty">No camera problems so far.</p>}
            </div>
          </div>
        </div>
      )}

      <ProofReport />
    </section>
  );
}
