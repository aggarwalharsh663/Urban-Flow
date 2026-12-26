import { useCallback, useEffect, useRef, useState } from "react";
import { Expand, LoaderCircle, Map as MapIcon, Power, PowerOff } from "lucide-react";

const LIGHT = { G: "Green", Y: "Yellow", R: "Red", A: "All red" };
const METRICS = [
  { key: "speed_kmh", label: "Average speed", unit: "km/h", digits: 1, better: "up" },
  { key: "waiting", label: "Vehicles standing still", unit: "", digits: 0, better: "down" },
  { key: "wait_seconds", label: "Average wait so far", unit: "s", digits: 0, better: "down" },
  { key: "trips_per_min", label: "Trips finished", unit: "/min", digits: 0, better: "up" },
];
const MIN_BASELINE_SECONDS = 30;

async function requestControl(junctions) {
  const response = await fetch("/api/vit/control", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ junctions }),
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new Error(`Signal control request failed (${response.status}).`);
  return (await response.json()).commands;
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

export default function VitLive({ apiReady }) {
  const stageRef = useRef(null);
  const frameRef = useRef(null);
  const activeRef = useRef(false);
  const busyRef = useRef(false);
  const [load, setLoad] = useState(false);
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState(false);
  const [state, setState] = useState(null);
  const [before, setBefore] = useState(null);
  const [plans, setPlans] = useState({});
  const [error, setError] = useState("");

  const send = useCallback((message) => {
    frameRef.current?.contentWindow?.postMessage({ source: "urban-flow", ...message }, window.location.origin);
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

  useEffect(() => {
    const onMessage = async (event) => {
      if (event.origin !== window.location.origin || event.source !== frameRef.current?.contentWindow) return;
      const message = event.data;
      if (message?.source !== "vit-sim") return;
      if (message.type === "ready") {
        setReady(true);
        // The frame may have reloaded: tell it which mode the switch is in.
        send({ type: "mode", active: activeRef.current });
        return;
      }
      if (message.type !== "state") return;
      setState(message);
      if (!message.active && !activeRef.current && message.metrics) setBefore(message.metrics);
      if (!message.active || !activeRef.current || busyRef.current) return;
      busyRef.current = true;
      try {
        const commands = await requestControl(message.junctions);
        if (activeRef.current) {
          send({ type: "commands", commands });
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
  }, [send]);

  const toggle = () => {
    const next = !activeRef.current;
    activeRef.current = next;
    setActive(next);
    setPlans({});
    setError("");
    if (!next) setBefore(null);
    send({ type: "mode", active: next });
  };
  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else stageRef.current?.requestFullscreen?.();
  };

  const baseline = before?.seconds ?? 0;
  const measuring = ready && !active && baseline < MIN_BASELINE_SECONDS;
  const now = active && state?.active && !state.link_lost ? state.metrics : null;
  const settled = now && now.seconds >= MIN_BASELINE_SECONDS ? now : null;

  let status = "Loading the campus…";
  if (ready && measuring) status = `Measuring traffic on fixed timers: ${baseline} of ${MIN_BASELINE_SECONDS} s`;
  else if (ready && !active) status = "Lights run on fixed timers and ignore the traffic.";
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
          <button className={`button ${active ? "button-secondary" : "button-primary"}`} type="button" onClick={toggle} disabled={!ready || !apiReady || measuring} aria-pressed={active}>
            {active ? <PowerOff size={16} /> : <Power size={16} />}{active ? "Turn off Urban Flow" : "Turn on Urban Flow"}
          </button>
          <p className="vit-status" role="status">{status}</p>
          <button className="vit-tool" type="button" onClick={() => send({ type: "overview" })} disabled={!ready}><MapIcon size={15} />Whole campus</button>
          <button className="vit-tool" type="button" onClick={toggleFullscreen}><Expand size={15} />Full screen</button>
        </div>
        {error && <p className="vit-error" role="alert">{error}</p>}
        <div className="vit-frame">
          {load && <iframe ref={frameRef} src="/vit-sim/index.html?urbanflow=1" title="VIT Vellore campus traffic simulation" />}
          {!ready && <div className="vit-loading"><LoaderCircle className="spin" size={22} />Loading the campus…</div>}
        </div>
        <div className="vit-metrics">
          {METRICS.map((metric) => <Metric key={metric.key} metric={metric} before={before?.[metric.key]} now={settled?.[metric.key]} />)}
        </div>
      </div>

      {state && (
        <div className="vit-table-wrap">
          <table className="vit-table">
            <thead><tr><th>Junction</th><th>Light now</th><th>Vehicles by approach</th><th>Green time</th><th>Decision</th></tr></thead>
            <tbody>
              {state.junctions.map((junction) => {
                const plan = active ? plans[junction.id] : null;
                return (
                  <tr key={junction.id}>
                    <td><button type="button" onClick={() => { send({ type: "focus", id: junction.id }); stageRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }}>{junction.name.replace(/ jn$/, "")}</button></td>
                    <td><span className={`vit-light light-${junction.phase}`} />{LIGHT[junction.phase]}{plan && junction.phase === "G" ? `, ${plan.directions[junction.current]}` : ""}</td>
                    <td className="vit-approaches">
                      {junction.approaches.map((approach, index) => (
                        <span key={index} className={index === junction.current && junction.phase === "G" ? "is-green" : ""}>
                          {plan ? `${plan.directions[index][0]} ` : ""}{approach.vehicles}
                        </span>
                      ))}
                    </td>
                    <td>{plan ? `${plan.green_seconds} s` : "Fixed"}</td>
                    <td>{plan ? plan.reason : "None, timer only"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="vit-note">Vehicle counts come from the simulation&apos;s own road detectors, not from camera analysis. All times are simulated seconds, averaged over the last 60.</p>
    </section>
  );
}
