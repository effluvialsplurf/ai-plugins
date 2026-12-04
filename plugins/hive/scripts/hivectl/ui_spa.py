"""Zero-dependency single-file HTML/CSS/JS SPA for `hivectl ui` (v4 declarative modern layout)."""
from __future__ import annotations

SPA_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hive UI</title>
<style>
:root{
  --bg:#0b0f17;--surface:#111722;--surface2:#171f2e;--border:#242f42;--border-soft:#1b2434;
  --fg:#e7edf6;--muted:#8a99ad;--primary:#58a6ff;--primary-fg:#0b0f17;
  --success:#3fb950;--warning:#e3a029;--error:#f85149;--accent:#1f2a3d;
  --purple:#bc8cff;--teal:#39c5cf;--pink:#f778ba;
  --c1:#58a6ff;--c2:#3fb950;--c3:#e3a029;--c4:#bc8cff;--c5:#39c5cf;
  --shadow:0 1px 2px rgba(0,0,0,.28),0 4px 14px rgba(0,0,0,.16);
  --mono:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
[data-theme="light"]{
  --bg:#f4f6fa;--surface:#ffffff;--surface2:#f0f3f8;--border:#d5dce6;--border-soft:#e6ebf2;
  --fg:#17202e;--muted:#5b6778;--primary:#0969da;--primary-fg:#ffffff;
  --success:#1a7f37;--warning:#9a6700;--error:#cf222e;--accent:#e8eef6;
  --purple:#8250df;--teal:#0e7c86;--pink:#bf3989;
  --c1:#0969da;--c2:#1a7f37;--c3:#9a6700;--c4:#8250df;--c5:#0e7c86;
  --shadow:0 1px 2px rgba(15,23,42,.05),0 2px 8px rgba(15,23,42,.03);
}
*{box-sizing:border-box}
html{color-scheme:dark}
[data-theme="light"]{color-scheme:light}
body{margin:0;background:var(--bg);color:var(--fg);font:13px/1.48 var(--sans);min-height:100vh;display:flex;flex-direction:column;-webkit-font-smoothing:antialiased}
button,select,input{font:inherit;color:inherit}
button{cursor:pointer}
*{scrollbar-width:thin;scrollbar-color:var(--border) transparent}
.mono{font-family:var(--mono)}
.muted{color:var(--muted)}
.num{font-variant-numeric:tabular-nums}
.truncate{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.nowrap{white-space:nowrap;flex-shrink:0}
.clamp2{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;white-space:pre-wrap;word-break:break-word}
.clamp3{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;white-space:pre-wrap;word-break:break-word}

@keyframes hive-pulse{
  0%{box-shadow:0 0 0 0 color-mix(in srgb,var(--success) 55%,transparent)}
  70%{box-shadow:0 0 0 6px transparent}
  100%{box-shadow:0 0 0 0 transparent}
}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

header{position:sticky;top:0;z-index:25;background:color-mix(in srgb,var(--surface) 90%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--border);padding:9px 18px}
.bar{max-width:1460px;margin:0 auto;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.row-nowrap{display:flex;align-items:center;gap:8px;flex-wrap:nowrap;min-width:0}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;flex-shrink:0}
.dot-live{background:var(--success);animation:hive-pulse 2s infinite}
.dot-idle{background:var(--primary)}
.dot-warn{background:var(--warning)}
.dot-muted{background:var(--muted)}
.brand{font-weight:750;font-size:15px;letter-spacing:-0.02em}

.pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid var(--border);background:var(--surface2);color:var(--muted);white-space:nowrap;flex-shrink:0;line-height:1.35}
.pill-success{color:var(--success);border-color:color-mix(in srgb,var(--success) 38%,transparent);background:color-mix(in srgb,var(--success) 13%,transparent)}
.pill-primary{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 38%,transparent);background:color-mix(in srgb,var(--primary) 13%,transparent)}
.pill-warning{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 42%,transparent);background:color-mix(in srgb,var(--warning) 13%,transparent)}
.pill-error{color:var(--error);border-color:color-mix(in srgb,var(--error) 42%,transparent);background:color-mix(in srgb,var(--error) 13%,transparent)}
.role-manager{color:var(--purple);border-color:color-mix(in srgb,var(--purple) 40%,transparent);background:color-mix(in srgb,var(--purple) 14%,transparent)}
.role-builder{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 38%,transparent);background:color-mix(in srgb,var(--primary) 12%,transparent)}
.role-reviewer{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 40%,transparent);background:color-mix(in srgb,var(--warning) 12%,transparent)}
.role-planner{color:var(--teal);border-color:color-mix(in srgb,var(--teal) 40%,transparent);background:color-mix(in srgb,var(--teal) 12%,transparent)}
.role-explorer{color:var(--success);border-color:color-mix(in srgb,var(--success) 38%,transparent);background:color-mix(in srgb,var(--success) 12%,transparent)}
.sev-blocker{color:var(--error);border-color:color-mix(in srgb,var(--error) 45%,transparent);background:color-mix(in srgb,var(--error) 14%,transparent)}
.sev-warn{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 45%,transparent);background:color-mix(in srgb,var(--warning) 14%,transparent)}
.sev-note{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 45%,transparent);background:color-mix(in srgb,var(--primary) 14%,transparent)}

.btn{background:var(--surface2);border:1px solid var(--border);color:var(--fg);padding:5px 10px;border-radius:7px;font-size:12px;display:inline-flex;align-items:center;gap:5px;transition:background-color .14s ease,border-color .14s ease,color .14s ease,opacity .14s ease;white-space:nowrap}
.btn:hover:not(:disabled){background:var(--accent);border-color:color-mix(in srgb,var(--primary) 40%,var(--border))}
.btn:disabled{opacity:.42;cursor:not-allowed}
.btn-primary{background:var(--primary);color:var(--primary-fg);border-color:var(--primary);font-weight:600}
.btn-primary:hover:not(:disabled){filter:brightness(1.08);background:var(--primary);border-color:var(--primary)}
.btn-danger{color:var(--error);border-color:color-mix(in srgb,var(--error) 45%,transparent);background:color-mix(in srgb,var(--error) 10%,transparent)}
.btn-danger:hover:not(:disabled){background:color-mix(in srgb,var(--error) 20%,transparent)}
.btn-ghost{background:transparent;border-color:transparent;color:var(--muted)}
.btn-ghost:hover:not(:disabled){background:var(--accent);color:var(--fg);border-color:transparent}
.btn-sm{padding:3px 8px;font-size:11px;border-radius:6px}
.btn-xs{padding:2px 6px;font-size:10.5px;border-radius:5px}

select,input[type=text]{background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:5px 9px;font-size:12px;transition:border-color .14s ease,box-shadow .14s ease}
select:focus,input[type=text]:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 2px color-mix(in srgb,var(--primary) 20%,transparent)}

.subbar{position:sticky;top:49px;z-index:20;background:color-mix(in srgb,var(--surface2) 92%,transparent);backdrop-filter:blur(8px);border-bottom:1px solid var(--border);padding:0 18px}
.tabs{max-width:1460px;margin:0 auto;display:flex;align-items:center;justify-content:space-between;gap:10px;overflow-x:auto}
.tab-list{display:flex;gap:2px}
.tab{background:none;border:0;border-bottom:2px solid transparent;padding:10px 14px;font-size:12.5px;font-weight:500;color:var(--muted);white-space:nowrap;transition:color .14s ease,border-color .14s ease}
.tab:hover{color:var(--fg)}
.tab.active{color:var(--fg);border-bottom-color:var(--primary);font-weight:600}

main{max-width:1460px;width:100%;margin:0 auto;padding:16px 18px 28px;flex:1}
.banner{padding:10px 14px;border-radius:9px;margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;flex-wrap:wrap}

.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;display:flex;flex-direction:column;min-width:0;min-height:0;box-shadow:var(--shadow);transition:border-color .15s ease,box-shadow .15s ease}
.card-hdr{padding:10px 14px;border-bottom:1px solid var(--border-soft);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;flex-shrink:0}
.card-title{font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:0}
.card-body{padding:12px 14px;flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
.fill-col{display:flex;flex-direction:column;gap:10px;flex:1;min-width:0;min-height:0}
.scroll-fill{flex:1;min-height:0;overflow:auto;padding:0 2px 4px 0}

.kpi-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;width:100%}
@media(max-width:1080px){.kpi-grid{grid-template-columns:repeat(auto-fit,minmax(175px,1fr))}}
.kpi{background:var(--bg);border:1px solid var(--border-soft);border-radius:8px;padding:10px 13px;display:flex;flex-direction:column;justify-content:space-between;gap:4px;min-width:0}
.kpi-lbl{font-size:11px;font-weight:600;color:var(--muted);letter-spacing:.02em}
.kpi-val{font-size:21px;font-weight:750;letter-spacing:-0.02em;line-height:1.2}
.kpi-sub{font-size:11.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

/* Widget Grid: cards stretch to row height and fill 100% of their container */
.wgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;align-items:stretch}
.wgrid > .card{height:100%}
.wgrid > .card[data-wcard="roster"],
.wgrid > .card[data-wcard="costs"],
.wgrid > .card[data-wcard="agent_focus"],
.wgrid > .card[data-wcard="board"],
.wgrid > .card[data-wcard="swarms"]{max-height:480px}
.wgrid > .card[data-wcard="board-main"],
.wgrid > .card[data-wcard="board-edges"]{max-height:680px}
.wgrid > .card[data-wcard="storage-costs"],
.wgrid > .card[data-wcard="storage-usage"]{max-height:460px}
.span-1{grid-column:span 1}.span-2{grid-column:span 2}.span-3{grid-column:span 3}
@media(max-width:1050px){.wgrid{grid-template-columns:1fr}.span-1,.span-2,.span-3{grid-column:span 1}}
.w-drag{opacity:.45;outline:2px dashed var(--primary)}
.w-over{outline:2px solid var(--primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--primary) 18%,transparent)}
.drag-hdr{cursor:move;background:var(--surface2);border-radius:9px 9px 0 0}

.tbl-wrap{flex:1;min-height:0;overflow:auto;border:1px solid var(--border-soft);border-radius:8px;background:var(--bg)}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--border-soft);white-space:nowrap}
thead th{position:sticky;top:0;z-index:2;background:var(--surface2);color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.03em;user-select:none}
th.sort{cursor:pointer}th.sort:hover{color:var(--fg)}
td.r,th.r{text-align:right}
tbody tr:last-child td{border-bottom:0}
tbody tr.clickable{cursor:pointer;transition:background-color .1s ease}
tbody tr.clickable:hover{background:color-mix(in srgb,var(--accent) 70%,transparent)}
tbody tr.sel{background:color-mix(in srgb,var(--primary) 13%,transparent)}

.split{display:grid;grid-template-columns:300px minmax(0,1fr);gap:14px;align-items:start}
.split > aside.card{position:sticky;top:106px;max-height:calc(100vh - 124px)}
@media(max-width:960px){.split{grid-template-columns:1fr}.split > aside.card{position:static;max-height:420px}}
.compare-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:stretch}
@media(max-width:1100px){.compare-grid{grid-template-columns:1fr}}

.agent-btn{width:100%;text-align:left;background:transparent;border:1px solid transparent;border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;gap:4px;transition:background-color .12s ease,border-color .12s ease}
.agent-btn:hover{background:var(--accent)}
.agent-btn.sel{background:color-mix(in srgb,var(--primary) 12%,transparent);border-color:color-mix(in srgb,var(--primary) 48%,transparent)}
.team-child{margin-left:12px;padding-left:8px;border-left:2px solid var(--border)}
.team-hdr{font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);padding:6px 4px 2px;display:flex;align-items:center;justify-content:space-between}

.stream{display:flex;flex-direction:column;gap:7px;flex:1;min-height:140px;overflow:auto;padding-right:3px}
.ev{background:var(--bg);border:1px solid var(--border-soft);border-radius:8px;padding:8px 10px;font-size:12px;transition:border-color .12s ease}
.ev:hover{border-color:var(--border)}
.ev-hdr{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;flex-wrap:nowrap;min-width:0}
.ev-body{white-space:pre-wrap;word-break:break-word;line-height:1.48}
.ev-details{margin-top:4px}
.ev-details summary{cursor:pointer;font-size:11px;color:var(--primary);user-select:none;list-style:none}
.ev-details summary::-webkit-details-marker{display:none}
.ev-details[open] summary{margin-bottom:5px}

.lanes{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:10px;align-items:stretch}
.lane{background:var(--bg);border:1px solid var(--border-soft);border-radius:9px;padding:11px;display:flex;flex-direction:column;gap:7px;min-width:0;transition:border-color .14s ease}
.lane:hover{border-color:color-mix(in srgb,var(--primary) 45%,var(--border))}
.lane-working{border-color:color-mix(in srgb,var(--success) 40%,var(--border))}
.lane-stopped{border-color:color-mix(in srgb,var(--warning) 45%,var(--border))}
.lane-body{flex:1;display:flex;flex-direction:column;gap:5px;min-height:0}
.lane-foot{padding-top:6px;border-top:1px solid var(--border-soft);display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11px}

.bar-row{display:flex;flex-direction:column;gap:4px;padding:5px 7px;border-radius:7px;cursor:pointer;transition:background-color .12s ease}
.bar-row:hover{background:var(--accent)}
.bar-track{height:7px;background:var(--bg);border:1px solid var(--border-soft);border-radius:999px;overflow:hidden}
.bar-fill{height:100%;border-radius:999px;transition:width .26s ease}

.kv-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:9px}
.kv{background:var(--bg);border:1px solid var(--border-soft);border-radius:8px;padding:8px 11px;display:flex;flex-direction:column;gap:3px;min-width:0}
.kv-k{font-size:11px;color:var(--muted);display:flex;align-items:center;justify-content:space-between;gap:6px}
.kv-v{font-size:12px;font-weight:600;word-break:break-all}

.modal-bg{position:fixed;inset:0;background:rgba(0,0,0,.62);backdrop-filter:blur(3px);z-index:50;display:flex;align-items:center;justify-content:center;padding:16px}
.modal{background:var(--surface);border:1px solid var(--border);border-radius:12px;max-width:460px;width:100%;padding:20px;box-shadow:0 20px 50px rgba(0,0,0,.5)}
.empty{flex:1;display:flex;align-items:center;justify-content:center;padding:28px 16px;text-align:center;color:var(--muted);font-size:12px;min-height:90px}
.space-y{display:flex;flex-direction:column;gap:12px;min-width:0}

