// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import { useEffect, useState } from "react";
import { Camera, LoaderCircle, RotateCcw, Save, Trash2, Upload } from "lucide-react";
import { api, pictureForm } from "./VitLive.jsx";

const DIRECTIONS = ["North", "South", "East", "West"];
const MAX_POINTS = 32;
const MAX_WIDTH = 1920;

// Redrawing the picture turns phone photos the right way up and keeps them under the upload limit.
async function readPicture(file) {
  const bitmap = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, MAX_WIDTH / Math.max(bitmap.width, bitmap.height));
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.93));
  return { blob, url: URL.createObjectURL(blob), ratio: `${canvas.width} / ${canvas.height}` };
}

export default function ZonePanel({ apiReady }) {
  const [direction, setDirection] = useState("North");
  const [saved, setSaved] = useState({});
  const [picture, setPicture] = useState(null);
  const [points, setPoints] = useState([]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!apiReady) return;
    api("/api/camera-zones", { method: "GET" }).then(({ zones = {} }) => {
      setSaved(zones);
      setPoints((now) => (now.length ? now : zones.North ?? []));
    }, () => setError("The saved counting areas could not be loaded."));
  }, [apiReady]);

  useEffect(() => () => { if (picture) URL.revokeObjectURL(picture.url); }, [picture]);

  const edit = (next) => { setPoints(next); setResult(null); setNote(""); };
  const chooseDirection = (next) => { setDirection(next); edit(saved[next] ?? []); };

  const run = async (name, work) => {
    setBusy(name);
    setError("");
    setNote("");
    try { await work(); } catch (problem) { setError(problem.message); } finally { setBusy(""); }
  };
  const open = (file) => file && run("open", async () => {
    setResult(null);
    setPicture(await readPicture(file).catch(() => { throw new Error("This picture could not be opened. Use a JPG or PNG file."); }));
  });
  const addPoint = (event) => {
    if (points.length >= MAX_POINTS) return;
    const box = event.currentTarget.getBoundingClientRect();
    const part = (value) => Math.min(1, Math.max(0, Number(value.toFixed(4))));
    edit([...points, [part((event.clientX - box.left) / box.width), part((event.clientY - box.top) / box.height)]]);
  };
  const test = () => run("test", async () => {
    setResult(await api("/api/vit/camera-count", { body: pictureForm({ zone: JSON.stringify(points) }, picture.blob), signal: AbortSignal.timeout(90000) }));
  });
  const store = (next) => run("save", async () => {
    const { zones } = await api(`/api/camera-zones/${direction}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ points: next }) });
    setSaved(zones);
    setPoints(zones[direction] ?? []);
    setResult(null);
    setNote(next ? `Saved. ${direction} videos now count only inside this area.` : `Removed. ${direction} videos find the road by themselves again.`);
  });

  const box = (item, index, className) => {
    const [x0, y0, x1, y1] = item.box;
    return <rect key={`${className}${index}`} className={className} x={x0 * 1000} y={y0 * 1000} width={(x1 - x0) * 1000} height={(y1 - y0) * 1000} />;
  };

  return (
    <div className="vit-panel zone-panel">
      <div className="vit-panel-head">
        <h3><Camera size={18} />Counting area of a real camera</h3>
        <p>{DIRECTIONS.filter((d) => saved[d]).length} of 4 saved</p>
      </div>
      <p className="zone-help">Open a picture taken from the traffic light, then click the corners of your own road, going around it. Vehicles outside the area (parked, footpath, other side, other roads) are never counted.</p>
      <div className="vit-camera-tools">
        <label>Road
          <select value={direction} onChange={(event) => chooseDirection(event.target.value)} disabled={Boolean(busy)}>
            {DIRECTIONS.map((d) => <option key={d} value={d}>{d}{saved[d] ? " (saved)" : ""}</option>)}
          </select>
        </label>
        <label className="vit-tool zone-file"><Upload size={15} />Open picture
          <input type="file" accept="image/jpeg,image/png" onChange={(event) => { open(event.target.files?.[0]); event.target.value = ""; }} />
        </label>
        <button className="vit-tool" type="button" onClick={() => edit(points.slice(0, -1))} disabled={!points.length || Boolean(busy)}><RotateCcw size={15} />Undo corner</button>
        <button className="vit-tool" type="button" onClick={() => edit([])} disabled={!points.length || Boolean(busy)}><Trash2 size={15} />Clear</button>
        <button className="vit-tool" type="button" onClick={test} disabled={!apiReady || !picture || points.length < 3 || Boolean(busy)}>{busy === "test" ? <LoaderCircle className="spin" size={15} /> : <Camera size={15} />}{busy === "test" ? "Counting…" : "Test the count"}</button>
        <button className="vit-tool" type="button" onClick={() => store(points)} disabled={!apiReady || points.length < 3 || Boolean(busy)}><Save size={15} />Save for {direction}</button>
        {saved[direction] && <button className="vit-tool" type="button" onClick={() => store(null)} disabled={!apiReady || Boolean(busy)}>Remove saved area</button>}
      </div>
      {error && <p className="vit-error" role="alert">{error}</p>}
      <div className="zone-body">
        {picture ? (
          <figure className="vit-shot">
            <div className="zone-canvas" style={{ aspectRatio: picture.ratio }} onClick={busy ? undefined : addPoint} data-testid="zone-canvas">
              <img src={picture.url} alt={`${direction} camera`} draggable={false} />
              <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
                <polygon points={points.map(([x, y]) => `${x * 1000},${y * 1000}`).join(" ")} />
                {result?.ignored_boxes.map((item, index) => box(item, index, "is-ignored"))}
                {result?.counted_boxes.map((item, index) => box(item, index, "is-counted"))}
              </svg>
              {points.map(([x, y], index) => <i key={index} style={{ left: `${x * 100}%`, top: `${y * 100}%` }}>{index + 1}</i>)}
            </div>
          </figure>
        ) : <p className="vit-empty">No picture open yet.</p>}
        <p className="zone-result" role="status">
          {result ? <><strong>{result.count} counted, {result.ignored} left out.</strong> {result.status === "ok" ? "The picture is clear enough." : `Warning: the picture is ${result.status}, so do not trust this count.`}</> : note || (picture && `${points.length} corner${points.length === 1 ? "" : "s"} marked${points.length < 3 ? ", at least 3 needed" : ""}.`)}
        </p>
        <p className="vit-note">The VIT demo counts with a model trained on simulation pictures, so it misses more vehicles in real photos. Always compare the test with your own count.</p>
      </div>
    </div>
  );
}
