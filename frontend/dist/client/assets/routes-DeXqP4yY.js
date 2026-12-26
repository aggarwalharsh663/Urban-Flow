import { a as e, i as t, n as P_fn, o as r, r as i } from "./index-DnCizUbG.js";
var s = r(i());
var P = r(P_fn());
var ne = s.lazy(() => import("./TrafficChart-Bdy8vnFn.js"));

function createIcon(name, paths) {
  return function Icon({ size = 24, strokeWidth = 2, className = "", style, color = "currentColor", ...rest }) {
    return (0, P.jsx)("svg", {
      xmlns: "http://www.w3.org/2000/svg",
      width: size,
      height: size,
      viewBox: "0 0 24 24",
      fill: "none",
      stroke: color,
      strokeWidth,
      strokeLinecap: "round",
      strokeLinejoin: "round",
      className: `lucide lucide-${name} ${className}`.trim(),
      style,
      ...rest,
      children: paths.map(([tag, attrs], idx) => (0, P.jsx)(tag, { ...attrs, key: idx }))
    });
  };
}

var A = createIcon("sun", [["circle", { cx: 12, cy: 12, r: 4 }], ["path", { d: "M12 2v2" }], ["path", { d: "M12 20v2" }], ["path", { d: "m4.93 4.93 1.41 1.41" }], ["path", { d: "m17.66 17.66 1.41 1.41" }], ["path", { d: "M2 12h2" }], ["path", { d: "M20 12h2" }], ["path", { d: "m6.34 17.66-1.41 1.41" }], ["path", { d: "m19.07 4.93-1.41 1.41" }]]);
var T = createIcon("moon", [["path", { d: "M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" }]]);
var E = createIcon("rotate-ccw", [["path", { d: "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" }], ["path", { d: "M3 3v5h5" }]]);
var C = createIcon("info", [["circle", { cx: 12, cy: 12, r: 10 }], ["path", { d: "M12 16v-4" }], ["path", { d: "M12 8h.01" }]]);
var p = createIcon("arrow-up", [["path", { d: "m5 12 7-7 7 7" }], ["path", { d: "M12 19V5" }]]);
var w = createIcon("loader-circle", [["path", { d: "M21 12a9 9 0 1 1-6.219-8.56" }]]);
var y = createIcon("cloud-upload", [["path", { d: "M12 13v8" }], ["path", { d: "M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242" }], ["path", { d: "m8 17 4-4 4 4" }]]);
var M = createIcon("video", [["path", { d: "m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5" }], ["rect", { x: 2, y: 6, width: 14, height: 12, rx: 2 }]]);
var m = createIcon("car-front", [["path", { d: "m21 8-2 2-1.5-3.7A2 2 0 0 0 15.64 5H8.36a2 2 0 0 0-1.86 1.3L5 10 3 8" }], ["path", { d: "M7 14h.01" }], ["path", { d: "M17 14h.01" }], ["rect", { width: 18, height: 8, x: 3, y: 10, rx: 2 }], ["path", { d: "M5 18v2" }], ["path", { d: "M19 18v2" }]]);
var S = createIcon("gauge", [["path", { d: "m12 14 4-4" }], ["path", { d: "M3.34 19a10 10 0 1 1 17.32 0" }]]);
var v = createIcon("clock-3", [["circle", { cx: 12, cy: 12, r: 10 }], ["polyline", { points: "12 6 12 12 16.5 12" }]]);
var N = createIcon("x", [["path", { d: "M18 6 6 18" }], ["path", { d: "m6 6 12 12" }]]);
var ee = createIcon("download", [["path", { d: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" }], ["polyline", { points: "7 10 12 15 17 10" }], ["line", { x1: 12, x2: 12, y1: 15, y2: 3 }]]);
var h = createIcon("chart-column", [["path", { d: "M3 3v16a2 2 0 0 0 2 2h16" }], ["path", { d: "M18 17V9" }], ["path", { d: "M13 17V5" }], ["path", { d: "M8 17v-3" }]]);
var te = createIcon("map-pin", [["path", { d: "M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0" }], ["circle", { cx: 12, cy: 10, r: 3 }]]);
var d = createIcon("arrow-down", [["path", { d: "M12 5v14" }], ["path", { d: "m19 12-7 7-7-7" }]]);
var j = createIcon("triangle-alert", [["path", { d: "m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" }], ["path", { d: "M12 9v4" }], ["path", { d: "M12 17h.01" }]]);
var _ = createIcon("circle-help", [["circle", { cx: 12, cy: 12, r: 10 }], ["path", { d: "M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" }], ["path", { d: "M12 17h.01" }]]);
var D = createIcon("shield-check", [["path", { d: "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" }], ["path", { d: "m9 12 2 2 4-4" }]]);
var O = createIcon("sliders-horizontal", [["line", { x1: 21, x2: 14, y1: 4, y2: 4 }], ["line", { x1: 10, x2: 3, y1: 4, y2: 4 }], ["line", { x1: 21, x2: 12, y1: 12, y2: 12 }], ["line", { x1: 8, x2: 3, y1: 12, y2: 12 }], ["line", { x1: 21, x2: 16, y1: 20, y2: 20 }], ["line", { x1: 12, x2: 3, y1: 20, y2: 20 }], ["line", { x1: 14, x2: 14, y1: 2, y2: 6 }], ["line", { x1: 8, x2: 8, y1: 10, y2: 14 }], ["line", { x1: 16, x2: 16, y1: 18, y2: 22 }]]);
var x = createIcon("file-video-2", [["path", { d: "M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4" }], ["path", { d: "M14 2v4a2 2 0 0 0 2 2h4" }], ["rect", { width: 8, height: 6, x: 2, y: 12, rx: 1 }], ["path", { d: "m10 15.5 4 2.5v-5l-4 2.5z" }]]);
var b = createIcon("file-image", [["path", { d: "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" }], ["path", { d: "M14 2v4a2 2 0 0 0 2 2h4" }], ["circle", { cx: 10, cy: 12, r: 2 }], ["path", { d: "m20 17-1.296-1.296a2.41 2.41 0 0 0-3.408 0L9 22" }]]);
var k = createIcon("sparkles", [["path", { d: "M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z" }], ["path", { d: "M20 3v4" }], ["path", { d: "M22 5h-4" }], ["path", { d: "M4 17v2" }], ["path", { d: "M5 18H3" }]]);
var g = createIcon("chevron-right", [["path", { d: "m9 18 6-6-6-6" }]]);

var ArrowUpRight = createIcon("arrow-up-right", [["path", { d: "M7 7h10v10" }], ["path", { d: "M7 17 17 7" }]]);
var ArrowDownLeft = createIcon("arrow-down-left", [["path", { d: "M17 7 7 17" }], ["path", { d: "M17 17H7V7" }]]);

var API = "";
var I = ["North", "South", "East", "West"];
var L = {
  North: "oklch(0.85 0.17 88)",
  South: "oklch(0.62 0.15 255)",
  East: "oklch(0.66 0.2 28)",
  West: "oklch(0.68 0.15 150)"
};
var R = {
  North: p,
  South: d,
  East: ArrowUpRight,
  West: ArrowDownLeft
};
var z = {
  "Balanced traffic": { North: 8, South: 8, East: 8, West: 8 },
  "Heavy North traffic": { North: 32, South: 6, East: 9, West: 7 },
  "Rush hour": { North: 24, South: 20, East: 29, West: 19 },
  "Low night traffic": { North: 2, South: 1, East: 2, West: 1 }
};

async function B(url, options) {
  const fullUrl = url.startsWith("http") ? url : `${API}${url}`;
  const response = await fetch(fullUrl, options);
  const jsonBody = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(jsonBody.detail || "The request could not be completed.");
  return jsonBody;
}

function V(path) {
  if (!path) return "";
  if (path.startsWith("http")) return path;
  return `${API}${path}`;
}

function H(value) {
  return new Intl.DateTimeFormat(void 0, {
    dateStyle: "medium",
    timeStyle: "short"
  }).format(new Date(value));
}

function U(report) {
  const y = report.yellow_seconds ?? report.cycle?.yellow_seconds_per_phase ?? 3;
  const fullCycle = report.cycle?.estimated_full_cycle_seconds ?? report.cycle?.total_green_seconds ?? 120;
  const lines = [
    `# Adaptive Traffic Signal Plan — ${report.junction_name}`,
    "",
    `- Analysed: ${H(report.analysed_at)}`,
    `- Input: ${report.source}`,
    `- Vehicles counted: ${report.total_vehicle_count}`,
    "",
    "## Direction summary",
    "",
    "| Direction | Vehicles | Green Time | Yellow Time | Red Light | Red+Yellow Waiting | Status |",
    "|---|---:|---:|---:|---:|---:|---|",
    ...I.map((direction) => {
      const g = report.green_times[direction];
      const r = report.red_times?.[direction] ?? Math.max(0, fullCycle - g - y);
      const ry = report.red_yellow_times?.[direction] ?? Math.max(0, fullCycle - g);
      return `| ${direction} | ${report.counts[direction]} | ${g} sec | ${y} sec | ${r} sec | ${ry} sec | ${report.status[direction]} |`;
    }),
    "",
    "## Cycle summary",
    "",
    `- Total cycle: ${fullCycle} sec`,
    `- Green budget: ${report.cycle.total_green_seconds} sec`,
    `- Yellow transition: ${y} sec per phase`,
    `- Red+Yellow clearance per approach: ${fullCycle - Math.round(report.cycle.total_green_seconds / 4)} sec average`,
    "",
    `## Why this plan?`,
    "",
    report.explanation,
    "",
    `> ${report.safety_note}`,
    "",
    "Prototype decision support only. Never connect this report to a live traffic controller."
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${report.junction_name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-signal-plan.md`;
  link.click();
  URL.revokeObjectURL(link.href);
}

function W({direction:e,size:t=18}){let n=R[e];return(0,P.jsx)(n,{size:t,strokeWidth:2.2})}function G({health:e,theme:t,onToggleTheme:n,activeNav:av="dashboard",onNavClick:ov}){let r=e?.apiAvailable;let handleNav=(ev,targetId,navKey)=>{ev.preventDefault();if(ov)ov(navKey);let el=document.getElementById(targetId);if(el){el.scrollIntoView({behavior:"smooth",block:"start"});}if(window.history?.pushState){window.history.pushState(null,"",`#${targetId}`);}};return(0,P.jsxs)(`header`,{className:`topbar`,children:[(0,P.jsx)(`a`,{className:`brand`,href:`#top`,onClick:(ev)=>handleNav(ev,"dashboard","dashboard"),"aria-label":`Adaptive Traffic Signal System home`,children:(0,P.jsx)(`img`,{src:t===`light`?`/urban-flow-light.png`:`/urban-flow-dark.png`,alt:`UrbanFlow — Adaptive Traffic Signal System`})}),(0,P.jsxs)(`nav`,{className:`top-nav`,"aria-label":`Main Navigation`,children:[(0,P.jsx)(`a`,{className:av==="dashboard"?"active":"",href:`#dashboard`,onClick:(ev)=>handleNav(ev,"dashboard","dashboard"),children:`Dashboard`}),(0,P.jsx)(`a`,{className:av==="analysis"?"active":"",href:`#analysis`,onClick:(ev)=>handleNav(ev,"analysis","analysis"),children:`Analysis`}),(0,P.jsx)(`a`,{className:av==="safety"?"active":"",href:`#safety`,onClick:(ev)=>handleNav(ev,"safety","safety"),children:`Safety & limits`})]}),(0,P.jsxs)(`div`,{className:`topbar-actions`,children:[(0,P.jsxs)(`button`,{className:`theme-toggle`,type:`button`,onClick:n,"aria-label":`Switch to ${t===`dark`?`light`:`dark`} view`,title:`Switch to ${t===`dark`?`light`:`dark`} view`,children:[t===`dark`?(0,P.jsx)(A,{size:15}):(0,P.jsx)(T,{size:15}),(0,P.jsx)(`span`,{children:t===`dark`?`Light`:`Dark`})]}),(0,P.jsxs)(`div`,{className:`local-status ${e?.authRequired?`auth-required`:e?.apiAvailable&&!e?.computerVisionReady?`vision-unavailable`:``}`,children:[(0,P.jsx)(`span`,{className:`status-dot ${!r||e?.authRequired||(e?.apiAvailable&&!e?.computerVisionReady)?`offline`:``}`}),e===null?`Checking local API`:!r?`API unavailable`:e?.authRequired?`Authentication required: Check local dev token configuration`:!e.computerVisionReady?`Simulation ready · vision setup needed`:!e.modelAvailable?`Local model needed`:`Local system online`]})]})]})}function K({direction:e,report:t}){let n=t?.counts?.[e]??0,r=t?.green_times?.[e]??30,i=t?.yellow_seconds??t?.cycle?.yellow_seconds_per_phase??3,a=t?.cycle?.estimated_full_cycle_seconds??t?.cycle?.total_green_seconds??120,o=t?.red_times?.[e]??Math.max(0,a-r-i),s=t?.red_yellow_times?.[e]??Math.max(0,a-r),c=t?.status?.[e]??`Awaiting data`;return(0,P.jsxs)(`article`,{className:`direction-card`,style:{"--direction":L[e]},children:[(0,P.jsxs)(`div`,{className:`direction-top`,children:[(0,P.jsx)(`span`,{className:`direction-icon`,children:(0,P.jsx)(W,{direction:e})}),(0,P.jsx)(`span`,{className:`traffic-status ${c.toLowerCase().replace(` `,`-`)}`,children:c})]}),(0,P.jsx)(`div`,{className:`direction-name`,children:e}),(0,P.jsxs)(`div`,{className:`direction-metrics`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`strong`,{children:n}),(0,P.jsx)(`span`,{children:`vehicles`})]}),(0,P.jsx)(`div`,{className:`metric-divider`}),(0,P.jsxs)(`div`,{children:[(0,P.jsxs)(`strong`,{style:{color:`var(--go)`},children:[r,(0,P.jsx)(`small`,{children:`s`})]}),(0,P.jsx)(`span`,{children:`green`})]}),(0,P.jsx)(`div`,{className:`metric-divider`}),(0,P.jsxs)(`div`,{children:[(0,P.jsxs)(`strong`,{style:{color:`var(--stop)`},children:[o,(0,P.jsx)(`small`,{children:`s`})]}),(0,P.jsx)(`span`,{children:`red`})]})]}),(0,P.jsxs)(`div`,{className:`direction-submetrics`,children:[(0,P.jsxs)(`span`,{children:[`Yellow: `,(0,P.jsxs)(`b`,{children:[i,`s`]})]}),(0,P.jsxs)(`span`,{children:[`Red+Yellow: `,(0,P.jsxs)(`b`,{children:[s,`s`]})]})]}),(0,P.jsx)(`div`,{className:`card-bar`,children:(0,P.jsx)(`i`,{style:{width:`${Math.max(4,r/a*100)}%`}})})]})}function q({report:e}){return(0,P.jsxs)(`div`,{className:`junction`,children:[(0,P.jsx)(`div`,{className:`road road-ns`}),(0,P.jsx)(`div`,{className:`road road-ew`}),(0,P.jsx)(`div`,{className:`intersection`}),(0,P.jsx)(`div`,{className:`lane-mark lane-n`}),(0,P.jsx)(`div`,{className:`lane-mark lane-s`}),(0,P.jsx)(`div`,{className:`lane-mark lane-e`}),(0,P.jsx)(`div`,{className:`lane-mark lane-w`}),(0,P.jsxs)(`div`,{className:`junction-center`,children:[(0,P.jsxs)(`span`,{className:`signal-lights`,children:[(0,P.jsx)(`i`,{}),(0,P.jsx)(`i`,{className:`lit`}),(0,P.jsx)(`i`,{})]}),(0,P.jsx)(`small`,{children:`JUNCTION`})]}),I.flatMap(t=>{let n=e?.counts?.[t],r=n==null?1:Math.max(1,Math.min(3,Math.ceil(n/14)));return Array.from({length:r},(e,n)=>(0,P.jsx)(`div`,{className:`junction-car car-${t.toLowerCase()} lane-${n%2?`b`:`a`}`,style:{"--direction":L[t],animationDelay:`${(n*2.6+I.indexOf(t)*1.3).toFixed(1)}s`,animationDuration:`${(6.5+n*1.7).toFixed(1)}s`}},`${t}-${n}`))}),I.map(t=>{let n=R[t];return(0,P.jsxs)(`div`,{className:`junction-label label-${t.toLowerCase()}`,style:{"--direction":L[t]},children:[(0,P.jsx)(n,{size:15}),t,(0,P.jsx)(`b`,{children:e?.counts?.[t]??`—`})]},t)})]})}function J({report:e,setJunctionName:t}){let[n,r]=(0,s.useState)(e?.junction_name||``);return(0,s.useEffect)(()=>r(e?.junction_name||``),[e?.junction_name]),(0,P.jsxs)(P.Fragment,{children:[(0,P.jsxs)(`section`,{className:`hero`,id:`dashboard`,children:[(0,P.jsxs)(`div`,{className:`hero-copy`,children:[(0,P.jsxs)(`div`,{className:`eyebrow`,children:[(0,P.jsx)(`span`,{className:`eyebrow-line`}),`LOCAL COMPUTER VISION `,(0,P.jsx)(`span`,{className:`eyebrow-tag`,children:`PROTOTYPE`})]}),(0,P.jsxs)(`h1`,{children:[`Adaptive Traffic`,(0,P.jsx)(`br`,{}),(0,P.jsx)(`span`,{children:`Signal System`})]}),(0,P.jsx)(`p`,{className:`hero-subtitle`,children:`Using local computer vision to recommend smarter signal timings.`}),(0,P.jsxs)(`div`,{className:`hero-actions`,children:[(0,P.jsxs)(`a`,{className:`button button-primary`,href:`#analysis`,children:[(0,P.jsx)(k,{size:16}),`Analyse a junction`,(0,P.jsx)(g,{size:16})]}),(0,P.jsxs)(`a`,{className:`text-link`,href:`#how-it-works`,children:[`How it works `,(0,P.jsx)(d,{size:14})]})]}),(0,P.jsxs)(`div`,{className:`hero-facts`,children:[(0,P.jsxs)(`span`,{children:[(0,P.jsx)(D,{size:15}),`Local processing`]}),(0,P.jsxs)(`span`,{children:[(0,P.jsx)(S,{size:15}),`Deterministic timing`]}),(0,P.jsxs)(`span`,{children:[(0,P.jsx)(_,{size:15}),`Decision support`]})]})]}),(0,P.jsxs)(`div`,{className:`hero-visual`,children:[(0,P.jsx)(`div`,{className:`visual-glow`}),(0,P.jsx)(`div`,{className:`visual-grid`}),(0,P.jsx)(q,{report:e}),(0,P.jsxs)(`div`,{className:`visual-caption`,children:[(0,P.jsx)(`span`,{className:`pulse-dot`}),`LIVE JUNCTION OVERVIEW `,(0,P.jsx)(`span`,{children:`·`}),` QUADRANT ZONES`]})]})]}),(0,P.jsxs)(`section`,{className:`section-block directions-section`,children:[(0,P.jsxs)(`div`,{className:`section-heading`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsxs)(`div`,{className:`eyebrow`,children:[(0,P.jsx)(`span`,{className:`eyebrow-line`}),`INTERSECTION OVERVIEW`]}),(0,P.jsx)(`h2`,{children:`Traffic by direction`})]}),(0,P.jsxs)(`div`,{className:`junction-name`,children:[(0,P.jsx)(te,{size:15}),(0,P.jsx)(`input`,{"aria-label":`Junction name`,value:n,placeholder:`Junction name`,onChange:e=>{r(e.target.value),t(e.target.value)}})]})]}),(0,P.jsx)(`div`,{className:`direction-grid`,children:I.map(t=>(0,P.jsx)(K,{direction:t,report:e},t))}),(0,P.jsxs)(`div`,{className:`prototype-note`,children:[(0,P.jsx)(C,{size:16}),(0,P.jsx)(`span`,{children:`Prototype only — recommendations must be reviewed before real-world use.`})]})]})]})}function Y({onReport:e,junctionName:t,greenBudget:n=120,onBudgetChange:r}){let i=(0,s.useRef)(null),[a,o]=(0,s.useState)(null),[c,l]=(0,s.useState)(``),[u,d]=(0,s.useState)(!1),[f,p]=(0,s.useState)(``);(0,s.useEffect)(()=>()=>{c.startsWith(`blob:`)&&URL.revokeObjectURL(c)},[c]);let m=e=>{if(!e)return;let t=e.name.toLowerCase().split(`.`).pop(),n=[`jpg`,`jpeg`,`jpe`,`png`].includes(t)||[`image/jpeg`,`image/png`].includes(e.type),r=t===`mp4`||e.type===`video/mp4`;if(!n&&!r){p(`Choose a JPG, JPEG, PNG, or MP4 file.`);return}if(e.size>104857600){p(`File is larger than the 100 MB limit.`);return}p(``),o(e),l(URL.createObjectURL(e))};return(0,P.jsxs)(`div`,{className:`upload-panel`,children:[(0,P.jsxs)(`div`,{className:`dropzone ${c?`has-preview`:``}`,onDragOver:e=>e.preventDefault(),onDrop:e=>{e.preventDefault(),m(e.dataTransfer.files[0])},children:[(0,P.jsx)(`input`,{ref:i,type:`file`,accept:`.jpg,.jpeg,.jpe,.png,.mp4,image/jpeg,image/png,video/mp4`,hidden:!0,onChange:e=>m(e.target.files[0])}),c?(0,P.jsxs)(`div`,{className:`preview-wrap`,children:[a.type.startsWith(`video/`)||a.name.endsWith(`.mp4`)?(0,P.jsx)(`video`,{src:c,controls:!0}):(0,P.jsx)(`img`,{src:c,alt:`Uploaded junction preview`}),(0,P.jsxs)(`div`,{className:`preview-footer`,children:[(0,P.jsx)(`span`,{children:a.name}),(0,P.jsx)(`button`,{className:`icon-button`,onClick:()=>{o(null),l(``),p(``),i.current&&(i.current.value=``)},"aria-label":`Remove file`,children:(0,P.jsx)(N,{size:16})})]})]}):(0,P.jsxs)(`button`,{className:`drop-content`,onClick:()=>i.current?.click(),children:[(0,P.jsx)(`span`,{className:`upload-icon`,children:(0,P.jsx)(y,{size:23})}),(0,P.jsx)(`strong`,{children:`Drop a junction image or video here`}),(0,P.jsxs)(`span`,{children:[`or `,(0,P.jsx)(`u`,{children:`browse files`}),` from your device`]}),(0,P.jsxs)(`small`,{children:[(0,P.jsx)(b,{size:13}),` JPG, JPEG, JPE, PNG `,(0,P.jsx)(`i`,{}),` `,(0,P.jsx)(x,{size:13}),` MP4 · up to 100 MB`]})]})]}),f&&(0,P.jsxs)(`div`,{className:`inline-error`,children:[(0,P.jsx)(j,{size:15}),f]}),(0,P.jsx)(Q,{budget:n,onChange:r,title:`Signal Cycle Green Budget`,description:`Pre-set green budget before running video/image analysis`}),(0,P.jsxs)(`div`,{className:`upload-actions`,children:[(0,P.jsxs)(`span`,{className:`local-process`,children:[(0,P.jsx)(D,{size:14}),`Files stay on this machine`]}),(0,P.jsx)(`button`,{onClick:async()=>{if(!a)return;d(!0),p(``);let r=new FormData;r.append(`file`,a),t?.trim()&&r.append(`junction_name`,t.trim()),r.append(`green_budget`,n);try{e(await B(a.type.startsWith(`video/`)||a.name.toLowerCase().endsWith(`.mp4`)?`/api/analyse-video`:`/api/analyse-image`,{method:`POST`,body:r}))}catch(e){p(e.message)}finally{d(!1)}},className:`button button-primary analyse-button`,disabled:!a||u,children:u?(0,P.jsxs)(P.Fragment,{children:[(0,P.jsx)(w,{className:`spin`,size:16}),`Detecting vehicles locally…`]}):(0,P.jsxs)(P.Fragment,{children:[(0,P.jsx)(k,{size:16}),`Analyse traffic`]})})]})]})}function X({onReport:e,junctionName:t,greenBudget:n=120,onBudgetChange:r}){let[i,a]=(0,s.useState)({...z[`Balanced traffic`]}),[o,c]=(0,s.useState)(`Balanced traffic`),[l,u]=(0,s.useState)(!1),[d,f]=(0,s.useState)(``),p=(e,t)=>{a(n=>({...n,[e]:Math.max(0,Math.min(999,Number(t)||0))})),c(``)};return(0,P.jsxs)(`div`,{className:`simulation-panel`,children:[(0,P.jsxs)(`div`,{className:`simulation-top`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{className:`sim-icon`,children:(0,P.jsx)(S,{size:18})}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`strong`,{children:`Manual count input`}),(0,P.jsx)(`small`,{children:`Try a preset or enter your own counts.`})]})]}),(0,P.jsxs)(`select`,{"aria-label":`Traffic preset`,value:o,onChange:e=>{c(e.target.value),e.target.value&&a({...z[e.target.value]})},children:[(0,P.jsx)(`option`,{value:``,children:`Choose a preset`}),Object.keys(z).map(e=>(0,P.jsx)(`option`,{children:e},e))]})]}),(0,P.jsx)(`div`,{className:`count-input-grid`,children:I.map(e=>(0,P.jsxs)(`label`,{children:[(0,P.jsxs)(`span`,{style:{color:L[e]},children:[(0,P.jsx)(W,{direction:e,size:15}),e]}),(0,P.jsxs)(`div`,{className:`number-input`,children:[(0,P.jsx)(`button`,{onClick:()=>p(e,i[e]-1),"aria-label":`Decrease ${e} count`,children:`−`}),(0,P.jsx)(`input`,{"aria-label":`${e} vehicle count`,type:`number`,min:`0`,max:`999`,value:i[e],onChange:t=>p(e,t.target.value)}),(0,P.jsx)(`button`,{onClick:()=>p(e,i[e]+1),"aria-label":`Increase ${e} count`,children:`+`})]})]},e))}),d&&(0,P.jsxs)(`div`,{className:`inline-error`,children:[(0,P.jsx)(j,{size:15}),d]}),(0,P.jsx)(Q,{budget:n,onChange:r,title:`Signal Cycle Green Budget`,description:`Pre-set green budget before running simulation`}),(0,P.jsxs)(`button`,{className:`button button-secondary simulate-button`,onClick:async()=>{u(!0),f(``);try{e(await B(`/api/simulate`,{method:`POST`,headers:{"Content-Type":`application/json`},body:JSON.stringify({junction_name:t||`Demo Junction`,counts:i,green_budget:n})}))}catch(e){f(e.message)}finally{u(!1)}},disabled:l,children:[l?(0,P.jsx)(w,{className:`spin`,size:16}):(0,P.jsx)(E,{size:15}),l?`Building plan…`:`Use simulated traffic data`,(0,P.jsx)(g,{size:15})]})]})}
function Z_multi({onReport:e,junctionName:t,greenBudget:n=120,onBudgetChange:r}){
  let[dirs,setDirs]=(0,s.useState)({North:null,South:null,East:null,West:null});
  let[fps,setFps]=(0,s.useState)(2.0);
  let[busy,setBusy]=(0,s.useState)(!1);
  let[err,setErr]=(0,s.useState)("");
  let[isDraggingAll,setIsDraggingAll]=(0,s.useState)(!1);
  let masterRef=(0,s.useRef)(null);
  let refN=(0,s.useRef)(null),refS=(0,s.useRef)(null),refE=(0,s.useRef)(null),refW=(0,s.useRef)(null);
  let refs={North:refN,South:refS,East:refE,West:refW};
  let handleSelect=(dir,file)=>{
    if(!file)return;
    let ext=file.name.toLowerCase().split(".").pop();
    if(!["mp4","avi"].includes(ext)&&!file.type.startsWith("video/")){setErr("Video for "+dir+" must be an MP4 or AVI file.");return;}
    if(file.size>157286400){setErr("Video for "+dir+" is larger than the 150 MB limit.");return;}
    setErr("");setDirs(p=>({...p,[dir]:file}));
  };
  let handleSelectMultiple=fileList=>{
    if(!fileList||!fileList.length)return;
    let arr=Array.from(fileList);
    for(let f of arr){
      let ext=f.name.toLowerCase().split('.').pop();
      if(!["mp4","avi"].includes(ext)&&!f.type.startsWith("video/")){setErr("Must be MP4 or AVI: "+f.name);return;}
      if(f.size>157286400){setErr("File exceeds 150 MB: "+f.name);return;}
    }
    setErr("");
    let newDirs={...dirs};
    let unassigned=[];
    let assigned=new Set();
    for(let f of arr){
      let nm=f.name.toLowerCase();
      let match=null;
      if(nm.includes("north")||nm.includes("_n_")||nm.includes("-n-")||nm.includes("cam1")||nm.includes("cam_1"))match="North";
      else if(nm.includes("south")||nm.includes("_s_")||nm.includes("-s-")||nm.includes("cam2")||nm.includes("cam_2"))match="South";
      else if(nm.includes("east")||nm.includes("_e_")||nm.includes("-e-")||nm.includes("cam3")||nm.includes("cam_3"))match="East";
      else if(nm.includes("west")||nm.includes("_w_")||nm.includes("-w-")||nm.includes("cam4")||nm.includes("cam_4"))match="West";
      if(match&&!assigned.has(match)){newDirs[match]=f;assigned.add(match);}
      else unassigned.push(f);
    }
    let empty=I.filter(d=>!assigned.has(d));
    unassigned.forEach((f,idx)=>{
      if(idx<empty.length){newDirs[empty[idx]]=f;assigned.add(empty[idx]);}
    });
    setDirs(newDirs);
  };
  let clearAll=()=>{
    setDirs({North:null,South:null,East:null,West:null});
    I.forEach(d=>{if(refs[d]?.current)refs[d].current.value="";});
    if(masterRef.current)masterRef.current.value="";
    setErr("");
  };
  let removeFile=dir=>{setDirs(p=>({...p,[dir]:null}));if(refs[dir]?.current)refs[dir].current.value="";};
  let count=Object.values(dirs).filter(Boolean).length;
  let analyse=async()=>{
    if(count===0){setErr("Please select at least one approach video clip.");return;}
    setBusy(!0);setErr("");
    let form=new FormData();
    if(dirs.North)form.append("north_file",dirs.North);
    if(dirs.South)form.append("south_file",dirs.South);
    if(dirs.East)form.append("east_file",dirs.East);
    if(dirs.West)form.append("west_file",dirs.West);
    if(t?.trim())form.append("junction_name",t.trim().slice(0,100));
    form.append("green_budget",n);
    form.append("sample_fps",fps);
    try{
      let rep=await B("/api/analyse-multi-video",{method:"POST",body:form});
      e(rep);
    }catch(ex){
      setErr(ex.message||"Failed to process directional videos.");
    }finally{
      setBusy(!1);
    }
  };
  return (0,P.jsxs)("div",{className:"upload-panel",children:[
    (0,P.jsx)("input",{ref:masterRef,type:"file",multiple:!0,accept:".mp4,.avi,video/mp4,video/x-msvideo",hidden:!0,onChange:ev=>{handleSelectMultiple(ev.target.files);ev.target.value="";}}),
    (0,P.jsxs)("div",{style:{display:"flex",justifyContent:"space-between",alignItems:"center",flexWrap:"wrap",gap:12,marginBottom:12},children:[
      (0,P.jsxs)("div",{children:[
        (0,P.jsx)("strong",{style:{font:"700 15px var(--font-mono)",color:"var(--ink)"},children:"4-Direction Approach Video Selection"}),
        (0,P.jsx)("p",{style:{margin:"4px 0 0",fontSize:"12px",color:"var(--ink-soft)"},children:"Select all approach clips at once or individually for North, South, East, and West."})
      ]}),
      (0,P.jsxs)("div",{style:{display:"flex",gap:8,alignItems:"center"},children:[
        (0,P.jsxs)("button",{type:"button",className:"button button-primary",style:{padding:"8px 16px",font:"700 12px var(--font-mono)",display:"inline-flex",alignItems:"center",gap:6},onClick:()=>masterRef.current?.click(),children:[
          (0,P.jsx)(M,{size:16}),
          "Select All 4 Clips at Once"
        ]}),
        count>0&&(0,P.jsxs)("button",{type:"button",className:"button button-secondary",style:{padding:"8px 12px",font:"600 12px var(--font-mono)",display:"inline-flex",alignItems:"center",gap:4},onClick:clearAll,children:[
          (0,P.jsx)(N,{size:13}),
          "Clear All"
        ]})
      ]})
    ]}),
    (0,P.jsx)("div",{
      className:"multi-video-grid "+(isDraggingAll?"drag-over-all":""),
      onDragOver:ev=>{ev.preventDefault();setIsDraggingAll(!0);},
      onDragLeave:ev=>{if(!ev.currentTarget.contains(ev.relatedTarget))setIsDraggingAll(!1);},
      onDrop:ev=>{ev.preventDefault();setIsDraggingAll(!1);if(ev.dataTransfer.files?.length)handleSelectMultiple(ev.dataTransfer.files);},
      children:I.map(dir=>{
        let file=dirs[dir];
        return (0,P.jsxs)("div",{
          className:"multi-video-slot "+(file?"has-file":""),
          style:{"--direction":L[dir]},
          onDragOver:ev=>ev.preventDefault(),
          onDrop:ev=>{
            ev.preventDefault();ev.stopPropagation();setIsDraggingAll(!1);
            if(ev.dataTransfer.files?.length===1)handleSelect(dir,ev.dataTransfer.files[0]);
            else if(ev.dataTransfer.files?.length>1)handleSelectMultiple(ev.dataTransfer.files);
          },
          children:[
            (0,P.jsxs)("div",{className:"multi-video-slot-header",children:[
              (0,P.jsxs)("span",{className:"multi-video-badge",children:[(0,P.jsx)(W,{direction:dir,size:14}),dir+" Approach"]}),
              file&&(0,P.jsx)("button",{className:"icon-button",type:"button",onClick:()=>removeFile(dir),"aria-label":"Remove "+dir+" video",children:(0,P.jsx)(N,{size:14})})
            ]}),
            (0,P.jsx)("input",{ref:refs[dir],type:"file",accept:".mp4,.avi,video/mp4,video/x-msvideo",hidden:!0,onChange:ev=>handleSelect(dir,ev.target.files[0])}),
            file?(0,P.jsxs)("div",{className:"multi-video-selected",children:[
              (0,P.jsx)("span",{className:"multi-video-file-info",children:file.name}),
              (0,P.jsxs)("span",{className:"multi-video-file-size",children:[(file.size/(1024*1024)).toFixed(1)," MB · Ready"]})
            ]}):(0,P.jsxs)("button",{type:"button",className:"multi-video-empty-btn",onClick:()=>refs[dir]?.current?.click(),children:[
              (0,P.jsx)(M,{size:24}),
              (0,P.jsxs)("strong",{children:["Choose ",dir," Clip"]}),
              (0,P.jsx)("small",{children:"Click to pick or drop"})
            ]})
          ]
        },dir);
      })
    }),
    (0,P.jsxs)("div",{style:{margin:"14px 0",fontSize:"12px",color:"var(--ink-soft)",display:"flex",alignItems:"center",gap:6},children:[
      (0,P.jsx)(C,{size:14}),
      (0,P.jsxs)("span",{children:[(0,P.jsx)("strong",{children:"Graceful Fallback: "}),"Approaches without video receive baseline minimum green allocation (10s floor)."]})
    ]}),
    err&&(0,P.jsxs)("div",{className:"inline-error",children:[(0,P.jsx)(j,{size:15}),err]}),
    (0,P.jsx)(Q,{budget:n,onChange:r,title:"Signal Cycle Green Budget",description:"Total green budget distributed according to approach demand"}),
    (0,P.jsxs)("div",{className:"upload-actions",children:[
      (0,P.jsxs)("span",{className:"local-process",children:[(0,P.jsx)(D,{size:14}),"Local YOLOv8 + IoU Multi-Object Tracker (100% On-Device)"]}),
      (0,P.jsx)("button",{onClick:analyse,className:"button button-primary analyse-button",disabled:count===0||busy,children:busy?(0,P.jsxs)(P.Fragment,{children:[(0,P.jsx)(w,{className:"spin",size:16}),"Tracking traffic across "+count+" approaches…"]}):(0,P.jsxs)(P.Fragment,{children:[(0,P.jsx)(k,{size:16}),"Analyse "+(count>0?(count+" Approach"+(count>1?"es":"")):"Videos")]})})
    ]})
  ]});
}

function re({onReport:e,junctionName:t,greenBudget:n=120,onBudgetChange:r}){let[i,a]=(0,s.useState)(`multi_video`);return(0,P.jsxs)(`section`,{className:`section-block analysis-section`,id:`analysis`,children:[(0,P.jsxs)(`div`,{className:`section-heading`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsxs)(`div`,{className:`eyebrow`,children:[(0,P.jsx)(`span`,{className:`eyebrow-line`}),`LOCAL ANALYSIS`]}),(0,P.jsx)(`h2`,{children:`Give the junction a look`}),(0,P.jsx)(`p`,{className:`section-subtitle`,children:`Use a local YOLOv8 model to detect vehicles — or explore with sample counts.`})]}),(0,P.jsxs)(`span`,{className:`local-badge`,children:[(0,P.jsx)(`span`,{className:`status-dot`}),`PROCESSING STAYS LOCAL`]})]}),(0,P.jsxs)(`div`,{className:`analysis-card`,children:[(0,P.jsxs)(`div`,{className:`mode-tabs`,role:`tablist`,"aria-label":`Analysis mode`,children:[(0,P.jsxs)(`button`,{className:i===`upload`?`selected`:``,onClick:()=>a(`upload`),children:[(0,P.jsx)(M,{size:15}),`Image / video`]}),(0,P.jsxs)(`button`,{className:i===`multi_video`?`selected`:``,onClick:()=>a(`multi_video`),children:[(0,P.jsx)(M,{size:15}),`4-Direction Video (N/S/E/W)`]}),(0,P.jsxs)(`button`,{className:i===`simulate`?`selected`:``,onClick:()=>a(`simulate`),children:[(0,P.jsx)(S,{size:15}),`Simulated data`]})]}),i===`upload`?(0,P.jsx)(Y,{onReport:e,junctionName:t,greenBudget:n,onBudgetChange:r}):i===`multi_video`?(0,P.jsx)(Z_multi,{onReport:e,junctionName:t,greenBudget:n,onBudgetChange:r}):(0,P.jsx)(X,{onReport:e,junctionName:t,greenBudget:n,onBudgetChange:r})]}),(0,P.jsxs)(`div`,{className:`how-it-works`,id:`how-it-works`,children:[(0,P.jsx)(`span`,{className:`how-icon`,children:(0,P.jsx)(_,{size:17})}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`strong`,{children:`How the prototype works`}),(0,P.jsxs)(`p`,{children:[`OpenCV reads your upload; local YOLOv8 detects cars, motorcycles, buses, and trucks. Each bounding-box centre is assigned to one of four image quadrants. A separate deterministic rule distributes your configured green-time budget (`,n,`s) fairly.`]})]}),(0,P.jsxs)(`span`,{className:`how-steps`,children:[`INPUT `,(0,P.jsx)(g,{size:12}),` DETECT `,(0,P.jsx)(g,{size:12}),` RECOMMEND`]})]})]})}var Z=[60,90,120,150,180,240];function Q({budget:e,onChange:t,title:n=`Signal Cycle Budget`,description:r=`Total cycle duration (e.g. 120s total cycle)`}){let i=e=>{t(Math.max(40,Math.min(600,Math.round(Number(e)||120))))};return(0,P.jsxs)(`div`,{className:`cycle-adjuster`,children:[(0,P.jsxs)(`div`,{className:`adjuster-header`,children:[(0,P.jsxs)(`div`,{className:`adjuster-title`,children:[(0,P.jsx)(O,{size:15}),(0,P.jsx)(`span`,{children:n}),(0,P.jsxs)(`span`,{className:`adjuster-desc`,children:[`(`,r,`)`]})]}),(0,P.jsx)(`div`,{className:`adjuster-presets`,children:Z.map(t=>(0,P.jsxs)(`button`,{type:`button`,className:`preset-chip ${e===t?`active`:``}`,onClick:()=>i(t),children:[t,`s`]},t))})]}),(0,P.jsxs)(`div`,{className:`adjuster-inputs`,children:[(0,P.jsxs)(`div`,{className:`adjuster-controls`,children:[(0,P.jsx)(`button`,{type:`button`,onClick:()=>i(e-10),"aria-label":`Decrease budget`,children:`−`}),(0,P.jsx)(`input`,{type:`number`,min:`40`,max:`600`,step:`5`,value:e,onChange:e=>i(e.target.value),"aria-label":`Green budget seconds`}),(0,P.jsx)(`button`,{type:`button`,onClick:()=>i(e+10),"aria-label":`Increase budget`,children:`+`})]}),(0,P.jsxs)(`div`,{className:`adjuster-slider-wrap`,children:[(0,P.jsx)(`small`,{children:`40s`}),(0,P.jsx)(`input`,{type:`range`,min:`40`,max:`300`,step:`5`,value:e,onChange:e=>i(Number(e.target.value)),className:`adjuster-slider`,"aria-label":`Green budget slider`}),(0,P.jsx)(`small`,{children:`300s`}),(0,P.jsxs)(`span`,{className:`adjuster-badge`,children:[e,`s green · ~`,e+20,`s total cycle`]})]})]})]})}function ie(e,t=120){let n=[`North`,`South`,`East`,`West`],r=Math.max(40,Math.min(600,Math.round(Number(t)||120))),i=Math.max(5,Math.floor(r*.1)),a=Math.min(Math.floor(r*.65),r-3*i),o={North:i,South:i,East:i,West:i},s=r-i*4,c={...e};for(;s>0;){let e=n.filter(e=>o[e]<a);if(e.length===0){for(let e of n){if(s<=0)break;o[e]+=1,--s}break}let t=e.reduce((e,t)=>e+(c[t]||0),0);if(t===0)for(let t of e)c[t]=1;let r=t===0?e.length:t,i={};for(let t of e)i[t]=s*c[t]/r;let l=e.filter(e=>i[e]>=a-o[e]);if(l.length>0){for(let e of l){let t=a-o[e];o[e]+=t,s-=t,c[e]=0}continue}let u={},d=0;for(let t of e)u[t]=Math.floor(i[t]),o[t]+=u[t],d+=u[t];let f=s-d,p=[...e].sort((e,t)=>{let n=i[e]-u[e],r=i[t]-u[t];return Math.abs(r-n)>1e-6?r-n:c[t]-c[e]});for(let e=0;e<f;e++)o[p[e]]+=1;s=0}return o}function $(e,t){let n=ie(e.counts,t),r=Object.values(n).reduce((e,t)=>e+t,0),i=e.yellow_seconds??e.cycle?.yellow_seconds_per_phase??3,a=r,o={},s={};for(let e of I)o[e]=Math.max(0,a-n[e]-i),s[e]=Math.max(0,a-n[e]);let c=I.reduce((t,n)=>e.counts[n]>(e.counts[t]||0)?n:t,I[0]),l=e.total_vehicle_count===0?e.source===`simulated`?`No vehicles were entered, so each approach received an equal ${n.North}-second green time (${o.North}s red, ${s.North}s red+yellow wait time).`:`No vehicles were detected in any direction, so each approach received an equal ${n.North}-second green time (${o.North}s red, ${s.North}s red+yellow wait time).`:`${c} received ${n[c]}s green (${o[c]}s red, ${s[c]}s total red+yellow wait, ${Math.round(n[c]/r*100)}% of ${a}s cycle) because it had the highest detected traffic volume (${e.counts[c]} vehicles).`;return{...e,green_times:n,red_times:o,red_yellow_times:s,yellow_seconds:i,explanation:l,cycle:{...e.cycle,total_green_seconds:r,yellow_seconds_per_phase:i,all_red_seconds_per_phase:0,estimated_full_cycle_seconds:a},safety_note:`Configurable plan (${a}s cycle budget). Timings require validation by traffic authorities.`}}function ae({report:e,onUpdateReport:t}){let n=e?.cycle?.total_green_seconds??120,[r,i]=(0,s.useState)(n),[a,o]=(0,s.useState)(!1),c=(0,s.useRef)(null);(0,s.useEffect)(()=>{i(e?.cycle?.total_green_seconds??120)},[e?.cycle?.total_green_seconds]);let l=n=>{let r=Math.max(40,Math.min(600,Number(n)||120));i(r),e&&(t($(e,r)),e.report_id&&(c.current&&clearTimeout(c.current),c.current=setTimeout(async()=>{try{o(!0),t(await B(`/api/reports/${e.report_id}/cycle`,{method:`PUT`,headers:{"Content-Type":`application/json`},body:JSON.stringify({green_budget:r})}))}catch(e){console.warn(`Could not sync cycle update with server:`,e)}finally{o(!1)}},350)))};return(0,P.jsxs)(`div`,{className:`cycle-adjuster`,children:[(0,P.jsxs)(`div`,{className:`adjuster-header`,children:[(0,P.jsxs)(`div`,{className:`adjuster-title`,children:[(0,P.jsx)(O,{size:15}),(0,P.jsx)(`span`,{children:`Manual Cycle Timing Budget`}),a&&(0,P.jsx)(`small`,{style:{marginLeft:6,opacity:.6},children:`(Saving…)`})]}),(0,P.jsx)(`div`,{className:`adjuster-presets`,children:Z.map(e=>(0,P.jsxs)(`button`,{type:`button`,className:`preset-chip ${r===e?`active`:``}`,onClick:()=>l(e),children:[e,`s`]},e))})]}),(0,P.jsxs)(`div`,{className:`adjuster-inputs`,children:[(0,P.jsxs)(`div`,{className:`adjuster-controls`,children:[(0,P.jsx)(`button`,{type:`button`,onClick:()=>l(r-10),"aria-label":`Decrease green budget`,children:`−`}),(0,P.jsx)(`input`,{type:`number`,min:`40`,max:`600`,step:`5`,value:r,onChange:e=>l(e.target.value),"aria-label":`Green budget seconds`}),(0,P.jsx)(`button`,{type:`button`,onClick:()=>l(r+10),"aria-label":`Increase green budget`,children:`+`})]}),(0,P.jsxs)(`div`,{className:`adjuster-slider-wrap`,children:[(0,P.jsx)(`small`,{children:`40s`}),(0,P.jsx)(`input`,{type:`range`,min:`40`,max:`300`,step:`5`,value:r,onChange:e=>l(Number(e.target.value)),className:`adjuster-slider`,"aria-label":`Green budget slider`}),(0,P.jsx)(`small`,{children:`300s`})]})]})]})}function oe({report:e,onUpdateReport:t}){if(!e)return(0,P.jsxs)(`section`,{className:`section-block results-empty`,id:`results`,children:[(0,P.jsx)(`div`,{className:`empty-chart`,children:(0,P.jsx)(h,{size:21})}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`h3`,{children:`Your signal plan will appear here`}),(0,P.jsx)(`p`,{children:`Analyse an upload or run a simulation to generate a direction-by-direction recommendation.`})]}),(0,P.jsxs)(`span`,{className:`empty-indicator`,children:[(0,P.jsx)(`span`,{}),`AWAITING ANALYSIS`]})]});let n=e.yellow_seconds??e.cycle?.yellow_seconds_per_phase??3,r=e.cycle?.estimated_full_cycle_seconds??e.cycle?.total_green_seconds??120,i=I.map(t=>({direction:t,vehicles:e.counts[t],green:e.green_times[t],red:e.red_times?.[t]??Math.max(0,r-e.green_times[t]-n)}));return(0,P.jsxs)(`section`,{className:`section-block results-section`,id:`results`,children:[(0,P.jsxs)(`div`,{className:`section-heading result-heading`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsxs)(`div`,{className:`eyebrow`,children:[(0,P.jsx)(`span`,{className:`eyebrow-line`}),`ANALYSIS REPORT `,(0,P.jsx)(`span`,{className:`report-tag`,children:e.source===`simulated`?`SIMULATION`:`LOCAL DETECTION`})]}),(0,P.jsxs)(`h2`,{children:[`Signal plan `,(0,P.jsx)(`span`,{className:`result-junction`,children:e.junction_name})]}),(0,P.jsxs)(`p`,{className:`section-subtitle`,children:[(0,P.jsx)(v,{size:14}),` Analysed `,H(e.analysed_at)]})]}),(0,P.jsxs)(`button`,{className:`button button-outline`,onClick:()=>U(e),children:[(0,P.jsx)(ee,{size:15}),`Download signal plan`]})]}),(0,P.jsxs)(`div`,{className:`result-grid`,children:[(0,P.jsxs)(`div`,{className:`result-main`,children:[(0,P.jsxs)(`div`,{className:`result-card`,children:[(0,P.jsxs)(`div`,{className:`result-card-heading`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`h3`,{children:`Traffic density & signal timings`}),(0,P.jsx)(`p`,{children:`Vehicle volume compared with green and red light seconds`})]}),(0,P.jsxs)(`div`,{className:`chart-legend`,children:[(0,P.jsxs)(`span`,{children:[(0,P.jsx)(`i`,{className:`legend-vehicles`}),`Vehicles`]}),(0,P.jsxs)(`span`,{children:[(0,P.jsx)(`i`,{className:`legend-green`}),`Green seconds`]}),(0,P.jsxs)(`span`,{children:[(0,P.jsx)(`i`,{className:`legend-red`}),`Red seconds`]})]})]}),(0,P.jsx)(`div`,{className:`chart-area`,children:(0,P.jsx)(s.Suspense,{fallback:(0,P.jsxs)(`div`,{className:`chart-loading`,children:[(0,P.jsx)(w,{className:`spin`,size:17}),`Loading chart…`]}),children:(0,P.jsx)(ne,{data:i,colors:L})})}),(0,P.jsx)(`div`,{className:`result-counts`,children:I.map(t=>{let i=e.green_times[t],a=e.red_times?.[t]??Math.max(0,r-i-n),o=e.red_yellow_times?.[t]??Math.max(0,r-i);return(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{style:{background:L[t]}}),(0,P.jsx)(`b`,{children:t}),(0,P.jsx)(`strong`,{children:e.counts[t]}),(0,P.jsx)(`small`,{children:`vehicles`}),(0,P.jsxs)(`div`,{style:{display:`flex`,gap:`6px`,alignItems:`baseline`,marginTop:`3px`},children:[(0,P.jsxs)(`em`,{style:{color:`var(--go)`,fontWeight:`bold`},children:[`G: `,i,`s`]}),(0,P.jsxs)(`em`,{style:{color:`var(--stop)`,fontWeight:`bold`},children:[`R: `,a,`s`]})]}),(0,P.jsxs)(`small`,{style:{fontSize:`10px`,color:`var(--ink-soft)`},children:[`R+Y: `,o,`s`]})]},t)})})]}),(0,P.jsxs)(`div`,{className:`result-card cycle-card`,children:[(0,P.jsxs)(`div`,{className:`result-card-heading`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`h3`,{children:`Cycle timing summary`}),(0,P.jsx)(`p`,{children:`Demonstration timing allocation across phases`})]}),(0,P.jsxs)(`span`,{className:`cycle-total`,children:[r,(0,P.jsx)(`small`,{children:`s cycle`})]})]}),(0,P.jsx)(ae,{report:e,onUpdateReport:t}),(0,P.jsxs)(`div`,{className:`cycle-stats`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{className:`cycle-dot blue-dot`}),(0,P.jsx)(`small`,{children:`Total cycle`}),(0,P.jsxs)(`b`,{children:[r,(0,P.jsx)(`i`,{children:`sec`})]})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{className:`cycle-dot green-dot`}),(0,P.jsx)(`small`,{children:`Green budget`}),(0,P.jsxs)(`b`,{children:[e.cycle.total_green_seconds,(0,P.jsx)(`i`,{children:`sec`})]})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{className:`cycle-dot yellow-dot`}),(0,P.jsx)(`small`,{children:`Yellow / phase`}),(0,P.jsxs)(`b`,{children:[e.cycle.yellow_seconds_per_phase,(0,P.jsx)(`i`,{children:`sec`})]})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`span`,{className:`cycle-dot red-dot`}),(0,P.jsx)(`small`,{children:`Avg Red+Yellow wait`}),(0,P.jsxs)(`b`,{children:[r-Math.round(e.cycle.total_green_seconds/4),(0,P.jsx)(`i`,{children:`sec`})]})]})]}),(0,P.jsxs)(`p`,{className:`cycle-caveat`,children:[(0,P.jsx)(C,{size:14}),`Full cycle length is exactly `,r,`s. When an approach has green, remaining `,r-Math.round(e.cycle.total_green_seconds/4),`s avg serves other directions (red + yellow clearance).`]})]})]}),(0,P.jsxs)(`aside`,{className:`result-side`,children:[(0,P.jsxs)(`div`,{className:`result-card media-card`,children:[(0,P.jsx)(`div`,{className:`result-card-heading`,children:(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`h3`,{children:`Detection preview`}),(0,P.jsx)(`p`,{children:`Original input and locally annotated frame`})]})}),e.source==="multi_video"||(e.annotated_files&&Object.keys(e.annotated_files).length>0)?(0,P.jsx)("div",{className:"cctv-quad-grid",children:I.map(dir=>{let fn=e.annotated_files?.[dir];let vp=e.original_files?.[dir];let m=e.directional_metrics?.[dir];let g=e.green_times?.[dir]??30;return (0,P.jsxs)("div",{className:"cctv-cam-card",style:{"--direction":L[dir]},onMouseEnter:ev=>{let v=ev.currentTarget.querySelector("video");v&&v.play().catch(()=>{})},onMouseLeave:ev=>{let v=ev.currentTarget.querySelector("video");if(v){v.pause();v.currentTime=0}},children:[(0,P.jsxs)("div",{className:"cctv-cam-header",children:[(0,P.jsxs)("span",{className:"cctv-cam-title",children:[(0,P.jsx)(W,{direction:dir,size:13}),dir+" Approach"]}),(0,P.jsxs)("span",{className:"cctv-cam-badge",children:[e.counts[dir]+" Demands · "+g+"s Green"]})]}),(0,P.jsxs)("div",{className:"cctv-media-wrap",children:[fn?(0,P.jsx)("img",{className:"cctv-cam-img",src:V("/uploads/"+fn),alt:dir+" approach tracking preview"}):(0,P.jsx)("div",{className:"cctv-cam-empty",children:(0,P.jsx)("span",{children:"No video supplied for "+dir+" (Baseline floor applied)"})}),vp&&(0,P.jsxs)(P.Fragment,{children:[(0,P.jsx)("video",{className:"cctv-cam-video",src:V(vp),loop:true,muted:true,playsInline:true,preload:"metadata"}),(0,P.jsxs)("div",{className:"cctv-cam-play-pill",children:[(0,P.jsx)("span",{children:"▶"})," LIVE CLIP"]})]})]}),m&&(0,P.jsxs)("div",{className:"cctv-cam-footer",children:[(0,P.jsxs)("span",{children:["Approach: ",(0,P.jsx)("b",{children:m.unique_vehicles})]}),(0,P.jsxs)("span",{children:["Queue: ",(0,P.jsx)("b",{children:m.peak_queue})]}),(0,P.jsxs)("span",{children:["Flow: ",(0,P.jsx)("b",{children:m.flow_rate_per_min+"/m"})]})]})]},dir);})}) : (0,P.jsxs)(P.Fragment,{children:[e.original_url&&(0,P.jsxs)("div",{className:"media-preview-block",children:[(0,P.jsx)("span",{className:"media-label",children:"ORIGINAL UPLOAD"}),e.source==="video"?(0,P.jsx)("video",{src:V(e.original_url),controls:!0}):(0,P.jsx)("img",{src:V(e.original_url),alt:"Original junction upload"})]}),e.annotated_url?(0,P.jsxs)("div",{className:"media-preview-block",children:[(0,P.jsx)("span",{className:"media-label",children:"YOLOV8 DETECTIONS"}),(0,P.jsx)("img",{src:V(e.annotated_url),alt:"Locally annotated vehicle detections"})]}):(0,P.jsxs)("div",{className:"no-media",children:[(0,P.jsx)(b,{size:22}),(0,P.jsx)("span",{children:"Simulation contains no source image."})]})]}),e.analysis_note&&(0,P.jsxs)(`p`,{className:`media-note ${e.total_vehicle_count===0&&e.source!==`simulated`?`media-note-warning`:``}`,children:[(0,P.jsx)(C,{size:13}),e.analysis_note]}),e.source!==`simulated`&&(0,P.jsxs)(`div`,{className:`detection-footer`,children:[(0,P.jsxs)(`span`,{children:[(0,P.jsx)(m,{size:14}),e.total_vehicle_count,` vehicles detected`]}),e.detections?.length>0&&(0,P.jsxs)(`span`,{children:[`Mean confidence `,Math.round(e.detections.reduce((e,t)=>e+t.confidence,0)/e.detections.length*100),`%`]})]})]}),(0,P.jsxs)(`div`,{className:`why-card`,children:[(0,P.jsx)(`span`,{className:`why-icon`,children:(0,P.jsx)(k,{size:15})}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`small`,{children:`WHY THIS PLAN?`}),(0,P.jsx)(`p`,{children:e.explanation})]})]})]})]})]})}function se(){return(0,P.jsxs)(`section`,{className:`safety-section`,id:`safety`,children:[(0,P.jsxs)(`div`,{className:`safety-head`,children:[(0,P.jsx)(`span`,{children:(0,P.jsx)(D,{size:17})}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`div`,{className:`eyebrow`,children:`SAFETY & LIMITATIONS`}),(0,P.jsx)(`h2`,{children:`Built for demonstrations, not deployment.`})]})]}),(0,P.jsxs)(`div`,{className:`safety-grid`,children:[(0,P.jsxs)(`div`,{children:[(0,P.jsx)(j,{size:16}),(0,P.jsxs)(`p`,{children:[`This is a prototype and `,(0,P.jsx)(`strong`,{children:`does not directly control real traffic lights.`})]})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(_,{size:16}),(0,P.jsx)(`p`,{children:`Detection can be inaccurate in poor weather, darkness, occlusion, or crowded scenes.`})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(D,{size:16}),(0,P.jsx)(`p`,{children:`Real deployment needs traffic-engineering approval, pedestrian phases, emergency priority, hardware fail-safes, and extensive testing.`})]}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(k,{size:16}),(0,P.jsxs)(`p`,{children:[(0,P.jsx)(`strong`,{children:`Future upgrade:`}),` track vehicles across video frames and configure road zones in the interface.`]})]})]}),(0,P.jsxs)(`div`,{className:`safety-footer`,children:[(0,P.jsx)(C,{size:14}),(0,P.jsx)(`span`,{children:`15–60 seconds per direction · 120-second total green budget · 3-second yellow + 2-second all-red per phase.`}),(0,P.jsx)(`span`,{children:`Validate all timings with traffic authorities.`})]})]})}function ce(){let[e,t]=(0,s.useState)(null),[n,r]=(0,s.useState)(``),[i,a]=(0,s.useState)(120),[o,c]=(0,s.useState)(null),[l,u]=(0,s.useState)(`dark`),[activeNav,setActiveNav]=(0,s.useState)(`dashboard`);(0,s.useEffect)(()=>{let handleScroll=()=>{let navSections=[{id:`dashboard`,key:`dashboard`},{id:`analysis`,key:`analysis`},{id:`results`,key:`analysis`},{id:`safety`,key:`safety`}];let scrollY=window.scrollY,windowHeight=window.innerHeight,documentHeight=document.documentElement.scrollHeight;if(scrollY+windowHeight>=documentHeight-60){setActiveNav(`safety`);return;}let triggerY=140,current=`dashboard`;for(let sec of navSections){let el=document.getElementById(sec.id);if(el&&el.getBoundingClientRect().top<=triggerY){current=sec.key;}}setActiveNav(current);};let ticking=false;let onScroll=()=>{if(!ticking){window.requestAnimationFrame(()=>{handleScroll();ticking=false;});ticking=true;}};window.addEventListener(`scroll`,onScroll,{passive:true});window.addEventListener(`hashchange`,handleScroll);handleScroll();return()=>{window.removeEventListener(`scroll`,onScroll);window.removeEventListener(`hashchange`,handleScroll);};},[]);(0,s.useEffect)(()=>{let e=localStorage.getItem(`urban-flow-theme`);e&&u(e)},[]);(0,s.useEffect)(()=>{document.documentElement.dataset.theme=l,localStorage.setItem(`urban-flow-theme`,l)},[l]);(0,s.useEffect)(()=>{let e=!0,t=()=>{B(`/api/health`).then(t=>{e&&c({apiAvailable:!0,computerVisionReady:t.computer_vision_ready,modelAvailable:t.model_available,missingDependencies:Array.isArray(t.missing_dependencies)?t.missing_dependencies:[]})}).catch(()=>{e&&c({apiAvailable:!1})})};t();let n=window.setInterval(t,5e3);return()=>{e=!1,window.clearInterval(n)}},[]);return(0,P.jsxs)(`div`,{id:`top`,className:`app-shell`,"data-theme":l,children:[(0,P.jsx)(G,{health:o,theme:l,onToggleTheme:()=>u(e=>e===`dark`?`light`:`dark`),activeNav:activeNav,onNavClick:setActiveNav}),o?.apiAvailable===!1&&(0,P.jsxs)(`div`,{className:`setup-notice`,role:`status`,children:[(0,P.jsx)(C,{size:17}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`strong`,{children:`Backend is not running`}),(0,P.jsxs)(`p`,{children:[`Open PowerShell in the project folder and run `,(0,P.jsx)(`code`,{children:`.\start-local.ps1`}),`. This starts the API and website.`]})]}),(0,P.jsxs)(`button`,{type:`button`,onClick:()=>window.location.reload(),"aria-label":`Retry backend connection`,children:[(0,P.jsx)(E,{size:15}),`Retry`]})]}),o?.apiAvailable&&(!o.computerVisionReady||!o.modelAvailable)&&(0,P.jsxs)(`div`,{className:`setup-notice setup-notice-warning`,role:`status`,children:[(0,P.jsx)(C,{size:17}),(0,P.jsxs)(`div`,{children:[(0,P.jsx)(`strong`,{children:o.computerVisionReady?`Local YOLO model is missing`:`Image/video analysis needs setup`}),(0,P.jsx)(`p`,{children:o.computerVisionReady?`Download yolov8n.pt into backend\, then restart the backend. Simulated counts are ready now.`:`Missing packages: ${o.missingDependencies.join(`, `)||`OpenCV and Ultralytics`}. Run .\backend\setup.ps1, then restart the backend.`})]})]}),(0,P.jsxs)(`main`,{children:[(0,P.jsx)(J,{report:e,setJunctionName:r}),(0,P.jsx)(re,{onReport:e=>{t(e);setActiveNav(`analysis`);e?.cycle?.total_green_seconds&&a(e.cycle.total_green_seconds);setTimeout(()=>{let e=document.getElementById(`results`);e&&e.scrollIntoView({behavior:`smooth`,block:`start`})},120);},junctionName:n,greenBudget:i,onBudgetChange:n=>{a(n);e&&(t($(e,n)),e.report_id&&B(`/api/reports/${e.report_id}/cycle`,{method:`PUT`,headers:{"Content-Type":`application/json`},body:JSON.stringify({green_budget:n})}).then(t).catch(()=>{}))}}),(0,P.jsx)(oe,{report:e,onUpdateReport:t}),(0,P.jsx)(se,{})]}),(0,P.jsxs)(`footer`,{className:`footer`,children:[(0,P.jsx)(`a`,{className:`brand footer-brand`,href:`#top`,"aria-label":`UrbanFlow home`,children:(0,P.jsx)(`img`,{src:l===`light`?`/urban-flow-light.png`:`/urban-flow-dark.png`,alt:`UrbanFlow`})}),(0,P.jsx)(`span`,{children:`Local computer vision · OpenCV + YOLOv8 · No cloud AI`}),(0,P.jsxs)(`a`,{href:`#safety`,children:[`Safety & limitations `,(0,P.jsx)(p,{size:13})]}),(0,P.jsx)(`div`,{className:`footer-copyright`,style:{width:`100%`,textAlign:`center`,paddingTop:`12px`,borderTop:`1px dashed var(--rule)`,color:`var(--ink-soft)`,opacity:.85,fontSize:`11px`},children:`Copyright © 2026 Harsh Aggarwal. All rights reserved. Intellectual Property of Harsh Aggarwal.`})]})]})}var le=ce;export{le as component};