.diff-box{background:var(--bg);border:1px solid var(--border-soft);border-radius:8px;overflow:auto;max-height:560px;font-family:var(--mono);font-size:12px;line-height:1.48}
.diff-line{padding:0 10px;white-space:pre;min-width:max-content;border-left:3px solid transparent}
.diff-add{background:color-mix(in srgb,var(--success) 13%,transparent);color:var(--success);border-left-color:var(--success)}
.diff-del{background:color-mix(in srgb,var(--error) 13%,transparent);color:var(--error);border-left-color:var(--error)}
.diff-hunk{background:color-mix(in srgb,var(--primary) 11%,transparent);color:var(--primary);font-weight:600}
.diff-hdr{background:var(--surface2);color:var(--fg);font-weight:700;padding-top:3px;padding-bottom:3px}
.flag-blocker{border-left:3px solid var(--error)}
.flag-warn{border-left:3px solid var(--warning)}
.flag-note{border-left:3px solid var(--primary)}

.toast{position:fixed;right:18px;bottom:18px;z-index:60;background:var(--surface);border:1px solid var(--primary);color:var(--fg);padding:8px 14px;border-radius:8px;font-size:12px;font-weight:600;box-shadow:0 8px 24px rgba(0,0,0,.35);opacity:0;transform:translateY(8px);pointer-events:none;transition:opacity .18s ease,transform .18s ease}
.toast.show{opacity:1;transform:translateY(0)}
.kbd{font-family:var(--mono);font-size:10px;padding:1px 5px;border-radius:4px;border:1px solid var(--border);background:var(--surface2);color:var(--muted)}
</style>
</head>
<body>
<header>
  <div class="bar">
    <div class="row-nowrap">
      <span id="live-dot" class="dot dot-live"></span>
      <span class="brand">Hive</span>
      <span id="hdr-ver" class="pill mono"></span>
      <span id="hdr-title" class="muted truncate" style="max-width:300px"></span>
      <span id="hdr-hygiene" class="pill"></span>
    </div>
    <div class="row">
      <label class="row-nowrap" style="gap:6px">
        <span class="muted">Swarm:</span>
        <select id="swarm-sel" aria-label="Select swarm"></select>
      </label>
      <label class="btn btn-sm" style="user-select:none">
        <input id="chk-killed" type="checkbox"> Show killed
      </label>
      <button id="btn-poll" class="btn btn-sm" title="Pause/resume live polling (p)">Pause</button>
      <button id="btn-theme" class="btn btn-sm" title="Toggle light/dark theme">Theme</button>
    </div>
  </div>
</header>

<div class="subbar">
  <div class="tabs">
    <div class="tab-list" id="main-tabs">
      <button class="tab" data-tab="overview">Overview (Widgets)</button>
      <button class="tab" data-tab="agents">Agents &amp; Output</button>
      <button class="tab" data-tab="board">Board &amp; Comms</button>
      <button class="tab" data-tab="storage">Costs &amp; Storage</button>
      <button class="tab" data-tab="review">Review</button>
    </div>
    <div id="tab-meta" class="row-nowrap muted mono" style="font-size:11px"></div>
  </div>
</div>

<main id="root"></main>
<div id="modal-root"></div>
<div id="toast" class="toast" role="status" aria-live="polite"></div>

<script>
const token = new URLSearchParams(location.search).get("token") || "";
const LAYOUT_KEY = "hive_ui_layout_v3";
const THEME_KEY = "hive_ui_theme_v3";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtTok = n => { n = Number(n||0); return n >= 1e6 ? (n/1e6).toFixed(2)+"M" : n >= 1e3 ? (n/1e3).toFixed(1)+"k" : String(n); };
const fmtUsd = n => { n = Number(n||0); return n === 0 ? "$0.00" : n >= 0.01 ? "$"+n.toFixed(2) : "$"+n.toFixed(4); };
const fmtBytes = b => { b = Number(b||0); return b >= 1048576 ? (b/1048576).toFixed(1)+" MB" : b >= 1024 ? (b/1024).toFixed(1)+" KB" : b+" B"; };
const fmtElapsed = iso => {
  if(!iso) return "-";
  const sec = Math.max(0, Math.round((Date.now() - Date.parse(iso))/1000));
  return sec >= 3600 ? Math.floor(sec/3600)+"h "+Math.floor((sec%3600)/60)+"m" : sec >= 60 ? Math.floor(sec/60)+"m "+(sec%60)+"s" : sec+"s";
};
const fmtRelTime = iso => {
  if(!iso) return "-";
  const ms = Date.parse(iso);
  if(Number.isNaN(ms)) return String(iso);
  const sec = Math.max(0, Math.round((Date.now() - ms)/1000));
  if(sec < 5) return "just now";
  if(sec < 60) return sec + "s ago";
  if(sec < 3600) return Math.floor(sec/60) + "m ago";
  if(sec < 86400) return Math.floor(sec/3600) + "h ago";
  return Math.floor(sec/86400) + "d ago";
};

const PRESETS = {
  default: [
    {id:"kpi", title:"Swarm Pulse (KPIs)", span:3, visible:true},
    {id:"roster", title:"Sortable Agent Roster", span:2, visible:true},
    {id:"costs", title:"Cost Distribution", span:1, visible:true},
    {id:"agent_focus", title:"Per-Agent Output Inspector", span:2, visible:true},
    {id:"board", title:"Board & @Mentions", span:1, visible:true},
    {id:"lanes", title:"Independent Agent Lanes", span:3, visible:true},
    {id:"swarms", title:"Repo Swarms & Storage", span:3, visible:false}
  ],
  debug: [
    {id:"lanes", title:"Independent Agent Lanes", span:3, visible:true},
    {id:"agent_focus", title:"Per-Agent Output Inspector", span:2, visible:true},
    {id:"board", title:"Board & @Mentions", span:1, visible:true},
    {id:"roster", title:"Sortable Agent Roster", span:3, visible:true},
    {id:"kpi", title:"Swarm Pulse (KPIs)", span:3, visible:false},
    {id:"costs", title:"Cost Distribution", span:1, visible:false},
    {id:"swarms", title:"Repo Swarms & Storage", span:3, visible:false}
  ],
  costs: [
    {id:"kpi", title:"Swarm Pulse (KPIs)", span:3, visible:true},
    {id:"costs", title:"Cost Distribution", span:2, visible:true},
    {id:"swarms", title:"Repo Swarms & Storage", span:1, visible:true},
    {id:"roster", title:"Sortable Agent Roster", span:3, visible:true},
    {id:"agent_focus", title:"Per-Agent Output Inspector", span:2, visible:false},
    {id:"board", title:"Board & @Mentions", span:1, visible:false},
    {id:"lanes", title:"Independent Agent Lanes", span:3, visible:false}
  ]
};

function loadWidgets(){
  try{
    const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY) || localStorage.getItem("swarmctl_ui_layout_v3") || "null");
    if(Array.isArray(saved) && saved.length){
      const validIds = new Set(PRESETS.default.map(x => x.id));
      const clean = saved.filter(x => x && validIds.has(x.id)).map(x => ({
        id: x.id, title: PRESETS.default.find(d => d.id === x.id).title,
        span: [1,2,3].includes(x.span) ? x.span : 1, visible: Boolean(x.visible)
      }));
      for(const d of PRESETS.default){ if(!clean.some(c => c.id === d.id)) clean.push({...d}); }
      return clean;
    }
  }catch(_){}
  return PRESETS.default.map(x => ({...x}));
}

let since = 0, logOffset = 0, logOffsets = {}, lastRenderSig = "", lastSwarmOptsHtml = "";
let reviewsReqSeq = 0, reviewDiffReqSeq = 0, toastTimer = null;
const S = {
  tab: "overview",
  polling: true,
  showKilled: false,
  swarmsInfo: {swarms: [], default_swarm_id: "", git_excluded: false, swarm_root: "", repo_name: ""},
  swarmId: "",
  snap: null,
  snapError: "",
  messages: [],
  workerLogs: {},     // worker -> {turn -> events[]}
  loadedTurns: {},    // `${swarmId}:${worker}:${turn}` -> events[]
  selectedTurn: {},   // worker -> turn number
  selectedAgent: "",
  secondAgent: "",
  compareMode: false,
  agentsMode: "split", // 'split' | 'table'
  agentSubTab: "output", // 'output' | 'board' | 'usage' | 'config'
  focusWidgetAgent: "",
  sortBy: "state",
  sortDir: "asc",
  search: "",
  stateFilter: "all",
  roleFilter: "all",
  groupByTeam: true,
  kindFilter: "all",
  boardFilter: "all",
  boardSearch: "",
  rawMode: false,
  editWidgets: false,
  widgets: loadWidgets(),
  dragId: null,
  deleteModal: null,
  deleteBusy: false,
  deleteErr: "",
  pollTicks: 0,
  pendingRender: false,
  reviewData: null,
  reviewError: "",
  reviewFlaggedOnly: false,
  reviewWithDiffsOnly: true,
  reviewSort: "priority",
  reviewSelectedWorker: "",
  reviewSelectedTurn: {},
  reviewDiffCache: {},
  reviewDiffLoading: "",
  reviewDiffError: "",
  reviewSearch: ""
};

function showToast(msg){
  const el = document.getElementById("toast");
  if(!el) return;
  el.textContent = msg;
  el.classList.add("show");
  if(toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 1900);
}

function copyText(text, label){
  const done = () => showToast(label ? `Copied ${label}` : "Copied to clipboard");
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
  } else {
    fallbackCopy(text, done);
  }
}
function fallbackCopy(text, cb){
  try{
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select(); document.execCommand("copy");
    document.body.removeChild(ta); cb();
  }catch(_){ showToast("Copy unavailable"); }
}

function applyTheme(t){
  document.documentElement.setAttribute("data-theme", t);
  try{ localStorage.setItem(THEME_KEY, t); }catch(_){}
}
try{
  const savedTheme = localStorage.getItem(THEME_KEY) || localStorage.getItem("swarmctl_ui_theme_v3");
  if(savedTheme) applyTheme(savedTheme);
  else if(window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) applyTheme("light");
}catch(_){}

function saveWidgets(){ try{ localStorage.setItem(LAYOUT_KEY, JSON.stringify(S.widgets)); }catch(_){} }

function activePresetName(){
  for(const [k, arr] of Object.entries(PRESETS)){
    if(arr.length === S.widgets.length && arr.every((p,i) => S.widgets[i].id === p.id && S.widgets[i].span === p.span && S.widgets[i].visible === p.visible)) return k;
  }
  return "";
}

function statePill(st){
  const cls = st === "working" ? "pill-success" : st === "waiting" ? "pill-primary" : st === "stopped" || st === "killing" ? "pill-warning" : "";
  const dot = st === "working" ? '<span class="dot dot-live" style="width:6px;height:6px"></span>' : "";
  return `<span class="pill ${cls}">${dot}${esc(st)}</span>`;
}
function rolePill(role){
  const r = String(role || "builder").toLowerCase();
  const cls = ["manager","builder","reviewer","planner","explorer"].includes(r) ? "role-" + r : "";
  return `<span class="pill ${cls}">${esc(r)}</span>`;
}
function statusPill(st){
  const cls = st === "active" ? "pill-success" : st === "idle" ? "pill-warning" : st === "v1_unmigrated" ? "pill-error" : "";
  return `<span class="pill ${cls}">${esc(st)}</span>`;
}
function kindPill(ev){
  const k = ev.kind || "raw";
  const cls = k === "tool_use" ? "pill-primary" : k === "text" ? "pill-success" : k === "result" ? "pill-warning" : k === "truncated" ? "pill-error" : "";
  return `<span class="pill mono ${cls}">${esc(ev.tool || k)}</span>`;
}

const STATE_ORD = {working:0, killing:1, stopped:2, waiting:3, killed:4};

function visibleWorkers(includeKilledOverride = false){
  const ws = (S.snap && S.snap.workers) || [];
  const swObj = S.swarmsInfo.swarms.find(x => x.swarm_id === S.swarmId);
  const showK = includeKilledOverride || S.showKilled || S.stateFilter === "killed" || (swObj && swObj.status === "archived");
  return ws.filter(w => showK || w.state !== "killed");
}

function getAvailTurns(name){
  const fromSnap = (S.snap && S.snap.available_turns && S.snap.available_turns[name]) || [];
  const fromCache = Object.keys(S.workerLogs[name] || {}).map(Number).filter(n => n > 0);
  return [...new Set([...fromSnap, ...fromCache])].sort((a,b) => b - a);
}

function getActiveTurn(name){
  const turns = getAvailTurns(name);
  const sel = S.selectedTurn[name];
  return (sel && turns.includes(sel)) ? sel : (turns[0] || 0);
}

function getTurnEvents(name, turn){
  if(!turn) return [];
  const k = `${S.swarmId}:${name}:${turn}`;
  if(S.loadedTurns[k]) return S.loadedTurns[k];
  return (S.workerLogs[name] && S.workerLogs[name][turn]) || [];
}

function priorityRank(w){
  const st = STATE_ORD[w.state] ?? 9;
  const hasLogs = getAvailTurns(w.name).length > 0 ? 0 : 1;
  return st * 10 + hasLogs;
}

function priorityWorkers(list){
  return list.slice().sort((a,b) => priorityRank(a) - priorityRank(b) || String(b.last_activity_at||"").localeCompare(String(a.last_activity_at||"")) || a.name.localeCompare(b.name));
}

function ensureAgents(){
  const vis = priorityWorkers(visibleWorkers());
  if(!vis.length){ S.selectedAgent = ""; S.focusWidgetAgent = ""; S.secondAgent = ""; return; }
  if(!vis.some(w => w.name === S.selectedAgent)) S.selectedAgent = vis[0].name;
  if(!vis.some(w => w.name === S.focusWidgetAgent)) S.focusWidgetAgent = vis[0].name;
  if(!vis.some(w => w.name === S.secondAgent)) S.secondAgent = (vis[1] || vis[0]).name;
}

function getUsage(name){
  return (S.snap && S.snap.usage_totals && S.snap.usage_totals[name]) ||
    {worker_name:name, turns:0, input_tokens:0, output_tokens:0, cache_read_tokens:0, cache_write_tokens:0, cost_usd:0, duration_ms:0};
}

function hasTeams(list){
  return list.some(w => (w.role === "manager") || Boolean(w.parent_worker));
}

function sortedWorkers(list){
  const q = S.search.trim().toLowerCase();
  const f = list.filter(w => {
    if(S.stateFilter !== "all" && w.state !== S.stateFilter) return false;
    if(S.roleFilter !== "all" && (w.role || "builder") !== S.roleFilter) return false;
    if(q && ![w.name, w.model, w.runner, w.branch_name, w.role, w.parent_worker, w.task_summary].some(v => String(v||"").toLowerCase().includes(q))) return false;
    return true;
  });
  const dir = S.sortDir === "asc" ? 1 : -1;
  return f.sort((a,b) => {
    const ua = getUsage(a.name), ub = getUsage(b.name);
    if(S.sortBy === "name") return a.name.localeCompare(b.name) * dir;
    if(S.sortBy === "state") return ((STATE_ORD[a.state]??9) - (STATE_ORD[b.state]??9)) * dir || a.name.localeCompare(b.name);
    if(S.sortBy === "role") return String(a.role||"builder").localeCompare(String(b.role||"builder")) * dir || a.name.localeCompare(b.name);
    if(S.sortBy === "model") return ((a.runner+"/"+a.model).localeCompare(b.runner+"/"+b.model)) * dir;
    if(S.sortBy === "turns") return (Number(a.turn_count||0) - Number(b.turn_count||0)) * dir;
    if(S.sortBy === "tokens") return ((ua.input_tokens+ua.output_tokens) - (ub.input_tokens+ub.output_tokens)) * dir;
    if(S.sortBy === "cost") return (Number(ua.cost_usd||0) - Number(ub.cost_usd||0)) * dir;
    if(S.sortBy === "activity") return String(a.last_activity_at||"").localeCompare(String(b.last_activity_at||"")) * dir;
    return 0;
  });
}

function groupWorkersByTeam(list){
  const byName = new Map(list.map(w => [w.name, w]));
  const children = new Map();
  const roots = [];
  for(const w of list){
    const p = w.parent_worker || "";
    if(p && byName.has(p)){
      if(!children.has(p)) children.set(p, []);
      children.get(p).push(w);
    } else {
      roots.push(w);
    }
  }
  const out = [];
  for(const r of roots){
    out.push({w: r, nested: false, childCount: (children.get(r.name) || []).length});
    for(const ch of (children.get(r.name) || [])){
      out.push({w: ch, nested: true, childCount: 0});
    }
  }
  return out;
}

function workerMsgCount(name){
  let c = 0;
  for(const m of S.messages){
    if(m.sender === name || (m.mentions||[]).includes(name) || (m.mentions||[]).includes("all")) c++;
  }
  return c;
}

async function fetchTurnLogs(name, turn){
  if(!name || !turn || !S.swarmId) return;
  const k = `${S.swarmId}:${name}:${turn}`;
  if(S.loadedTurns[k]) return;
  let offset = 0, collected = [];
  for(let chunk = 0; chunk < 16; chunk++){
    const r = await fetch(`/api/workers/${encodeURIComponent(name)}/logs?swarm=${encodeURIComponent(S.swarmId)}&turn=${turn}&offset=${offset}&token=${encodeURIComponent(token)}`);
    if(!r.ok) break;
    const d = await r.json();
    const evs = d.events || [];
    const lines = d.lines || [];
    if(!evs.length) break;
    collected = collected.concat(evs.map((ev, idx) => ({...ev, raw: lines[idx] || ""})));
    if(typeof d.next_offset !== "number" || d.next_offset <= offset) break;
    offset = d.next_offset;
  }
  S.loadedTurns[k] = collected;
  render();
}

async function fetchSwarms(){
  const r = await fetch(`/api/swarms?token=${encodeURIComponent(token)}`);
  if(!r.ok) return;
  const d = await r.json();
  S.swarmsInfo = d;
  const ids = (d.swarms || []).map(x => x.swarm_id);
  if(!S.swarmId || !ids.includes(S.swarmId)){
    S.swarmId = (d.default_swarm_id && ids.includes(d.default_swarm_id)) ? d.default_swarm_id : (ids[0] || "");
    resetSwarmCursors();
  }
}

function resetSwarmCursors(){
  since = 0; logOffset = 0; logOffsets = {}; lastRenderSig = "";
  S.snap = null; S.snapError = ""; S.messages = []; S.workerLogs = {};
  S.selectedTurn = {}; S.boardFilter = "all"; S.roleFilter = "all"; S.stateFilter = "all";
  S.reviewData = null; S.reviewError = ""; S.reviewSelectedWorker = "";
  S.reviewSelectedTurn = {}; S.reviewDiffCache = {}; S.reviewDiffLoading = "";
  S.reviewDiffError = "";
}

function reviewSnapSig(w){
  const sn = w && w.snapshot;
  return sn ? `${sn.turn_no}:${sn.head_sha||""}:${sn.captured_at||""}` : "none";
}

function reviewFlagSig(w){
  return ((w && w.flags) || []).map(fl => fl.id).join(",");
}

function reviewDiffKey(swarmId, worker, turn, flaggedOnly, snapSig, flagSig){
  return `${swarmId}|${worker}|${turn ?? "latest"}|${flaggedOnly?1:0}|${snapSig}|${flaggedOnly?(flagSig||""):""}`;
}

function hasReviewOutput(w){
  const sn = w && w.snapshot;
  const fc = (w && w.flag_counts) || {};
  return Boolean((sn && (Number(sn.diff_bytes||0) > 0 || Number(sn.commit_count||0) > 0 || (sn.files||[]).length > 0)) || ((fc.blocker||0) + (fc.warn||0) + (fc.note||0)) > 0);
}

function reviewShowKilled(){
  const swObj = ((S.swarmsInfo && S.swarmsInfo.swarms) || []).find(x => x.swarm_id === S.swarmId);
  return Boolean(S.showKilled || (swObj && swObj.status === "archived"));
}

function filterReviewWorkers(list, query = S.reviewSearch){
  const showK = reviewShowKilled();
  const q = String(query || "").trim().toLowerCase();
  return (list || []).filter(w => {
    if(!showK && w.state === "killed") return false;
    if(S.reviewWithDiffsOnly && !hasReviewOutput(w)) return false;
    if(!q) return true;
    return [w.name, w.role, w.parent_worker, w.task_summary, w.branch_name].some(v => String(v||"").toLowerCase().includes(q));
  });
}

function reviewRecencyMs(w){
  const ts = (w && w.snapshot && w.snapshot.captured_at) || (w && w.updated_at) || "";
  const ms = Date.parse(ts);
  return Number.isFinite(ms) ? ms : 0;
}

function sortReviewWorkers(list, mode = S.reviewSort){
  const m = mode || "priority";
  return list.slice().sort((a,b) => {
    if(m === "name") return a.name.localeCompare(b.name);
    if(m === "recent") return (reviewRecencyMs(b) - reviewRecencyMs(a)) || a.name.localeCompare(b.name);
    if(m === "changes"){
      const da = a.snapshot ? Number(a.snapshot.diff_bytes||0) : 0;
      const db = b.snapshot ? Number(b.snapshot.diff_bytes||0) : 0;
      const ca = a.snapshot ? Number(a.snapshot.commit_count||0) : 0;
      const cb = b.snapshot ? Number(b.snapshot.commit_count||0) : 0;
      return (db - da) || (cb - ca) || a.name.localeCompare(b.name);
    }
    const fa = a.flag_counts || {}, fb = b.flag_counts || {};
    const flagCmp = ((fb.blocker||0) - (fa.blocker||0)) || ((fb.warn||0) - (fa.warn||0)) || ((fb.note||0) - (fa.note||0));
    if(flagCmp) return flagCmp;
    const outCmp = (hasReviewOutput(b)?1:0) - (hasReviewOutput(a)?1:0);
    if(outCmp) return outCmp;
    const aliveCmp = (b.state!=="killed"?1:0) - (a.state!=="killed"?1:0);
    if(aliveCmp) return aliveCmp;
    return (reviewRecencyMs(b) - reviewRecencyMs(a)) || a.name.localeCompare(b.name);
  });
}

async function fetchReviews(fromPoll = false){
  if(!S.swarmId) return;
  const seq = ++reviewsReqSeq;
  const reqSwarm = S.swarmId;
  const reqFlagged = S.reviewFlaggedOnly;
  const f = reqFlagged ? "1" : "0";
  try{
    const r = await fetch(`/api/reviews?swarm=${encodeURIComponent(reqSwarm)}&flagged_only=${f}&token=${encodeURIComponent(token)}`);
    const d = await r.json().catch(() => ({}));
    if(seq !== reviewsReqSeq || reqSwarm !== S.swarmId || reqFlagged !== S.reviewFlaggedOnly) return;
    if(!r.ok){
      S.reviewError = d.detail || d.error || ("HTTP " + r.status);
      if(!fromPoll) render();
      return;
    }
    S.reviewError = "";
    S.reviewData = d;
    const ws = sortReviewWorkers(filterReviewWorkers(d.workers || [], S.reviewSearch), S.reviewSort);
    if(!ws.some(x => x.name === S.reviewSelectedWorker)){
      S.reviewSelectedWorker = ws.length ? ws[0].name : "";
    }
    if(!fromPoll){
      lastRenderSig = computeDataSig();
      render();
    }
    if(S.tab === "review") fetchReviewDiffIfNeeded();
  }catch(err){
    if(seq !== reviewsReqSeq || reqSwarm !== S.swarmId || reqFlagged !== S.reviewFlaggedOnly) return;
    S.reviewError = String(err || "Failed to fetch reviews");
    if(!fromPoll) render();
  }
}

async function fetchReviewDiffIfNeeded(){
  if(!S.swarmId || !S.reviewSelectedWorker || !S.reviewData) return;
  const w = (S.reviewData.workers || []).find(x => x.name === S.reviewSelectedWorker);
  if(!w || !w.snapshot) return;
  const turn = S.reviewSelectedTurn[w.name] ?? w.snapshot.turn_no;
  const key = reviewDiffKey(S.swarmId, w.name, turn, S.reviewFlaggedOnly, reviewSnapSig(w), reviewFlagSig(w));
  if(S.reviewDiffCache[key]){
    if(S.reviewDiffError){ S.reviewDiffError = ""; render(); }
    return;
  }
  if(S.reviewDiffLoading === key) return;
  const seq = ++reviewDiffReqSeq;
  const reqSwarm = S.swarmId;
  const reqFlagged = S.reviewFlaggedOnly;
  S.reviewDiffLoading = key;
  S.reviewDiffError = "";
  render();
  try{
    const f = reqFlagged ? "1" : "0";
    const r = await fetch(`/api/reviews/${encodeURIComponent(w.name)}/diff?swarm=${encodeURIComponent(reqSwarm)}&turn=${encodeURIComponent(turn)}&flagged_only=${f}&token=${encodeURIComponent(token)}`);
    const d = await r.json().catch(() => ({}));
    if(seq !== reviewDiffReqSeq || reqSwarm !== S.swarmId || reqFlagged !== S.reviewFlaggedOnly) return;
    if(!r.ok){
      S.reviewDiffError = d.detail || d.error || ("HTTP " + r.status);
    } else {
      S.reviewDiffCache[key] = d;
      S.reviewDiffError = "";
    }
  }catch(err){
    if(seq !== reviewDiffReqSeq || reqSwarm !== S.swarmId || reqFlagged !== S.reviewFlaggedOnly) return;
    S.reviewDiffError = String(err || "Failed to fetch diff");
  }finally{
    if(S.reviewDiffLoading === key) S.reviewDiffLoading = "";
    if(seq === reviewDiffReqSeq) render();
  }
}

function sevBadge(sev, count){
  const cls = sev === "blocker" ? "sev-blocker" : sev === "warn" ? "sev-warn" : "sev-note";
  const lbl = count === undefined ? sev : `${count} ${sev}`;
  return `<span class="pill ${cls}">${esc(lbl)}</span>`;
}

function computeDataSig(){
  const swSig = (S.swarmsInfo.swarms || []).map(s => `${s.swarm_id}:${s.status}:${s.head_seq}:${s.can_delete}:${s.total_cost_usd}`).join("|");
  const wSig = ((S.snap && S.snap.workers) || []).map(w => `${w.name}:${w.state}:${w.turn_count}:${w.last_activity_at}:${w.last_error}:${w.role||""}:${w.parent_worker||""}`).join("|");
  const uSig = Object.values((S.snap && S.snap.usage_totals) || {}).map(u => `${u.worker_name}:${u.turns}:${u.output_tokens}:${u.cost_usd}`).join("|");
  const lSig = Object.entries(S.workerLogs).map(([w,ts]) => `${w}:${Object.entries(ts).map(([t,a]) => `${t}=${a.length}`).join(",")}`).join("|");
  const aSig = JSON.stringify((S.snap && S.snap.available_turns) || {});
  const rl = (S.snap && S.snap.meta && S.snap.meta.rate_limited_at) || "";
  const title = (S.snap && S.snap.meta && S.snap.meta.title) || "";
  const revSig = S.reviewData ? (S.reviewData.workers || []).map(w => `${w.name}:${reviewSnapSig(w)}:${reviewFlagSig(w)}`).join(",") : "null";
  return `${S.swarmId}#${S.snap?S.snap.head_seq:0}#${S.messages.length}#${S.snapError}#${rl}#${title}#${swSig}#${wSig}#${uSig}#${lSig}#${aSig}#${S.reviewFlaggedOnly}#${S.reviewSelectedWorker}#${revSig}#${S.reviewError}`;
}

function userInteractingInRoot(){
  const root = document.getElementById("root");
  if(!root) return false;
  const ae = document.activeElement;
  if(ae && root.contains(ae) && ae.matches("input,select,textarea")) return true;
  const sel = window.getSelection ? window.getSelection() : null;
  if(sel && !sel.isCollapsed && sel.anchorNode && root.contains(sel.anchorNode)) return true;
  return false;
}

function updateElapsedInPlace(){
  document.querySelectorAll("[data-elapsed-iso]").forEach(el => {
    el.textContent = fmtElapsed(el.dataset.elapsedIso);
  });
  document.querySelectorAll("[data-rel-iso]").forEach(el => {
    el.textContent = fmtRelTime(el.dataset.relIso);
  });
}

async function poll(){
  S.pollTicks++;
  if(S.pollTicks === 1 || S.pollTicks % 6 === 0) await fetchSwarms();
  if(!S.swarmId){ S.snap = null; S.snapError = ""; render(); return; }
  const lo = encodeURIComponent(JSON.stringify(logOffsets));
  const url = `/api/snapshot?swarm=${encodeURIComponent(S.swarmId)}&since=${since}&log_offset=${logOffset}&log_offsets=${lo}&token=${encodeURIComponent(token)}`;
  const r = await fetch(url);
  if(!r.ok){
    try{ const err = await r.json(); S.snapError = err.detail || err.error || ("HTTP " + r.status); }
    catch(_){ S.snapError = "HTTP " + r.status; }
    S.snap = null;
    const sig = computeDataSig();
    if(sig !== lastRenderSig){ lastRenderSig = sig; render(); }
    return;
  }
  S.snapError = "";
  const d = await r.json();
  S.snap = d;
  since = d.head_seq ?? since;
  if((d.messages || []).length){
    const seen = new Set(S.messages.map(m => m.seq));
    for(const m of d.messages){ if(!seen.has(m.seq)) S.messages.push(m); }
    if(S.messages.length > 500) S.messages = S.messages.slice(-500);
  }
  for(const [w, t] of Object.entries(d.log_tails || {})){
    if(t && t.turn){
      if(!S.workerLogs[w]) S.workerLogs[w] = {};
      if(!S.workerLogs[w][t.turn]) S.workerLogs[w][t.turn] = [];
      const evs = t.events || [];
      if(evs.length){
        const lines = t.lines || [];
        const items = evs.map((ev, i) => ({...ev, raw: lines[i] || ""}));
        S.workerLogs[w][t.turn] = S.workerLogs[w][t.turn].concat(items).slice(-400);
      }
    }
    if(typeof t.next_offset === "number"){ logOffsets[w] = {turn: t.turn || 0, offset: t.next_offset}; }
  }
  ensureAgents();
  if(S.tab === "review" && (S.reviewData === null || S.pollTicks % 4 === 0)) await fetchReviews(true);
  const sig = computeDataSig();
  if(sig === lastRenderSig && !S.pendingRender){
    updateElapsedInPlace();
    return;
  }
  if(userInteractingInRoot()){
    S.pendingRender = true;
    updateElapsedInPlace();
    return;
  }
  lastRenderSig = sig;
  S.pendingRender = false;
  render();
}

async function confirmDeleteSwarm(){
  if(!S.deleteModal || S.deleteBusy) return;
  const sid = S.deleteModal.swarm_id;
  S.deleteBusy = true; S.deleteErr = ""; renderModal();
  try{
    const r = await fetch(`/api/swarms/${encodeURIComponent(sid)}`, {
      method: "DELETE",
      headers: {"X-Swarm-Token": token, "X-Swarm-Confirm": "delete"}
    });
    const d = await r.json().catch(() => ({}));
    if(!r.ok){
      S.deleteErr = d.detail || d.error || ("Delete failed (" + r.status + ")");
      S.deleteBusy = false; renderModal(); return;
    }
    S.deleteModal = null; S.deleteBusy = false; S.deleteErr = "";
    if(S.swarmId === sid){ S.swarmId = ""; resetSwarmCursors(); }
    showToast(`Deleted swarm ${sid}`);
    await fetchSwarms();
    await poll();
  }catch(e){
    S.deleteErr = String(e); S.deleteBusy = false; renderModal();
  }
}

// ---------- Render Components ----------
function renderKPIs(){
  const ws = (S.snap && S.snap.workers) || [];
  const active = ws.filter(w => w.state === "working").length;
  const waiting = ws.filter(w => w.state === "waiting").length;
  const stopped = ws.filter(w => w.state === "stopped").length;
  const killed = ws.filter(w => w.state === "killed").length;
  const mgrs = ws.filter(w => w.role === "manager").length;
  const totals = Object.values((S.snap && S.snap.usage_totals) || {});
  const cost = totals.reduce((a,u) => a + Number(u.cost_usd||0), 0);
  const turns = totals.reduce((a,u) => a + Number(u.turns||0), 0);
  const inT = totals.reduce((a,u) => a + Number(u.input_tokens||0), 0);
  const outT = totals.reduce((a,u) => a + Number(u.output_tokens||0), 0);
  const cRead = totals.reduce((a,u) => a + Number(u.cache_read_tokens||0), 0);
  const cWrite = totals.reduce((a,u) => a + Number(u.cache_write_tokens||0), 0);
  const cPct = (inT + cRead + cWrite) ? Math.round((cRead / (inT + cRead + cWrite)) * 100) : 0;
  const alerts = S.messages.filter(m => m.sender === "system").length;
  return `<div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-lbl">Active Workers</div>
      <div class="kpi-val num" style="color:${active?"var(--success)":"var(--fg)"}">${active} <span class="muted" style="font-size:13px;font-weight:500">/ ${ws.length}</span></div>
      <div class="kpi-sub">${waiting} waiting${stopped?` · <span style="color:var(--warning)">${stopped} stopped</span>`:""} · ${killed} killed${mgrs?` · ${mgrs} mgr`:""}</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Total Spend</div>
      <div class="kpi-val num">${fmtUsd(cost)}</div>
      <div class="kpi-sub">${turns} recorded turn${turns===1?"":"s"}</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Output Tokens</div>
      <div class="kpi-val num">${fmtTok(outT)}</div>
      <div class="kpi-sub">${fmtTok(inT)} uncached in · ${fmtTok(cWrite)} cache write</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Cache Reuse</div>
      <div class="kpi-val num" style="color:var(--primary)">${cPct}%</div>
      <div class="kpi-sub">${fmtTok(cRead)} read from cache</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Board &amp; Alerts</div>
      <div class="kpi-val num">#${S.snap ? S.snap.head_seq : 0}</div>
      <div class="kpi-sub" style="${alerts?"color:var(--warning)":""}">${alerts} system alert${alerts===1?"":"s"}</div>
    </div>
  </div>`;
}

function renderRoster(list, selName, selectAttr, compact){
  const allWs = (S.snap && S.snap.workers) || [];
  const counts = {
    all: visibleWorkers().length,
    working: allWs.filter(w => w.state === "working").length,
    waiting: allWs.filter(w => w.state === "waiting").length,
    stopped: allWs.filter(w => w.state === "stopped").length,
    killed: allWs.filter(w => w.state === "killed").length
  };
  const baseList = S.stateFilter === "killed" ? allWs : list;
  const rows = sortedWorkers(baseList);
  const teamed = S.groupByTeam && S.sortBy === "state" && hasTeams(rows);
  const displayRows = teamed ? groupWorkersByTeam(rows) : rows.map(w => ({w, nested:false, childCount:0}));
  const arrow = c => S.sortBy === c ? (S.sortDir === "asc" ? " ▲" : " ▼") : "";
  const roles = [...new Set(allWs.map(w => w.role || "builder"))].sort();
  return `<div class="fill-col">
    <div class="row" style="justify-content:space-between;flex-shrink:0">
      <div class="row" style="gap:5px">
        <input type="text" data-roster-search value="${esc(S.search)}" placeholder="Filter agent, role, task..." style="width:175px">
        ${["all","working","waiting","stopped","killed"].map(st =>
          `<button class="btn btn-xs ${S.stateFilter===st?"btn-primary":""}" data-st-filter="${st}">${st}${counts[st]?` <span class="num" style="opacity:.75">${counts[st]}</span>`:""}</button>`
        ).join("")}
        ${roles.length > 1 ? `<select data-role-filter style="padding:2px 6px;font-size:11px">
          <option value="all" ${S.roleFilter==="all"?"selected":""}>All roles</option>
          ${roles.map(r => `<option value="${esc(r)}" ${S.roleFilter===r?"selected":""}>${esc(r)}</option>`).join("")}
        </select>` : ""}
        ${hasTeams(allWs) ? `<button class="btn btn-xs ${S.groupByTeam?"btn-primary":""}" data-toggle-team title="Group workers under their manager">${S.groupByTeam?"Teams":"Flat"}</button>` : ""}
      </div>
      <span class="muted num" style="font-size:11px">${rows.length} shown</span>
    </div>
    <div class="tbl-wrap" data-scroll-id="tbl:roster:${compact?1:0}"><table>
      <thead><tr>
        <th class="sort" data-sort="name">Agent${arrow("name")}</th>
        <th class="sort" data-sort="role">Role${arrow("role")}</th>
        <th class="sort" data-sort="state">State${arrow("state")}</th>
        <th class="sort" data-sort="model">Seat${arrow("model")}</th>
        ${compact?"":"<th>Branch / Task</th>"}
        <th class="sort r" data-sort="turns">T${arrow("turns")}</th>
        <th class="sort r" data-sort="cost">Cost${arrow("cost")}</th>
        <th class="sort r" data-sort="activity">Activity${arrow("activity")}</th>
        ${compact?'<th class="r"></th>':""}
      </tr></thead>
      <tbody>
        ${displayRows.length ? displayRows.map(({w, nested}) => {
          const u = getUsage(w.name);
          const taskTip = w.task_summary ? ` title="${esc(w.task_summary)}"` : "";
          return `<tr class="clickable ${w.name===selName?"sel":""}" data-${selectAttr}="${esc(w.name)}"${taskTip}>
            <td class="mono" style="font-weight:600;${nested?"padding-left:22px":""}">
              ${nested?'<span class="muted" style="margin-right:4px">↳</span>':""}${esc(w.name)}${w.last_error?' <span class="pill pill-warning" title="'+esc(w.last_error)+'">!</span>':""}
              ${!nested && w.parent_worker ? ` <span class="muted" style="font-size:10.5px;font-weight:400">(${esc(w.parent_worker)})</span>` : ""}
            </td>
            <td>${rolePill(w.role)}</td>
            <td>${statePill(w.state)}</td>
            <td class="mono muted">${esc(w.model||w.runner||"-")}</td>
            ${compact?"":`<td class="muted truncate" style="max-width:240px">${w.branch_name?`<span class="mono">${esc(w.branch_name)}</span>`:""}${w.branch_name&&w.task_summary?" · ":""}${esc(w.task_summary||(!w.branch_name?w.workspace_mode:""))}</td>`}
            <td class="r num">${Number(w.turn_count||0)}</td>
            <td class="r num">${fmtUsd(u.cost_usd)}</td>
            <td class="r muted">${w.state==="working"
              ? `<span style="color:var(--success)" data-elapsed-iso="${esc(w.turn_started_at||"")}">${fmtElapsed(w.turn_started_at)}</span>`
              : `<span data-rel-iso="${esc(w.last_activity_at||"")}" title="${esc(w.last_activity_at||"")}">${fmtRelTime(w.last_activity_at)}</span>`}</td>
            ${compact?`<td class="r"><button class="btn btn-xs btn-ghost" data-jump-agent="${esc(w.name)}" title="Open in Agents & Output">→</button></td>`:""}
          </tr>`;
        }).join("") : `<tr><td colspan="9"><div class="empty">No agents match current filters.</div></td></tr>`}
      </tbody>
    </table></div>
  </div>`;
}

function collapseThinking(events){
  if(S.rawMode) return events;
  const out = [];
  for(const ev of events){
    if(ev.kind === "thinking" && out.length && out[out.length - 1].kind === "thinking"){
      out[out.length - 1] = ev;
    } else {
      out.push(ev);
    }
  }
  return out;
}

function renderEventBody(ev){
  const body = S.rawMode && ev.raw ? ev.raw : (ev.text || ev.summary);
  const monoCls = (S.rawMode || ev.kind === "tool_use" || ev.kind === "tool_result") ? "mono" : "";
  const textStr = String(body || "");
  const lineCount = textStr.split("\n").length;
  if(!S.rawMode && (ev.kind === "tool_result" || ev.kind === "raw") && (textStr.length > 360 || lineCount > 6)){
    const preview = textStr.slice(0, 220).replace(/\s+/g, " ");
    return `<div class="ev-body ${monoCls} muted" style="font-size:11.5px">${esc(preview)}…</div>
      <details class="ev-details"><summary>Show full ${esc(ev.kind)} (${lineCount} lines)</summary><div class="ev-body ${monoCls}">${esc(textStr)}</div></details>`;
  }
  return `<div class="ev-body ${monoCls}">${esc(textStr)}</div>`;
}

function renderAgentOutput(w, maxH){
  if(!w) return `<div class="empty">Select an agent to inspect its isolated turn output.</div>`;
  const turns = getAvailTurns(w.name);
  const curTurn = getActiveTurn(w.name);
  const allEvs = collapseThinking(getTurnEvents(w.name, curTurn));
  const evs = S.kindFilter === "all" ? allEvs : allEvs.filter(e => e.kind === S.kindFilter);
  const styleH = maxH ? `style="max-height:${maxH}"` : "";
  return `<div class="fill-col">
    <div class="row" style="justify-content:space-between;flex-shrink:0">
      <div class="row" style="gap:6px">
        <span class="muted" style="font-size:11px">Turn:</span>
        ${turns.length ? `<select data-turn-sel="${esc(w.name)}">${turns.map(t => `<option value="${t}" ${t===curTurn?"selected":""}>Turn #${t}${t===turns[0]?" (latest)":""}</option>`).join("")}</select>` : `<span class="muted" style="font-size:11px">no logs yet</span>`}
        <button class="btn btn-xs ${S.rawMode?"btn-primary":""}" data-toggle-raw>Raw JSON</button>
      </div>
      <div class="row" style="gap:4px">
        ${["all","tool_use","tool_result","text","thinking","result","init"].map(k =>
          `<button class="btn btn-xs ${S.kindFilter===k?"btn-primary":""}" data-kind="${k}">${k}</button>`
        ).join("")}
      </div>
    </div>
    <div class="stream" data-scroll-id="stream:agent:${esc(w.name)}:${curTurn}" data-scroll-mode="bottom" ${styleH}>
      ${evs.length ? evs.map(ev => `<div class="ev">
        <div class="ev-hdr">
          <div class="row-nowrap" style="gap:6px">${kindPill(ev)}<span class="mono muted truncate" style="font-size:11px">${esc(w.name)} · T${curTurn}</span></div>
          <button class="btn btn-xs btn-ghost nowrap" data-copy="${esc(ev.text || ev.summary || "")}" data-copy-lbl="event">Copy</button>
        </div>
        ${renderEventBody(ev)}
      </div>`).join("") : `<div class="empty">${curTurn ? `No "${esc(S.kindFilter)}" events in turn #${curTurn}.` : "Waiting for turn output..."}</div>`}
    </div>
    ${w.last_error ? `<div class="banner pill-warning" style="margin:0;flex-shrink:0"><span>Last error: ${esc(w.last_error)}</span></div>` : ""}
  </div>`;
}

function renderCostBars(){
  const ws = ((S.snap && S.snap.workers) || []).slice().sort((a,b) => getUsage(b.name).cost_usd - getUsage(a.name).cost_usd);
  if(!ws.length) return `<div class="empty">No usage recorded yet.</div>`;
  const totalCost = ws.reduce((s,w) => s + Number(getUsage(w.name).cost_usd||0), 0);
  const maxC = Math.max(0.0001, ...ws.map(w => Number(getUsage(w.name).cost_usd||0)));
  const byModel = {};
  for(const w of ws){
    const m = w.model || w.runner || "default";
    byModel[m] = (byModel[m] || 0) + Number(getUsage(w.name).cost_usd || 0);
  }
  const cols = ["var(--c1)","var(--c2)","var(--c3)","var(--c4)","var(--c5)"];
  return `<div class="fill-col">
    ${Object.keys(byModel).length > 1 ? `<div class="row" style="gap:5px;flex-shrink:0">
      ${Object.entries(byModel).sort((a,b) => b[1]-a[1]).map(([m,c]) =>
        `<span class="pill mono">${esc(m)}: ${fmtUsd(c)}</span>`
      ).join("")}
    </div>` : ""}
    <div class="scroll-fill" data-scroll-id="list:costs">
      ${ws.map((w,i) => {
        const u = getUsage(w.name);
        const pct = Math.max(3, Math.round((Number(u.cost_usd||0)/maxC)*100));
        const share = totalCost > 0 ? Math.round((Number(u.cost_usd||0)/totalCost)*100) : 0;
        return `<div class="bar-row" data-jump-agent="${esc(w.name)}" title="Open ${esc(w.name)} in Agents & Output">
          <div class="row-nowrap" style="justify-content:space-between;font-size:12px">
            <span class="mono truncate" style="font-weight:600">${esc(w.name)} <span class="muted" style="font-weight:400">(${esc(w.model||w.runner)})</span></span>
            <span class="mono num nowrap">${fmtUsd(u.cost_usd)} <span class="muted">· ${share}% · ${u.turns}t</span></span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${cols[i%cols.length]}"></div></div>
        </div>`;
      }).join("")}
    </div>
  </div>`;
}

function renderBoard(filterOverride, maxH){
  const f = filterOverride !== undefined ? filterOverride : S.boardFilter;
  const q = S.boardSearch.trim().toLowerCase();
  const msgs = S.messages.filter(m => {
    if(f === "alerts" && m.sender !== "system") return false;
    if(f !== "all" && f !== "alerts" && m.sender !== f && !(m.mentions||[]).includes(f) && !(m.mentions||[]).includes("all")) return false;
    if(q && !(m.body.toLowerCase().includes(q) || m.sender.toLowerCase().includes(q))) return false;
    return true;
  }).slice().reverse();
  const vis = priorityWorkers(visibleWorkers());
  const alertCnt = S.messages.filter(m => m.sender === "system").length;
  const styleH = maxH ? `style="max-height:${maxH}"` : "";
  return `<div class="fill-col">
    ${filterOverride === undefined ? `<div class="row" style="justify-content:space-between;gap:6px;flex-shrink:0">
      <div class="row" style="gap:5px">
        <button class="btn btn-xs ${f==="all"?"btn-primary":""}" data-bfilter="all">All (${S.messages.length})</button>
        <button class="btn btn-xs ${f==="alerts"?"btn-primary":""}" data-bfilter="alerts">Alerts${alertCnt?` (${alertCnt})`:""}</button>
        <select data-bfilter-sel aria-label="Filter board by agent" style="padding:2px 7px;font-size:11px;max-width:165px">
          <option value="all" ${f==="all"||f==="alerts"?"selected":""}>Filter by agent...</option>
          ${vis.map(w => `<option value="${esc(w.name)}" ${f===w.name?"selected":""}>@${esc(w.name)}</option>`).join("")}
        </select>
      </div>
      <input type="text" data-board-search value="${esc(S.boardSearch)}" placeholder="Search messages..." style="flex:1;min-width:130px">
    </div>` : ""}
    <div class="stream" data-scroll-id="stream:board:${esc(f)}" data-scroll-mode="prepend" ${styleH}>
      ${msgs.length ? msgs.map(m => `<div class="ev ${m.sender==="system"?"pill-warning":""}">
        <div class="ev-hdr">
          <div class="row" style="gap:5px;min-width:0">
            <span class="mono muted nowrap">#${m.seq}</span>
            <span class="mono truncate" style="font-weight:700">${esc(m.sender)}</span>
            ${(m.mentions||[]).length ? `<span class="muted nowrap">→</span> ${(m.mentions||[]).map(t => `<span class="mono nowrap" style="color:var(--primary)">@${esc(t)}</span>`).join(" ")}` : ""}
          </div>
          <span class="mono muted nowrap" style="font-size:11px" data-rel-iso="${esc(m.created_at||"")}" title="${esc(m.created_at||"")}">${fmtRelTime(m.created_at)}</span>
        </div>
        <div class="ev-body">${esc(m.body)}</div>
      </div>`).join("") : `<div class="empty">No messages for this filter.</div>`}
    </div>
  </div>`;
}

function renderSwarmsTable(compact){
  const list = S.swarmsInfo.swarms || [];
  if(!list.length) return `<div class="empty">No swarms found in ${esc(S.swarmsInfo.swarm_root||".hive/")}.</div>`;
  return `<div class="tbl-wrap" data-scroll-id="tbl:swarms:${compact?1:0}"><table>
    <thead><tr>
      <th>Swarm</th><th>Status</th><th class="r">Workers</th>
      ${compact?"":'<th class="r">board.db</th><th class="r">Turn Logs</th>'}
      <th class="r">Spend</th><th class="r">Actions</th>
    </tr></thead>
    <tbody>
      ${list.map(sw => `<tr class="${sw.swarm_id===S.swarmId?"sel":""}">
        <td><span class="mono" style="font-weight:600">${esc(sw.swarm_id)}</span>${sw.title?` <span class="muted">— ${esc(sw.title)}</span>`:""}</td>
        <td>${statusPill(sw.status)}</td>
        <td class="r num">${sw.worker_counts ? `${sw.worker_counts.working} active / ${sw.worker_counts.total}` : "-"}</td>
        ${compact?"":`<td class="r mono num">${fmtBytes(sw.db_size_bytes)}</td><td class="r mono num">${sw.log_files_count} (${fmtBytes(sw.log_size_bytes)})</td>`}
        <td class="r mono num">${fmtUsd(sw.total_cost_usd)}</td>
        <td class="r">
          <button class="btn btn-xs" data-open-swarm="${esc(sw.swarm_id)}">Open</button>
          <button class="btn btn-xs btn-danger" data-del-swarm="${esc(sw.swarm_id)}" ${sw.can_delete?"":"disabled"} title="${esc(sw.can_delete?"Delete this inactive swarm from disk":(sw.delete_blocked_reason||"Active swarm cannot be deleted"))}">Delete</button>
        </td>
      </tr>`).join("")}
    </tbody>
  </table></div>`;
}

// ---------- Tab Views ----------
function renderWidgetContent(id){
  const vis = priorityWorkers(visibleWorkers());
  const fw = vis.find(w => w.name === S.focusWidgetAgent) || vis[0];
  if(id === "kpi") return renderKPIs();
  if(id === "roster") return renderRoster(vis, fw ? fw.name : "", "w-focus", true);
  if(id === "costs") return renderCostBars();
  if(id === "board") return renderBoard(undefined, "");
  if(id === "swarms") return renderSwarmsTable(true);
  if(id === "agent_focus"){
    const quick = vis.slice(0, 4);
    return `<div class="fill-col">
      <div class="row" style="justify-content:space-between;padding-bottom:7px;border-bottom:1px solid var(--border-soft);flex-shrink:0">
        <div class="row" style="gap:5px">
          ${vis.length ? `<select data-w-focus-sel aria-label="Select focused agent" style="padding:3px 7px;font-size:11.5px">
            ${vis.map(w => `<option value="${esc(w.name)}" ${fw&&w.name===fw.name?"selected":""}>${esc(w.name)} (${esc(w.state)}${w.role?" · "+esc(w.role):""})</option>`).join("")}
          </select>` : `<span class="muted">No visible agents</span>`}
          ${quick.map(w => `<button class="btn btn-xs mono ${fw&&w.name===fw.name?"btn-primary":""}" data-w-focus="${esc(w.name)}">${esc(w.name)}</button>`).join("")}
        </div>
        ${fw ? `<button class="btn btn-xs" data-jump-agent="${esc(fw.name)}">Full View →</button>` : ""}
      </div>
      ${renderAgentOutput(fw, "")}
    </div>`;
  }
  if(id === "lanes"){
    if(!vis.length) return `<div class="empty">No active/visible agents.</div>`;
    return `<div class="lanes">${vis.map(w => {
      const t = getActiveTurn(w.name);
      const evs = collapseThinking(getTurnEvents(w.name, t)).slice(-3);
      const u = getUsage(w.name);
      const laneCls = w.state === "working" ? "lane-working" : w.state === "stopped" ? "lane-stopped" : "";
      return `<div class="lane ${laneCls}">
        <div class="row-nowrap" style="justify-content:space-between">
          <button class="btn btn-xs mono truncate" data-jump-agent="${esc(w.name)}" style="font-weight:700">${esc(w.name)}</button>
          ${statePill(w.state)}
        </div>
        <div class="row" style="gap:4px">
          ${rolePill(w.role)}
          ${w.parent_worker ? `<span class="pill mono">↳ ${esc(w.parent_worker)}</span>` : ""}
          <span class="pill mono">${esc(w.model||w.runner||"-")} · T${Number(w.turn_count||0)}</span>
        </div>
        ${w.task_summary ? `<div class="muted clamp2" style="font-size:11.5px">${esc(w.task_summary)}</div>` : ""}
        <div class="lane-body">
          ${evs.length ? evs.map(e => `<div class="ev" style="padding:6px 8px">
            <div style="margin-bottom:3px">${kindPill(e)}</div>
            <div class="clamp3" style="font-size:11.5px">${esc(e.text || e.summary)}</div>
          </div>`).join("") : (w.last_error
            ? `<div class="ev pill-warning" style="padding:6px 8px;font-size:11.5px">${esc(w.last_error)}</div>`
            : `<div class="muted" style="font-size:11.5px;padding:6px 2px">No turn events recorded yet.</div>`)}
        </div>
        <div class="lane-foot muted mono">
          <span class="truncate">${esc(w.branch_name || w.workspace_mode || "-")}</span>
          <span class="num nowrap">${fmtUsd(u.cost_usd)}</span>
        </div>
      </div>`;
    }).join("")}</div>`;
  }
  return "";
}

function renderOverviewTab(){
  const visW = S.widgets.filter(w => w.visible);
  const curPreset = activePresetName();
  return `<div class="space-y">
    <div class="card"><div class="card-hdr">
      <div class="row">
        <span class="muted" style="font-weight:600;font-size:12px">Presets:</span>
        <button class="btn btn-sm ${curPreset==="default"?"btn-primary":""}" data-preset="default">Default Ops</button>
        <button class="btn btn-sm ${curPreset==="debug"?"btn-primary":""}" data-preset="debug">Deep Debug</button>
        <button class="btn btn-sm ${curPreset==="costs"?"btn-primary":""}" data-preset="costs">Cost &amp; Storage</button>
        <button class="btn btn-sm ${S.editWidgets?"btn-primary":""}" id="btn-edit-widgets">${S.editWidgets?"Done Customizing":"Customize Widgets"}</button>
      </div>
      <span class="muted" style="font-size:11px">${S.editWidgets?"Drag headers or use arrows to reorder, resize 1/2/3 cols, toggle widgets.":"Shortcuts: 1-5 tabs · / search · p pause"}</span>
    </div>
    ${S.editWidgets ? `<div class="card-body row" style="padding-top:10px;padding-bottom:10px;background:var(--surface2);flex-direction:row">
      <span class="muted" style="font-size:11px;font-weight:600">Widgets:</span>
      ${S.widgets.map(w => `<button class="btn btn-sm ${w.visible?"pill-success":""}" data-wtoggle="${w.id}">${w.visible?"✓ ":"+ "}${esc(w.title)}</button>`).join("")}
      <button class="btn btn-sm" data-preset="default" style="margin-left:auto">Reset Layout</button>
    </div>` : ""}
    </div>
    <div class="wgrid">${visW.map((w, idx) => `
      <section class="card span-${w.span}" data-wcard="${w.id}" draggable="${S.editWidgets?"true":"false"}">
        <div class="card-hdr ${S.editWidgets?"drag-hdr":""}">
          <div class="row-nowrap">${S.editWidgets?'<span class="muted">⋮⋮</span>':""}<h3 class="card-title truncate">${esc(w.title)}</h3></div>
          <div class="row-nowrap" style="gap:5px">
            ${S.editWidgets ? `
              <button class="btn btn-xs" data-wmove="${w.id}:-1" ${idx===0?"disabled":""} title="Move left">←</button>
              <button class="btn btn-xs" data-wmove="${w.id}:1" ${idx===visW.length-1?"disabled":""} title="Move right">→</button>
              <button class="btn btn-xs mono" data-wspan="${w.id}" title="Cycle width">${w.span}/3</button>
              <button class="btn btn-xs" data-wtoggle="${w.id}" title="Hide widget">✕</button>
            ` : `<button class="btn btn-xs mono muted" data-wspan="${w.id}" title="Cycle width (1/2/3 cols)">${w.span} col</button>`}
          </div>
        </div>
        <div class="card-body">${renderWidgetContent(w.id)}</div>
      </section>
    `).join("")}</div>
  </div>`;
}

function renderAgentPane(w){
  if(!w) return `<div class="card"><div class="empty">No agent selected.</div></div>`;
  const u = getUsage(w.name);
  const tRows = ((S.snap && S.snap.turn_usage && S.snap.turn_usage[w.name]) || []);
  const msgCnt = workerMsgCount(w.name);
  const inspectCmd = `hivectl --swarm ${S.swarmId || "default"} inspect ${w.name}`;
  let body = "";
  if(S.agentSubTab === "output") body = renderAgentOutput(w, "480px");
  else if(S.agentSubTab === "board") body = renderBoard(w.name, "480px");
  else if(S.agentSubTab === "usage"){
    body = `<div class="space-y">
      <div class="kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(160px,1fr))">
        <div class="kpi"><div class="kpi-lbl">Agent Cost</div><div class="kpi-val num">${fmtUsd(u.cost_usd)}</div><div class="kpi-sub">${u.turns} logged turn${u.turns===1?"":"s"}</div></div>
        <div class="kpi"><div class="kpi-lbl">Output / Input</div><div class="kpi-val num">${fmtTok(u.output_tokens)}</div><div class="kpi-sub">${fmtTok(u.input_tokens)} uncached in</div></div>
        <div class="kpi"><div class="kpi-lbl">Cache Read / Write</div><div class="kpi-val num">${fmtTok(u.cache_read_tokens)}</div><div class="kpi-sub">${fmtTok(u.cache_write_tokens)} written</div></div>
      </div>
      <div class="tbl-wrap" data-scroll-id="tbl:turns:${esc(w.name)}"><table>
        <thead><tr><th>Turn</th><th>Model</th><th class="r">In</th><th class="r">Out</th><th class="r">Cache R</th><th class="r">Duration</th><th class="r">Exit</th><th class="r">Cost</th></tr></thead>
        <tbody>${tRows.length ? tRows.map(tr => `<tr>
          <td class="mono">#${tr.turn_no}</td><td class="mono muted">${esc(tr.model||"-")}</td>
          <td class="r num">${fmtTok(tr.input_tokens)}</td><td class="r num">${fmtTok(tr.output_tokens)}</td>
          <td class="r num muted">${fmtTok(tr.cache_read_tokens)}</td><td class="r num">${(Number(tr.duration_ms||0)/1000).toFixed(1)}s</td>
          <td class="r mono">${tr.exit_code}</td><td class="r num">${fmtUsd(tr.cost_usd)}</td>
        </tr>`).join("") : `<tr><td colspan="8"><div class="empty">No per-turn usage rows yet.</div></td></tr>`}</tbody>
      </table></div>
    </div>`;
  } else {
    const kvs = [
      ["Role", w.role || "builder", false],
      ["Manager", w.parent_worker || "(direct coordinator)", false],
      ["Runner / Model", `${w.runner} / ${w.model||"(default)"}`, false],
      ["State", w.state, false],
      ["Permission / Workspace", `${w.permission_mode} · ${w.workspace_mode}`, false],
      ["Git Branch", w.branch_name || "(inherits repo root)", Boolean(w.branch_name)],
      ["Workspace Path", w.workspace_path || "-", Boolean(w.workspace_path)],
      ["Session ID", w.session_id || "-", Boolean(w.session_id)],
      ["Turn / Stall Timeout", `${w.timeout_sec}s / ${w.stall_timeout_sec}s`, false],
      ["Allow Write", w.allow_write_json || "[]", false],
      ["Last Activity", w.last_activity_at || "-", false]
    ];
    body = `<div class="kv-grid">${kvs.map(([k,v,cp]) => `<div class="kv">
      <div class="kv-k"><span>${esc(k)}</span>${cp?`<button class="btn btn-xs btn-ghost" data-copy="${esc(v)}" data-copy-lbl="${esc(k)}">Copy</button>`:""}</div>
      <div class="kv-v mono">${esc(v)}</div>
    </div>`).join("")}</div>`;
  }
  return `<div class="card">
    <div class="card-hdr">
      <div class="row" style="gap:6px">
        <span class="mono" style="font-weight:700;font-size:14px">${esc(w.name)}</span>
        ${rolePill(w.role)}
        ${statePill(w.state)}
        ${w.parent_worker ? `<span class="pill mono">↳ ${esc(w.parent_worker)}</span>` : ""}
        <span class="mono muted" style="font-size:11.5px">${esc(w.runner)}/${esc(w.model||"-")}</span>
      </div>
      <div class="row" style="gap:6px">
        <span class="mono muted num" style="font-size:11.5px">${fmtUsd(u.cost_usd)}</span>
        <button class="btn btn-xs" data-copy="${esc(inspectCmd)}" data-copy-lbl="inspect cmd" title="${esc(inspectCmd)}">Copy CLI</button>
        ${w.workspace_mode === "share" ? `<button class="btn btn-xs" data-jump-review="${esc(w.name)}">Review Diff →</button>` : ""}
      </div>
    </div>
    ${w.task_summary ? `<div style="padding:8px 14px;border-bottom:1px solid var(--border-soft);background:color-mix(in srgb,var(--surface2) 45%,transparent);font-size:12px"><span class="muted">Task:</span> ${esc(w.task_summary)}</div>` : ""}
    <div style="display:flex;gap:4px;padding:0 12px;border-bottom:1px solid var(--border-soft);overflow-x:auto">
      ${[["output","Turn Output"],["board",`Board Thread (${msgCnt})`],["usage",`Turn Costs (${tRows.length})`],["config","Worktree & Limits"]].map(([k,l]) =>
        `<button class="tab ${S.agentSubTab===k?"active":""}" data-asub="${k}">${l}</button>`
      ).join("")}
    </div>
    <div class="card-body">${body}</div>
  </div>`;
}

function renderAgentsTab(){
  const vis = priorityWorkers(visibleWorkers());
  const selW = vis.find(w => w.name === S.selectedAgent) || vis[0];
  const secW = vis.find(w => w.name === S.secondAgent) || vis[1] || vis[0];
  if(S.agentsMode === "table"){
    return `<div class="card">
      <div class="card-hdr">
        <h3 class="card-title">All Agents — Sortable Table</h3>
        <button class="btn btn-sm btn-primary" data-amode="split">Back to Split Inspector</button>
      </div>
      <div class="card-body">${renderRoster(vis, selW ? selW.name : "", "pick-agent-open", false)}</div>
    </div>`;
  }
  const railList = sortedWorkers(S.stateFilter === "killed" ? ((S.snap && S.snap.workers) || []) : vis);
  const teamed = S.groupByTeam && S.sortBy === "state" && hasTeams(railList);
  const railItems = teamed ? groupWorkersByTeam(railList) : railList.map(w => ({w, nested:false, childCount:0}));
  return `<div class="split">
    <aside class="card">
      <div class="card-hdr">
        <h3 class="card-title">Agents (${railList.length})</h3>
        <div class="row" style="gap:5px">
          ${hasTeams(vis) ? `<button class="btn btn-xs ${S.groupByTeam?"btn-primary":""}" data-toggle-team title="Group under managers">${S.groupByTeam?"Teams":"Flat"}</button>` : ""}
          <button class="btn btn-xs" data-amode="table">Table</button>
        </div>
      </div>
      <div class="card-body fill-col" style="gap:8px">
        <input type="text" data-roster-search value="${esc(S.search)}" placeholder="Search agents, role, task..." style="width:100%;flex-shrink:0">
        <div class="row-nowrap" style="justify-content:space-between;flex-shrink:0">
          <span class="muted" style="font-size:11px">Sort:</span>
          <select data-sort-sel style="padding:3px 7px;font-size:11.5px">
            ${[["state","State"],["cost","Cost"],["turns","Turns"],["role","Role"],["name","Name"],["activity","Activity"]].map(([k,l]) =>
              `<option value="${k}" ${S.sortBy===k?"selected":""}>${l}</option>`
            ).join("")}
          </select>
        </div>
        <div class="scroll-fill space-y" data-scroll-id="rail:agents" style="gap:4px">
          ${railItems.length ? railItems.map(({w, nested}) => {
            const u = getUsage(w.name);
            const t = getActiveTurn(w.name);
            const last = getTurnEvents(w.name, t).slice(-1)[0];
            const dotCls = w.state==="working"?"dot-live":w.state==="waiting"?"dot-idle":w.state==="stopped"?"dot-warn":"dot-muted";
            return `<div class="${nested?"team-child":""}">
              <button class="agent-btn ${selW&&w.name===selW.name?"sel":""}" data-pick-agent="${esc(w.name)}">
                <div class="row-nowrap" style="justify-content:space-between;width:100%">
                  <span class="mono truncate" style="font-weight:700">${esc(w.name)}</span>
                  <span class="dot ${dotCls}"></span>
                </div>
                <div class="row-nowrap" style="justify-content:space-between;width:100%;gap:6px">
                  <div class="row-nowrap" style="gap:4px">${rolePill(w.role)}<span class="mono muted" style="font-size:11px">${esc(w.model||w.runner)} · T${Number(w.turn_count||0)}</span></div>
                  <span class="mono muted num nowrap" style="font-size:11px">${fmtUsd(u.cost_usd)}</span>
                </div>
                ${last ? `<div class="muted truncate" style="font-size:11px;width:100%">${esc(last.summary)}</div>` : (w.task_summary ? `<div class="muted truncate" style="font-size:11px;width:100%">${esc(w.task_summary)}</div>` : "")}
              </button>
            </div>`;
          }).join("") : `<div class="empty">No agents visible.</div>`}
        </div>
      </div>
    </aside>
    <div class="space-y">
      <div class="card"><div class="card-hdr">
        <div class="row">
          <span style="font-weight:600">Isolated Per-Agent Workspace</span>
          <span class="muted" style="font-size:11px">Zero cross-agent log clumping</span>
        </div>
        <div class="row">
          ${vis.length > 1 ? `
            <label class="btn btn-sm"><input id="chk-compare" type="checkbox" ${S.compareMode?"checked":""}> Side-by-Side Compare</label>
            ${S.compareMode ? `<select id="sel-second">${vis.map(w => `<option value="${esc(w.name)}" ${secW&&w.name===secW.name?"selected":""}>Right: ${esc(w.name)}</option>`).join("")}</select>` : ""}
          ` : ""}
        </div>
      </div></div>
      ${S.compareMode ? `<div class="compare-grid">${renderAgentPane(selW)}${renderAgentPane(secW)}</div>` : renderAgentPane(selW)}
    </div>
  </div>`;
}

function renderBoardTab(){
  const edges = {};
  for(const m of S.messages){
    for(const tg of (m.mentions||[])){
      const k = `${m.sender} → @${tg}`;
      if(!edges[k]) edges[k] = {count: 0, target: tg, sender: m.sender};
      edges[k].count++;
    }
  }
  const edgeRows = Object.entries(edges).sort((a,b) => b[1].count - a[1].count);
  return `<div class="wgrid">
    <div class="card span-2" data-wcard="board-main">
      <div class="card-hdr"><h3 class="card-title">Board Timeline</h3><span class="mono muted" style="font-size:11px">head_seq=${S.snap?S.snap.head_seq:0}</span></div>
      <div class="card-body">${renderBoard(undefined, "")}</div>
    </div>
    <div class="card span-1" data-wcard="board-edges">
      <div class="card-hdr"><h3 class="card-title">@Mention Edges</h3><span class="muted" style="font-size:11px">Click to filter</span></div>
      <div class="card-body">
        <div class="scroll-fill space-y" data-scroll-id="list:edges" style="gap:6px">
          ${edgeRows.length ? edgeRows.map(([k,info]) => {
            const pick = info.target !== "all" && info.target !== "coordinator" ? info.target : info.sender;
            return `<button class="ev" data-bfilter="${esc(pick)}" style="display:flex;justify-content:space-between;align-items:center;width:100%;text-align:left">
              <span class="mono truncate">${esc(k)}</span><span class="pill pill-primary mono">${info.count}</span>
            </button>`;
          }).join("") : `<div class="empty">No @mentions yet.</div>`}
        </div>
      </div>
    </div>
  </div>`;
}

function renderStorageTab(){
  const ws = ((S.snap && S.snap.workers) || []).slice().sort((a,b) => getUsage(b.name).cost_usd - getUsage(a.name).cost_usd);
  return `<div class="space-y">
    <div class="wgrid">
      <div class="card span-1" data-wcard="storage-costs">
        <div class="card-hdr"><h3 class="card-title">Current Swarm Cost Breakdown</h3></div>
        <div class="card-body">${renderCostBars()}</div>
      </div>
      <div class="card span-2" data-wcard="storage-usage">
        <div class="card-hdr"><h3 class="card-title">Token &amp; Cache Efficiency (worker_usage_totals)</h3></div>
        <div class="card-body"><div class="tbl-wrap" data-scroll-id="tbl:usage"><table>
          <thead><tr><th>Agent</th><th>Role</th><th class="r">Turns</th><th class="r">In</th><th class="r">Out</th><th class="r">Cache R/W</th><th class="r">Duration</th><th class="r">Cost</th></tr></thead>
          <tbody>${ws.length ? ws.map(w => {
            const u = getUsage(w.name);
            return `<tr class="clickable" data-jump-agent="${esc(w.name)}">
              <td class="mono" style="font-weight:600">${esc(w.name)}</td>
              <td>${rolePill(w.role)}</td>
              <td class="r num">${u.turns}</td>
              <td class="r num">${fmtTok(u.input_tokens)}</td><td class="r num">${fmtTok(u.output_tokens)}</td>
              <td class="r num muted">${fmtTok(u.cache_read_tokens)} / ${fmtTok(u.cache_write_tokens)}</td>
              <td class="r num muted">${(Number(u.duration_ms||0)/1000).toFixed(1)}s</td>
              <td class="r num" style="font-weight:600">${fmtUsd(u.cost_usd)}</td>
            </tr>`;
          }).join("") : `<tr><td colspan="8"><div class="empty">No workers in current swarm.</div></td></tr>`}</tbody>
        </table></div></div>
      </div>
    </div>
    <div class="card">
      <div class="card-hdr">
        <div class="row">
          <h3 class="card-title">Repo-Wide Swarms &amp; Local Storage (.hive/)</h3>
          <span class="pill ${S.swarmsInfo.git_excluded?"pill-success":"pill-warning"}">${S.swarmsInfo.git_excluded?"Local-only (.git/info/exclude)":"Check .git/info/exclude"}</span>
        </div>
        <span class="muted" style="font-size:11px">Turn logs auto-cap at 20 turns/agent · Delete removes inactive, worktree-free swarms</span>
      </div>
      <div class="card-body">${renderSwarmsTable(false)}</div>
    </div>
  </div>`;
}

function renderDiffLines(diffText){
  if(!diffText) return `<div class="empty">No diff hunks to display.</div>`;
  const lines = String(diffText).split("\n");
  return `<div class="diff-box" data-scroll-id="diff:review">${lines.map(ln => {
    let cls = "diff-line";
    if(ln.startsWith("diff --git ") || ln.startsWith("--- ") || ln.startsWith("+++ ") || ln.startsWith("index ")) cls += " diff-hdr";
    else if(ln.startsWith("@@")) cls += " diff-hunk";
    else if(ln.startsWith("+")) cls += " diff-add";
    else if(ln.startsWith("-")) cls += " diff-del";
    return `<div class="${cls}">${esc(ln || " ")}</div>`;
  }).join("")}</div>`;
}

function renderReviewTab(){
  const d = S.reviewData;
  const showK = reviewShowKilled();
  const allWorkers = sortReviewWorkers(((d && d.workers) || []).filter(w => showK || w.state !== "killed"), S.reviewSort);
  const snapCount = allWorkers.filter(w => hasReviewOutput(w)).length;
  const vis = sortReviewWorkers(filterReviewWorkers((d && d.workers) || [], S.reviewSearch), S.reviewSort);
  const sel = vis.find(w => w.name === S.reviewSelectedWorker) || vis[0] || null;
  const hdr = `<div class="card"><div class="card-hdr">
    <div class="row">
      <h3 class="card-title">Code Review (Read-Only)</h3>
      ${d ? `<span class="pill mono">v${Number(d.user_version||0)} · ${snapCount}/${allWorkers.length} with diff</span>` : ""}
    </div>
    <div class="row" style="gap:6px">
      <select data-review-sort aria-label="Sort review workers">
        <option value="priority" ${S.reviewSort==="priority"?"selected":""}>Sort: Priority</option>
        <option value="recent" ${S.reviewSort==="recent"?"selected":""}>Sort: Recent</option>
        <option value="changes" ${S.reviewSort==="changes"?"selected":""}>Sort: Changes</option>
        <option value="name" ${S.reviewSort==="name"?"selected":""}>Sort: Name</option>
      </select>
      <button class="btn btn-sm ${S.reviewWithDiffsOnly?"btn-primary":""}" data-review-diffs-toggle>
        ${S.reviewWithDiffsOnly ? `With Diffs Only (${snapCount})` : `All Workers (${allWorkers.length})`}
      </button>
      <button class="btn btn-sm ${S.reviewFlaggedOnly?"btn-primary":""}" data-review-flagged-toggle>
        ${S.reviewFlaggedOnly ? "Flagged Only: ON" : "Flagged Only: OFF"}
      </button>
    </div>
  </div></div>`;
  if(S.reviewError){
    return `<div class="space-y">${hdr}<div class="banner pill-error"><span>Failed to load reviews: ${esc(S.reviewError)}</span></div></div>`;
  }
  if(!d){
    return `<div class="space-y">${hdr}<div class="card"><div class="empty">Loading review snapshots...</div></div></div>`;
  }
  if(Number(d.user_version||0) < 3){
    return `<div class="space-y">${hdr}<div class="card"><div class="empty">Review snapshots require a v3 swarm database (current: v${Number(d.user_version||0)}).</div></div></div>`;
  }
  if(!allWorkers.length){
    const msg = S.reviewFlaggedOnly
      ? "No flagged items found. Toggle Flagged Only off to view all workers."
      : "No workers or review snapshots recorded in this swarm yet.";
    return `<div class="space-y">${hdr}<div class="card"><div class="empty">${esc(msg)}</div></div></div>`;
  }
  const railHtml = `<aside class="card">
    <div class="card-hdr"><h3 class="card-title">Workers (${vis.length})</h3></div>
    <div class="card-body fill-col" style="gap:8px">
      <input type="text" data-review-search value="${esc(S.reviewSearch)}" placeholder="Filter worker, role, task..." style="width:100%;flex-shrink:0">
      <div class="scroll-fill space-y" data-scroll-id="rail:review" style="gap:6px">
        ${vis.length ? vis.map(w => {
          const sn = w.snapshot;
          const fc = w.flag_counts || {};
          const fCount = sn ? (sn.files || []).length : 0;
          const cCount = sn ? Number(sn.commit_count || 0) : 0;
          return `<button class="agent-btn ${sel&&w.name===sel.name?"sel":""}" data-review-worker="${esc(w.name)}">
            <div class="row-nowrap" style="justify-content:space-between;width:100%">
              <span class="mono truncate" style="font-weight:700">${esc(w.name)}</span>
              ${statePill(w.state)}
            </div>
            <div class="row" style="gap:4px">
              ${rolePill(w.role)}
              ${w.parent_worker ? `<span class="pill mono">↳ ${esc(w.parent_worker)}</span>` : ""}
            </div>
            ${w.task_summary ? `<div class="muted clamp2" style="font-size:11px;width:100%">${esc(w.task_summary)}</div>` : ""}
            <div class="row-nowrap muted mono" style="justify-content:space-between;width:100%;font-size:11px">
              <span class="truncate">${esc(w.branch_name || w.workspace_mode || "-")}</span>
              <span class="nowrap">${sn ? `${cCount}c · ${fCount}f` : "no snap"}</span>
            </div>
            ${(fc.blocker||fc.warn||fc.note) ? `<div class="row" style="gap:4px">
              ${fc.blocker ? sevBadge("blocker", fc.blocker) : ""}
              ${fc.warn ? sevBadge("warn", fc.warn) : ""}
              ${fc.note ? sevBadge("note", fc.note) : ""}
            </div>` : ""}
          </button>`;
        }).join("") : `<div class="empty">No matching workers.</div>`}
      </div>
    </div>
  </aside>`;

  let detailHtml = `<div class="card"><div class="empty">Select a worker to inspect review details.</div></div>`;
  if(sel){
    const sn = sel.snapshot;
    const turns = sel.available_turns || [];
    const activeTurn = sn ? (S.reviewSelectedTurn[sel.name] ?? sn.turn_no) : null;
    const key = sn ? reviewDiffKey(S.swarmId, sel.name, activeTurn, S.reviewFlaggedOnly, reviewSnapSig(sel), reviewFlagSig(sel)) : "";
    const diffRes = key ? S.reviewDiffCache[key] : null;
    const flags = (diffRes && diffRes.flags) || sel.flags || [];
    const files = (diffRes && diffRes.files) || (sn && sn.files) || [];
    const commits = (sn && sn.commits) || [];
    const isLoading = Boolean(key && S.reviewDiffLoading === key);

    detailHtml = `<div class="space-y">
      <div class="card"><div class="card-hdr">
        <div class="row" style="gap:6px">
          <span class="mono" style="font-weight:700;font-size:14px">${esc(sel.name)}</span>
          ${rolePill(sel.role)}
          ${sel.parent_worker ? `<span class="pill mono">↳ ${esc(sel.parent_worker)}</span>` : ""}
          ${sel.branch_name ? `<span class="pill mono">${esc(sel.branch_name)}</span>` : ""}
          ${sn && sn.capture_source === "branch_fallback" ? `<span class="pill mono pill-warn" data-capture-source="branch_fallback">branch_fallback</span>` : ""}
        </div>
        <div class="row" style="gap:6px">
          <button class="btn btn-xs" data-jump-agent="${esc(sel.name)}">Inspect Logs →</button>
          ${turns.length ? `<select data-review-turn="${esc(sel.name)}">${turns.slice().reverse().map(t =>
            `<option value="${t}" ${t===activeTurn?"selected":""}>Turn #${t}</option>`
          ).join("")}</select>` : ""}
        </div>
      </div>
      ${sel.task_summary ? `<div style="padding:8px 14px;border-bottom:1px solid var(--border-soft);background:color-mix(in srgb,var(--surface2) 45%,transparent);font-size:12px"><span class="muted">Task:</span> ${esc(sel.task_summary)}</div>` : ""}
      <div class="card-body space-y">
        ${!sn ? `<div class="empty">No review snapshot captured for this worker (${esc(sel.workspace_mode||"inherit")} mode or no completed turns yet).</div>` : `
          ${sn.warning ? `<div class="banner pill-warning" data-review-warning style="margin:0"><span>${esc(sn.warning)}</span></div>` : ""}
          ${diffRes && diffRes.truncated ? `<div class="banner pill-warning" style="margin:0"><span>Snapshot diff was truncated to stay within review capture bounds.</span></div>` : ""}
          ${flags.length ? `<div class="space-y" style="gap:6px">
            <div class="card-title">Reviewer Flags (${flags.length})</div>
            ${flags.map(fl => {
              const loc = fl.file_path ? `${fl.file_path}${fl.line_start?":"+fl.line_start+(fl.line_end&&fl.line_end!==fl.line_start?"-"+fl.line_end:""):""}` : "worker-wide";
              const fCls = fl.severity === "blocker" ? "flag-blocker" : fl.severity === "warn" ? "flag-warn" : "flag-note";
              return `<div class="ev ${fCls}">
                <div class="ev-hdr">
                  <div class="row-nowrap" style="gap:6px">${sevBadge(fl.severity)}<span class="mono truncate">${esc(loc)}</span></div>
                  <div class="row-nowrap" style="gap:6px">
                    <span class="mono muted nowrap" style="font-size:11px">by ${esc(fl.reviewer_name||"reviewer")} · T${Number(fl.turn_no||0)}</span>
                    <button class="btn btn-xs btn-ghost nowrap" data-copy="${esc(loc)}" data-copy-lbl="location">Copy</button>
                  </div>
                </div>
                <div class="ev-body">${esc(fl.summary)}</div>
              </div>`;
            }).join("")}
          </div>` : `<div class="muted" style="font-size:12px">No reviewer flags for this snapshot.</div>`}

          <div class="space-y" style="gap:6px">
            <div class="card-title">Commits (${commits.length})</div>
            ${commits.length ? `<div class="tbl-wrap" style="flex:none"><table>
              <thead><tr><th>SHA</th><th>Subject</th><th>Author Time</th></tr></thead>
              <tbody>${commits.map(c => `<tr>
                <td class="mono">${esc(String(c.sha||"").slice(0,7))}</td>
                <td>${esc(c.subject||"")}</td>
                <td class="mono muted" data-rel-iso="${esc(c.author_time||"")}" title="${esc(c.author_time||"")}">${fmtRelTime(c.author_time)}</td>
              </tr>`).join("")}</tbody>
            </table></div>` : `<div class="muted" style="font-size:12px">No commits recorded (uncommitted/empty).</div>`}
          </div>

          <div class="space-y" style="gap:6px">
            <div class="card-title">Changed Files (${files.length})</div>
            ${files.length ? `<div class="tbl-wrap" style="flex:none"><table>
              <thead><tr><th>Path</th><th class="r">+ / -</th><th>Flags</th></tr></thead>
              <tbody>${files.map(f => `<tr>
                <td class="mono">${esc(f.path)}</td>
                <td class="r mono num">${f.binary ? "binary" : `<span style="color:var(--success)">+${Number(f.added||0)}</span> / <span style="color:var(--error)">-${Number(f.deleted||0)}</span>`}</td>
                <td>${[f.binary?"binary":"", f.untracked?"untracked":"", f.truncated?"truncated":""].filter(Boolean).map(t => `<span class="pill">${esc(t)}</span>`).join(" ") || "-"}</td>
              </tr>`).join("")}</tbody>
            </table></div>` : `<div class="muted" style="font-size:12px">No changed files.</div>`}
          </div>

          <div class="space-y" style="gap:6px">
            <div class="row" style="justify-content:space-between">
              <div class="card-title">Unified Diff ${diffRes ? `(${fmtBytes(diffRes.diff_bytes)})` : ""}</div>
              <div class="row" style="gap:6px">
                ${isLoading ? `<span class="muted" style="font-size:11px">Loading diff...</span>` : ""}
                ${diffRes && diffRes.diff ? `<button class="btn btn-xs" data-copy="${esc(diffRes.diff)}" data-copy-lbl="diff">Copy Diff</button>` : ""}
              </div>
            </div>
            ${S.reviewDiffError ? `<div class="banner pill-error" style="margin:0">${esc(S.reviewDiffError)}</div>` :
              diffRes ? renderDiffLines(diffRes.diff) : `<div class="empty">${isLoading ? "Loading diff..." : "Diff not loaded yet."}</div>`}
          </div>
        `}
      </div></div>
    </div>`;
  }
  return `<div class="space-y">${hdr}<div class="split">${railHtml}${detailHtml}</div></div>`;
}

function renderModal(){
  const root = document.getElementById("modal-root");
  if(!S.deleteModal){ root.innerHTML = ""; return; }
  const sw = S.deleteModal;
  root.innerHTML = `<div class="modal-bg">
    <div class="modal space-y">
      <div style="font-size:15px;font-weight:700">Delete old swarm <span class="mono">${esc(sw.swarm_id)}</span>?</div>
      <div class="muted" style="font-size:12px;line-height:1.5">
        This permanently removes <span class="mono">.hive/${esc(sw.swarm_id)}/</span> from your local disk
        (${fmtBytes(sw.db_size_bytes)} DB, ${sw.log_files_count} turn logs / ${fmtBytes(sw.log_size_bytes)}).
        Active swarms and uncleaned git worktrees are blocked by the server.
      </div>
      ${S.deleteErr ? `<div class="banner pill-error" style="margin:0">${esc(S.deleteErr)}</div>` : ""}
      <div class="row" style="justify-content:flex-end">
        <button class="btn" id="btn-del-cancel" ${S.deleteBusy?"disabled":""}>Cancel</button>
        <button class="btn btn-danger" id="btn-del-confirm" ${S.deleteBusy?"disabled":""}>${S.deleteBusy?"Deleting...":"Delete Permanently"}</button>
      </div>
    </div>
  </div>`;
  document.getElementById("btn-del-cancel").onclick = () => { S.deleteModal = null; S.deleteErr = ""; renderModal(); };
  document.getElementById("btn-del-confirm").onclick = confirmDeleteSwarm;
}

function captureScrolls(){
  const saved = {winX: window.scrollX || 0, winY: window.scrollY || 0, els: {}};
  document.querySelectorAll("[data-scroll-id]").forEach(el => {
    const id = el.dataset.scrollId;
    if(!id) return;
    const atBottom = (el.scrollHeight - el.clientHeight - el.scrollTop) <= 18;
    saved.els[id] = {top: el.scrollTop, left: el.scrollLeft, height: el.scrollHeight, atBottom, mode: el.dataset.scrollMode || "exact"};
  });
  return saved;
}

function restoreScrolls(saved){
  if(!saved) return;
  document.querySelectorAll("[data-scroll-id]").forEach(el => {
    const st = saved.els[el.dataset.scrollId];
    if(!st) return;
    el.scrollLeft = st.left;
    if(st.mode === "bottom" && st.atBottom && st.top > 0){
      el.scrollTop = el.scrollHeight;
    } else if(st.mode === "prepend" && st.top > 0 && el.scrollHeight > st.height){
      el.scrollTop = st.top + (el.scrollHeight - st.height);
    } else {
      el.scrollTop = st.top;
    }
  });
  if(saved.winX || saved.winY) window.scrollTo(saved.winX, saved.winY);
}

function render(){
  const savedScrolls = captureScrolls();
  const sel = document.getElementById("swarm-sel");
  const groups = {active:[], idle:[], archived:[], v1_unmigrated:[]};
  for(const sw of (S.swarmsInfo.swarms || [])){ (groups[sw.status] || groups.archived).push(sw); }
  const labels = {active:"Active", idle:"Idle", archived:"Archived", v1_unmigrated:"Unmigrated v1"};
  const repoPrefix = S.swarmsInfo.repo_name ? S.swarmsInfo.repo_name + " / " : "";
  const htmlOpts = Object.entries(groups).filter(([,a]) => a.length).map(([k,arr]) =>
    `<optgroup label="${labels[k]}">${arr.map(sw => {
      const lbl = sw.title ? `${sw.swarm_id} — ${sw.title}` : `${repoPrefix}${sw.swarm_id}`;
      return `<option value="${esc(sw.swarm_id)}" ${sw.swarm_id===S.swarmId?"selected":""}>${esc(lbl)} (${sw.worker_counts?sw.worker_counts.total:0}w)</option>`;
    }).join("")}</optgroup>`
  ).join("") || `<option value="">(no swarms)</option>`;
  if(htmlOpts !== lastSwarmOptsHtml){
    sel.innerHTML = htmlOpts;
    lastSwarmOptsHtml = htmlOpts;
  }
  if(sel.value !== S.swarmId) sel.value = S.swarmId;

  const meta = (S.snap && S.snap.meta) || {};
  const verEl = document.getElementById("hdr-ver");
  if(verEl){ verEl.textContent = S.swarmsInfo.version ? "v" + S.swarmsInfo.version : ""; verEl.style.display = S.swarmsInfo.version ? "" : "none"; }
  const fallbackName = S.swarmId ? (repoPrefix + S.swarmId) : (S.swarmsInfo.repo_name || "");
  document.getElementById("hdr-title").textContent = meta.title ? "— " + meta.title : (fallbackName ? "— " + fallbackName : "");
  const hyg = document.getElementById("hdr-hygiene");
  hyg.textContent = S.swarmsInfo.git_excluded ? "local-only" : "untracked check";
  hyg.className = "pill " + (S.swarmsInfo.git_excluded ? "pill-success" : "pill-warning");
  document.getElementById("chk-killed").checked = S.showKilled;
  document.getElementById("btn-poll").textContent = S.polling ? "Pause" : "Resume";
  document.getElementById("live-dot").className = "dot " + (S.polling ? "dot-live" : "dot-muted");
  document.getElementById("tab-meta").textContent = S.swarmId ? `${repoPrefix}.hive/${S.swarmId} · head_seq=${S.snap?S.snap.head_seq:0}` : "No swarm selected";

  document.querySelectorAll("#main-tabs .tab").forEach(b => b.classList.toggle("active", b.dataset.tab === S.tab));

  const root = document.getElementById("root");
  if(!S.swarmId){
    root.innerHTML = `<div class="card"><div class="empty">No swarms found in this repository. Run <span class="mono">hivectl --swarm &lt;project-slug&gt; init --title "..."</span> to start one.</div></div>`;
  } else if(S.snapError && S.tab !== "storage"){
    root.innerHTML = `<div class="space-y">
      <div class="banner pill-error"><span>Cannot read swarm <span class="mono">${esc(S.swarmId)}</span>: ${esc(S.snapError)}</span>
      <button class="btn btn-sm" data-goto-storage>Open Storage Manager</button></div>
      ${renderStorageTab()}
    </div>`;
  } else {
    const resumeCmd = `hivectl --swarm ${S.swarmId} resume`;
    const rl = meta.rate_limited_at ? `<div class="banner pill-warning"><span><strong>Rate-Limited:</strong> ${esc(meta.rate_limit_reason||"paused")}</span><div class="row"><span class="mono">${esc(resumeCmd)}</span><button class="btn btn-xs" data-copy="${esc(resumeCmd)}" data-copy-lbl="resume cmd">Copy</button></div></div>` : "";
    let view = "";
    if(S.tab === "overview") view = renderOverviewTab();
    else if(S.tab === "agents") view = renderAgentsTab();
    else if(S.tab === "board") view = renderBoardTab();
    else if(S.tab === "review") view = renderReviewTab();
    else view = renderStorageTab();
    root.innerHTML = rl + view;
  }
  restoreScrolls(savedScrolls);
  bindEvents();
  renderModal();
}

function bindEvents(){
  document.querySelectorAll("[data-copy]").forEach(el => {
    el.onclick = e => { e.stopPropagation(); copyText(el.dataset.copy, el.dataset.copyLbl || ""); };
  });
  document.querySelectorAll("[data-sort]").forEach(el => {
    el.onclick = () => { const c = el.dataset.sort; if(S.sortBy===c) S.sortDir = S.sortDir==="asc"?"desc":"asc"; else { S.sortBy=c; S.sortDir="asc"; } render(); };
  });
  document.querySelectorAll("[data-sort-sel]").forEach(el => { el.onchange = () => { S.sortBy = el.value; render(); }; });
  document.querySelectorAll("[data-roster-search]").forEach(el => {
    el.oninput = e => { const p = e.target.selectionStart; S.search = e.target.value; render(); const n = document.querySelector("[data-roster-search]"); if(n){ n.focus(); n.setSelectionRange(p,p); } };
  });
  document.querySelectorAll("[data-st-filter]").forEach(el => { el.onclick = () => { S.stateFilter = el.dataset.stFilter; render(); }; });
  document.querySelectorAll("[data-role-filter]").forEach(el => { el.onchange = () => { S.roleFilter = el.value; render(); }; });
  document.querySelectorAll("[data-toggle-team]").forEach(el => { el.onclick = () => { S.groupByTeam = !S.groupByTeam; render(); }; });
  document.querySelectorAll("[data-kind]").forEach(el => { el.onclick = () => { S.kindFilter = el.dataset.kind; render(); }; });
  document.querySelectorAll("[data-toggle-raw]").forEach(el => { el.onclick = () => { S.rawMode = !S.rawMode; render(); }; });
  document.querySelectorAll("[data-bfilter]").forEach(el => { el.onclick = () => { S.boardFilter = el.dataset.bfilter; render(); }; });
  document.querySelectorAll("[data-bfilter-sel]").forEach(el => { el.onchange = () => { S.boardFilter = el.value; render(); }; });
  document.querySelectorAll("[data-board-search]").forEach(el => {
    el.oninput = e => { const p = e.target.selectionStart; S.boardSearch = e.target.value; render(); const n = document.querySelector("[data-board-search]"); if(n){ n.focus(); n.setSelectionRange(p,p); } };
  });
  document.querySelectorAll("[data-turn-sel]").forEach(el => {
    el.onchange = () => { const w = el.dataset.turnSel, t = Number(el.value); S.selectedTurn[w] = t; render(); fetchTurnLogs(w, t); };
  });
  document.querySelectorAll("[data-w-focus]").forEach(el => { el.onclick = () => { S.focusWidgetAgent = el.dataset.wFocus; render(); }; });
  document.querySelectorAll("[data-w-focus-sel]").forEach(el => { el.onchange = () => { S.focusWidgetAgent = el.value; render(); }; });
  document.querySelectorAll("[data-jump-agent]").forEach(el => {
    el.onclick = e => { e.stopPropagation(); S.selectedAgent = el.dataset.jumpAgent; S.tab = "agents"; S.agentsMode = "split"; render(); };
  });
  document.querySelectorAll("[data-jump-review]").forEach(el => {
    el.onclick = e => { e.stopPropagation(); S.reviewSelectedWorker = el.dataset.jumpReview; S.tab = "review"; render(); fetchReviews(); };
  });
  document.querySelectorAll("[data-pick-agent]").forEach(el => { el.onclick = () => { S.selectedAgent = el.dataset.pickAgent; render(); }; });
  document.querySelectorAll("[data-pick-agent-open]").forEach(el => { el.onclick = () => { S.selectedAgent = el.dataset.pickAgentOpen; S.agentsMode = "split"; render(); }; });
  document.querySelectorAll("[data-amode]").forEach(el => { el.onclick = () => { S.agentsMode = el.dataset.amode; render(); }; });
  document.querySelectorAll("[data-asub]").forEach(el => { el.onclick = () => { S.agentSubTab = el.dataset.asub; render(); }; });
  document.querySelectorAll("[data-open-swarm]").forEach(el => { el.onclick = () => { S.swarmId = el.dataset.openSwarm; resetSwarmCursors(); poll(); }; });
  document.querySelectorAll("[data-del-swarm]").forEach(el => {
    el.onclick = () => { const sw = (S.swarmsInfo.swarms||[]).find(x => x.swarm_id === el.dataset.delSwarm); if(sw && sw.can_delete){ S.deleteModal = sw; S.deleteErr = ""; renderModal(); } };
  });
  document.querySelectorAll("[data-goto-storage]").forEach(el => { el.onclick = () => { S.tab = "storage"; render(); }; });
  document.querySelectorAll("[data-review-flagged-toggle]").forEach(el => {
    el.onclick = () => { S.reviewFlaggedOnly = !S.reviewFlaggedOnly; fetchReviews(); };
  });
  document.querySelectorAll("[data-review-diffs-toggle]").forEach(el => {
    el.onclick = () => { S.reviewWithDiffsOnly = !S.reviewWithDiffsOnly; render(); fetchReviewDiffIfNeeded(); };
  });
  document.querySelectorAll("[data-review-sort]").forEach(el => {
    el.onchange = () => { S.reviewSort = el.value || "priority"; render(); fetchReviewDiffIfNeeded(); };
  });
  document.querySelectorAll("[data-review-worker]").forEach(el => {
    el.onclick = () => { S.reviewSelectedWorker = el.dataset.reviewWorker; S.reviewDiffError = ""; render(); fetchReviewDiffIfNeeded(); };
  });
  document.querySelectorAll("[data-review-turn]").forEach(el => {
    el.onchange = () => { S.reviewSelectedTurn[el.dataset.reviewTurn] = Number(el.value); S.reviewDiffError = ""; render(); fetchReviewDiffIfNeeded(); };
  });
  document.querySelectorAll("[data-review-search]").forEach(el => {
    el.oninput = e => {
      const p = e.target.selectionStart;
      S.reviewSearch = e.target.value;
      const vis = sortReviewWorkers(filterReviewWorkers((S.reviewData && S.reviewData.workers) || [], S.reviewSearch), S.reviewSort);
      if(vis.length && !vis.some(w => w.name === S.reviewSelectedWorker)){
        S.reviewSelectedWorker = vis[0].name;
        S.reviewDiffError = "";
      }
      render();
      fetchReviewDiffIfNeeded();
      const n = document.querySelector("[data-review-search]");
      if(n){ n.focus(); n.setSelectionRange(p,p); }
    };
  });

  const cmp = document.getElementById("chk-compare");
  if(cmp) cmp.onchange = () => { S.compareMode = cmp.checked; render(); };
  const sec = document.getElementById("sel-second");
  if(sec) sec.onchange = () => { S.secondAgent = sec.value; render(); };

  const editBtn = document.getElementById("btn-edit-widgets");
  if(editBtn) editBtn.onclick = () => { S.editWidgets = !S.editWidgets; render(); };
  document.querySelectorAll("[data-preset]").forEach(el => {
    el.onclick = () => { S.widgets = PRESETS[el.dataset.preset].map(x => ({...x})); saveWidgets(); showToast(`Applied ${el.dataset.preset} layout`); render(); };
  });
  document.querySelectorAll("[data-wtoggle]").forEach(el => {
    el.onclick = () => { const w = S.widgets.find(x => x.id === el.dataset.wtoggle); if(w){ w.visible = !w.visible; saveWidgets(); render(); } };
  });
  document.querySelectorAll("[data-wspan]").forEach(el => {
    el.onclick = () => { const w = S.widgets.find(x => x.id === el.dataset.wspan); if(w){ w.span = w.span===1?2:w.span===2?3:1; saveWidgets(); render(); } };
  });
  document.querySelectorAll("[data-wmove]").forEach(el => {
    el.onclick = () => {
      const [id, dStr] = el.dataset.wmove.split(":"); const vis = S.widgets.filter(x => x.visible);
      const pos = vis.findIndex(x => x.id === id); const tgt = vis[pos + Number(dStr)];
      if(!tgt) return;
      const i1 = S.widgets.findIndex(x => x.id === id), i2 = S.widgets.findIndex(x => x.id === tgt.id);
      [S.widgets[i1], S.widgets[i2]] = [S.widgets[i2], S.widgets[i1]]; saveWidgets(); render();
    };
  });
  if(S.tab === "overview" && S.editWidgets){
    document.querySelectorAll("[data-wcard]").forEach(card => {
      card.ondragstart = () => { S.dragId = card.dataset.wcard; card.classList.add("w-drag"); };
      card.ondragend = () => { S.dragId = null; card.classList.remove("w-drag"); document.querySelectorAll(".w-over").forEach(x => x.classList.remove("w-over")); };
      card.ondragover = e => { e.preventDefault(); card.classList.add("w-over"); };
      card.ondragleave = () => card.classList.remove("w-over");
      card.ondrop = e => {
        e.preventDefault(); const fId = S.dragId, tId = card.dataset.wcard;
        if(!fId || fId === tId) return;
        const i1 = S.widgets.findIndex(x => x.id === fId), i2 = S.widgets.findIndex(x => x.id === tId);
        const [m] = S.widgets.splice(i1, 1); S.widgets.splice(i2, 0, m); saveWidgets(); render();
      };
    });
  }
}

document.querySelectorAll("#main-tabs .tab").forEach(b => { b.onclick = () => { S.tab = b.dataset.tab; render(); if(S.tab === "review") fetchReviews(); }; });
document.getElementById("swarm-sel").onchange = e => { S.swarmId = e.target.value; resetSwarmCursors(); poll(); };
document.getElementById("chk-killed").onchange = e => { S.showKilled = e.target.checked; render(); };
document.getElementById("btn-poll").onclick = () => { S.polling = !S.polling; render(); };
document.getElementById("btn-theme").onclick = () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(cur === "light" ? "dark" : "light");
};
document.addEventListener("keydown", e => {
  if(e.metaKey || e.ctrlKey || e.altKey) return;
  const tag = (e.target && e.target.tagName || "").toLowerCase();
  if(tag === "input" || tag === "textarea" || tag === "select"){
    if(e.key === "Escape") e.target.blur();
    return;
  }
  const tabMap = {"1":"overview","2":"agents","3":"board","4":"storage","5":"review"};
  if(tabMap[e.key]){
    S.tab = tabMap[e.key]; render(); if(S.tab === "review") fetchReviews();
  } else if(e.key === "/"){
    const inp = document.querySelector("[data-roster-search],[data-board-search],[data-review-search]");
    if(inp){ e.preventDefault(); inp.focus(); }
  } else if(e.key === "p"){
    S.polling = !S.polling; render(); showToast(S.polling ? "Live polling resumed" : "Live polling paused");
  } else if(e.key === "Escape" && S.deleteModal){
    S.deleteModal = null; S.deleteErr = ""; renderModal();
  }
});

poll();
setInterval(() => { if(S.polling) poll(); }, 500);
</script>
</body>
</html>
"""
