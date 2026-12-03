"""Zero-dependency single-file HTML/CSS/JS SPA for `hivectl ui` (v3 hybrid layout)."""
from __future__ import annotations

SPA_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hive UI</title>
<style>
:root{
  --bg:#0d1117;--surface:#161b22;--surface2:#1c2128;--border:#30363d;--border-soft:#21262d;
  --fg:#e6edf3;--muted:#8b949e;--primary:#58a6ff;--primary-fg:#0d1117;
  --success:#3fb950;--warning:#d29922;--error:#f85149;--accent:#21262d;
  --c1:#58a6ff;--c2:#3fb950;--c3:#d29922;--c4:#bc8cff;--c5:#f778ba;
  --mono:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
[data-theme="light"]{
  --bg:#f6f8fa;--surface:#ffffff;--surface2:#f0f3f6;--border:#d0d7de;--border-soft:#e5e9ee;
  --fg:#1f2328;--muted:#59636e;--primary:#0969da;--primary-fg:#ffffff;
  --success:#1a7f37;--warning:#9a6700;--error:#cf222e;--accent:#eaeef2;
  --c1:#0969da;--c2:#1a7f37;--c3:#9a6700;--c4:#8250df;--c5:#bf3989;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:13px/1.45 var(--sans);min-height:100vh;display:flex;flex-direction:column}
button,select,input{font:inherit;color:inherit}
button{cursor:pointer}
.mono{font-family:var(--mono)}
.muted{color:var(--muted)}
.num{font-variant-numeric:tabular-nums}
.truncate{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.clamp3{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;white-space:pre-wrap;word-break:break-word}
header{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--border);padding:10px 16px}
.bar{max-width:1440px;margin:0 auto;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;flex-shrink:0}
.dot-live{background:var(--success);box-shadow:0 0 0 3px color-mix(in srgb,var(--success) 25%,transparent)}
.dot-idle{background:var(--primary)}
.dot-warn{background:var(--warning)}
.dot-muted{background:var(--muted)}
.brand{font-weight:700;font-size:14px;letter-spacing:-0.01em}
.pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid var(--border);background:var(--surface2);color:var(--muted)}
.pill-success{color:var(--success);border-color:color-mix(in srgb,var(--success) 40%,transparent);background:color-mix(in srgb,var(--success) 13%,transparent)}
.pill-primary{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 40%,transparent);background:color-mix(in srgb,var(--primary) 13%,transparent)}
.pill-warning{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 40%,transparent);background:color-mix(in srgb,var(--warning) 13%,transparent)}
.pill-error{color:var(--error);border-color:color-mix(in srgb,var(--error) 40%,transparent);background:color-mix(in srgb,var(--error) 13%,transparent)}
.btn{background:var(--surface2);border:1px solid var(--border);color:var(--fg);padding:5px 10px;border-radius:6px;font-size:12px;display:inline-flex;align-items:center;gap:5px}
.btn:hover:not(:disabled){background:var(--accent)}
.btn:disabled{opacity:.42;cursor:not-allowed}
.btn-primary{background:var(--primary);color:var(--primary-fg);border-color:var(--primary);font-weight:600}
.btn-primary:hover:not(:disabled){filter:brightness(1.08);background:var(--primary)}
.btn-danger{color:var(--error);border-color:color-mix(in srgb,var(--error) 45%,transparent);background:color-mix(in srgb,var(--error) 10%,transparent)}
.btn-danger:hover:not(:disabled){background:color-mix(in srgb,var(--error) 20%,transparent)}
.btn-sm{padding:3px 7px;font-size:11px}
select,input[type=text]{background:var(--bg);border:1px solid var(--border);border-radius:6px;padding:5px 8px;font-size:12px}
select:focus,input[type=text]:focus{outline:none;border-color:var(--primary)}
.subbar{background:var(--surface2);border-bottom:1px solid var(--border);padding:0 16px}
.tabs{max-width:1440px;margin:0 auto;display:flex;align-items:center;justify-content:space-between;gap:8px;overflow-x:auto}
.tab-list{display:flex;gap:4px}
.tab{background:none;border:0;border-bottom:2px solid transparent;padding:10px 14px;font-size:12px;font-weight:500;color:var(--muted);white-space:nowrap}
.tab:hover{color:var(--fg)}
.tab.active{color:var(--fg);border-bottom-color:var(--primary);font-weight:600}
main{max-width:1440px;width:100%;margin:0 auto;padding:16px;flex:1}
.banner{padding:10px 14px;border-radius:8px;margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:8px;display:flex;flex-direction:column;min-width:0}
.card-hdr{padding:10px 14px;border-bottom:1px solid var(--border-soft);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.card-title{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:0}
.card-body{padding:12px 14px;flex:1;min-width:0}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
.kpi{background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:10px 12px}
.kpi-val{font-size:20px;font-weight:700;margin-top:3px}
.wgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.span-1{grid-column:span 1}.span-2{grid-column:span 2}.span-3{grid-column:span 3}
@media(max-width:1050px){.wgrid{grid-template-columns:1fr}.span-1,.span-2,.span-3{grid-column:span 1}}
.w-drag{opacity:.45;outline:2px dashed var(--primary)}
.w-over{outline:2px solid var(--primary)}
.drag-hdr{cursor:move;background:var(--surface2)}
.tbl-wrap{overflow-x:auto;border:1px solid var(--border);border-radius:7px}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--border-soft);white-space:nowrap}
th{background:var(--surface2);color:var(--muted);font-weight:600;user-select:none}
th.sort{cursor:pointer}th.sort:hover{color:var(--fg)}
td.r,th.r{text-align:right}
tbody tr:last-child td{border-bottom:0}
tbody tr.clickable{cursor:pointer}
tbody tr.clickable:hover{background:color-mix(in srgb,var(--accent) 70%,transparent)}
tbody tr.sel{background:color-mix(in srgb,var(--primary) 13%,transparent)}
.split{display:grid;grid-template-columns:280px minmax(0,1fr);gap:14px;align-items:start}
@media(max-width:960px){.split{grid-template-columns:1fr}}
.compare-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
@media(max-width:1100px){.compare-grid{grid-template-columns:1fr}}
.agent-btn{width:100%;text-align:left;background:transparent;border:1px solid transparent;border-radius:7px;padding:8px 10px;display:flex;flex-direction:column;gap:3px}
.agent-btn:hover{background:var(--accent)}
.agent-btn.sel{background:color-mix(in srgb,var(--primary) 13%,transparent);border-color:color-mix(in srgb,var(--primary) 50%,transparent)}
.stream{display:flex;flex-direction:column;gap:7px;max-height:390px;overflow:auto;padding-right:3px}
.ev{background:var(--bg);border:1px solid var(--border);border-radius:6px;padding:8px 10px;font-size:12px}
.ev-hdr{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px}
.ev-body{white-space:pre-wrap;word-break:break-word;line-height:1.45}
.lanes{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px}
.lane{background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:10px;display:flex;flex-direction:column;gap:7px}
.bar-row{display:flex;flex-direction:column;gap:4px;margin-bottom:9px}
.bar-track{height:7px;background:var(--bg);border:1px solid var(--border);border-radius:999px;overflow:hidden}
.bar-fill{height:100%;border-radius:999px}
.kv-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:9px}
.kv{background:var(--bg);border:1px solid var(--border);border-radius:6px;padding:8px 10px}
.kv-k{font-size:11px;color:var(--muted)}
.kv-v{font-size:12px;font-weight:600;margin-top:2px;word-break:break-all}
.modal-bg{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:50;display:flex;align-items:center;justify-content:center;padding:16px}
.modal{background:var(--surface);border:1px solid var(--border);border-radius:10px;max-width:460px;width:100%;padding:18px;box-shadow:0 16px 40px rgba(0,0,0,.45)}
.empty{padding:28px 16px;text-align:center;color:var(--muted);font-size:12px}
.space-y{display:flex;flex-direction:column;gap:12px}
.diff-box{background:var(--bg);border:1px solid var(--border);border-radius:7px;overflow:auto;max-height:560px;font-family:var(--mono);font-size:12px;line-height:1.45}
.diff-line{padding:0 10px;white-space:pre;min-width:max-content}
.diff-add{background:color-mix(in srgb,var(--success) 15%,transparent);color:var(--success)}
.diff-del{background:color-mix(in srgb,var(--error) 15%,transparent);color:var(--error)}
.diff-hunk{background:color-mix(in srgb,var(--primary) 12%,transparent);color:var(--primary);font-weight:600}
.diff-hdr{background:var(--surface2);color:var(--fg);font-weight:700}
.sev-blocker{color:var(--error);border-color:color-mix(in srgb,var(--error) 45%,transparent);background:color-mix(in srgb,var(--error) 14%,transparent)}
.sev-warn{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 45%,transparent);background:color-mix(in srgb,var(--warning) 14%,transparent)}
.sev-note{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 45%,transparent);background:color-mix(in srgb,var(--primary) 14%,transparent)}
</style>
</head>
<body>
<header>
  <div class="bar">
    <div class="row">
      <span id="live-dot" class="dot dot-live"></span>
      <span class="brand">Hive</span>
      <span id="hdr-ver" class="pill mono"></span>
      <span id="hdr-title" class="muted truncate" style="max-width:260px"></span>
      <span id="hdr-hygiene" class="pill"></span>
    </div>
    <div class="row">
      <label class="row" style="gap:5px">
        <span class="muted">Swarm:</span>
        <select id="swarm-sel" aria-label="Select swarm"></select>
      </label>
      <label class="btn btn-sm" style="user-select:none">
        <input id="chk-killed" type="checkbox"> Show killed
      </label>
      <button id="btn-poll" class="btn btn-sm">Pause</button>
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
    <div id="tab-meta" class="row muted mono" style="font-size:11px"></div>
  </div>
</div>

<main id="root"></main>
<div id="modal-root"></div>

<script>
const token = new URLSearchParams(location.search).get("token") || "";
const LAYOUT_KEY = "hive_ui_layout_v3";
const THEME_KEY = "hive_ui_theme_v3";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtTok = n => { n = Number(n||0); return n >= 1e6 ? (n/1e6).toFixed(2)+"M" : n >= 1e3 ? (n/1e3).toFixed(1)+"k" : String(n); };
const fmtUsd = n => "$" + Number(n||0).toFixed(4);
const fmtBytes = b => { b = Number(b||0); return b >= 1048576 ? (b/1048576).toFixed(1)+" MB" : b >= 1024 ? (b/1024).toFixed(1)+" KB" : b+" B"; };
const fmtElapsed = iso => {
  if(!iso) return "-";
  const sec = Math.max(0, Math.round((Date.now() - Date.parse(iso))/1000));
  return sec >= 3600 ? Math.floor(sec/3600)+"h "+Math.floor((sec%3600)/60)+"m" : sec >= 60 ? Math.floor(sec/60)+"m "+(sec%60)+"s" : sec+"s";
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
let reviewsReqSeq = 0, reviewDiffReqSeq = 0;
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
  kindFilter: "all",
  boardFilter: "all",
  boardSearch: "",
  rawMode: false,
  editWidgets: false,
  widgets: loadWidgets(),
  dragId: null,
  deleteModal: null, // swarm object
  deleteBusy: false,
  deleteErr: "",
  pollTicks: 0,
  pendingRender: false,
  reviewData: null,
  reviewError: "",
  reviewFlaggedOnly: false,
  reviewSelectedWorker: "",
  reviewSelectedTurn: {},
  reviewDiffCache: {},
  reviewDiffLoading: "",
  reviewDiffError: "",
  reviewSearch: ""
};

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

function statePill(st){
  const cls = st === "working" ? "pill-success" : st === "waiting" ? "pill-primary" : st === "stopped" || st === "killing" ? "pill-warning" : "";
  const dot = st === "working" ? '<span class="dot dot-live" style="width:6px;height:6px"></span>' : "";
  return `<span class="pill ${cls}">${dot}${esc(st)}</span>`;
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

function visibleWorkers(){
  const ws = (S.snap && S.snap.workers) || [];
  const swObj = S.swarmsInfo.swarms.find(x => x.swarm_id === S.swarmId);
  const showK = S.showKilled || (swObj && swObj.status === "archived");
  return ws.filter(w => showK || w.state !== "killed");
}

function ensureAgents(){
  const vis = visibleWorkers();
  if(!vis.length){ S.selectedAgent = ""; S.focusWidgetAgent = ""; S.secondAgent = ""; return; }
  if(!vis.some(w => w.name === S.selectedAgent)) S.selectedAgent = vis[0].name;
  if(!vis.some(w => w.name === S.focusWidgetAgent)) S.focusWidgetAgent = vis[0].name;
  if(!vis.some(w => w.name === S.secondAgent)) S.secondAgent = (vis[1] || vis[0]).name;
}

function getUsage(name){
  return (S.snap && S.snap.usage_totals && S.snap.usage_totals[name]) ||
    {worker_name:name, turns:0, input_tokens:0, output_tokens:0, cache_read_tokens:0, cache_write_tokens:0, cost_usd:0, duration_ms:0};
}

function sortedWorkers(list){
  const ord = {working:0, killing:1, waiting:2, stopped:3, killed:4};
  const q = S.search.trim().toLowerCase();
  const f = list.filter(w => {
    if(S.stateFilter !== "all" && w.state !== S.stateFilter) return false;
    if(q && !(w.name.toLowerCase().includes(q) || (w.model||"").toLowerCase().includes(q) || (w.runner||"").toLowerCase().includes(q) || (w.branch_name||"").toLowerCase().includes(q))) return false;
    return true;
  });
  const dir = S.sortDir === "asc" ? 1 : -1;
  return f.sort((a,b) => {
    const ua = getUsage(a.name), ub = getUsage(b.name);
    if(S.sortBy === "name") return a.name.localeCompare(b.name) * dir;
    if(S.sortBy === "state") return ((ord[a.state]??9) - (ord[b.state]??9)) * dir || a.name.localeCompare(b.name);
    if(S.sortBy === "model") return ((a.runner+"/"+a.model).localeCompare(b.runner+"/"+b.model)) * dir;
    if(S.sortBy === "turns") return (Number(a.turn_count||0) - Number(b.turn_count||0)) * dir;
    if(S.sortBy === "tokens") return ((ua.input_tokens+ua.output_tokens) - (ub.input_tokens+ub.output_tokens)) * dir;
    if(S.sortBy === "cost") return (Number(ua.cost_usd||0) - Number(ub.cost_usd||0)) * dir;
    if(S.sortBy === "activity") return String(a.last_activity_at||"").localeCompare(String(b.last_activity_at||"")) * dir;
    return 0;
  });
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
  S.selectedTurn = {}; S.boardFilter = "all";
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
    const ws = d.workers || [];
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

function computeDataSig(){
  const swSig = (S.swarmsInfo.swarms || []).map(s => `${s.swarm_id}:${s.status}:${s.head_seq}:${s.can_delete}:${s.total_cost_usd}`).join("|");
  const wSig = ((S.snap && S.snap.workers) || []).map(w => `${w.name}:${w.state}:${w.turn_count}:${w.last_activity_at}:${w.last_error}`).join("|");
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
  const killed = ws.filter(w => w.state === "killed").length;
  const totals = Object.values((S.snap && S.snap.usage_totals) || {});
  const cost = totals.reduce((a,u) => a + Number(u.cost_usd||0), 0);
  const inT = totals.reduce((a,u) => a + Number(u.input_tokens||0), 0);
  const outT = totals.reduce((a,u) => a + Number(u.output_tokens||0), 0);
  const cRead = totals.reduce((a,u) => a + Number(u.cache_read_tokens||0), 0);
  const cPct = (inT + cRead) ? Math.round((cRead / (inT + cRead)) * 100) : 0;
  const alerts = S.messages.filter(m => m.sender === "system").length;
  return `<div class="kpi-grid">
    <div class="kpi"><div class="muted">Active / Waiting</div><div class="kpi-val num" style="color:var(--success)">${active} <span class="muted" style="font-size:12px;font-weight:400">/ ${waiting} parked · ${killed} killed</span></div></div>
    <div class="kpi"><div class="muted">Total Spend</div><div class="kpi-val num">${fmtUsd(cost)}</div></div>
    <div class="kpi"><div class="muted">Tokens (In / Out)</div><div class="kpi-val num">${fmtTok(inT)} <span class="muted" style="font-size:12px;font-weight:400">/ ${fmtTok(outT)}</span></div></div>
    <div class="kpi"><div class="muted">Cache Reuse</div><div class="kpi-val num" style="color:var(--primary)">${cPct}% <span class="muted" style="font-size:12px;font-weight:400">${fmtTok(cRead)}</span></div></div>
    <div class="kpi"><div class="muted">Board / Alerts</div><div class="kpi-val num">#${S.snap ? S.snap.head_seq : 0} <span class="muted" style="font-size:12px;font-weight:400">${alerts} alert${alerts===1?"":"s"}</span></div></div>
  </div>`;
}

function renderRoster(list, selName, selectAttr, compact){
  const arrow = c => S.sortBy === c ? (S.sortDir === "asc" ? " ▲" : " ▼") : "";
  const rows = sortedWorkers(list);
  return `<div class="space-y">
    <div class="row" style="justify-content:space-between">
      <div class="row">
        <input type="text" data-roster-search value="${esc(S.search)}" placeholder="Filter agent, model, branch..." style="width:190px">
        ${["all","working","waiting","stopped","killed"].map(st =>
          `<button class="btn btn-sm ${S.stateFilter===st?"btn-primary":""}" data-st-filter="${st}">${st}</button>`
        ).join("")}
      </div>
      <span class="muted" style="font-size:11px">${rows.length} agent${rows.length===1?"":"s"}</span>
    </div>
    <div class="tbl-wrap" data-scroll-id="tbl:roster:${compact?1:0}"><table>
      <thead><tr>
        <th class="sort" data-sort="name">Agent${arrow("name")}</th>
        <th class="sort" data-sort="state">State${arrow("state")}</th>
        <th class="sort" data-sort="model">Seat${arrow("model")}</th>
        ${compact?"":"<th>Workspace / Branch</th>"}
        <th class="sort r" data-sort="turns">Turns${arrow("turns")}</th>
        <th class="sort r" data-sort="tokens">Tokens${arrow("tokens")}</th>
        <th class="sort r" data-sort="cost">Cost${arrow("cost")}</th>
        <th class="sort r" data-sort="activity">Activity${arrow("activity")}</th>
      </tr></thead>
      <tbody>
        ${rows.length ? rows.map(w => {
          const u = getUsage(w.name);
          return `<tr class="clickable ${w.name===selName?"sel":""}" data-${selectAttr}="${esc(w.name)}">
            <td class="mono" style="font-weight:600">${esc(w.name)}${w.last_error?' <span class="pill pill-warning" title="'+esc(w.last_error)+'">!</span>':""}</td>
            <td>${statePill(w.state)}</td>
            <td class="mono muted">${esc(w.runner)}/${esc(w.model||"-")}</td>
            ${compact?"":`<td class="mono muted truncate" style="max-width:190px">${esc(w.branch_name || (w.workspace_mode+" ("+w.permission_mode+")"))}</td>`}
            <td class="r num">${Number(w.turn_count||0)}</td>
            <td class="r num muted">${fmtTok(u.input_tokens+u.output_tokens)}</td>
            <td class="r num">${fmtUsd(u.cost_usd)}</td>
            <td class="r muted">${w.state==="working" ? `<span style="color:var(--success)" data-elapsed-iso="${esc(w.turn_started_at||"")}">${fmtElapsed(w.turn_started_at)}</span>` : esc(w.last_activity_at||"-")}</td>
          </tr>`;
        }).join("") : `<tr><td colspan="8" class="empty">No agents match current filters.</td></tr>`}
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

function renderAgentOutput(w, maxH){
  if(!w) return `<div class="empty">Select an agent to inspect its isolated turn output.</div>`;
  const turns = getAvailTurns(w.name);
  const curTurn = getActiveTurn(w.name);
  const allEvs = collapseThinking(getTurnEvents(w.name, curTurn));
  const evs = S.kindFilter === "all" ? allEvs : allEvs.filter(e => e.kind === S.kindFilter);
  return `<div class="space-y">
    <div class="row" style="justify-content:space-between">
      <div class="row">
        <span class="muted" style="font-size:11px">Turn:</span>
        ${turns.length ? `<select data-turn-sel="${esc(w.name)}">${turns.map(t => `<option value="${t}" ${t===curTurn?"selected":""}>Turn #${t}${t===turns[0]?" (latest)":""}</option>`).join("")}</select>` : `<span class="muted" style="font-size:11px">no turn logs yet</span>`}
        <button class="btn btn-sm ${S.rawMode?"btn-primary":""}" data-toggle-raw>Raw JSON</button>
      </div>
      <div class="row">
        ${["all","tool_use","tool_result","text","thinking","result","init"].map(k =>
          `<button class="btn btn-sm ${S.kindFilter===k?"btn-primary":""}" data-kind="${k}">${k}</button>`
        ).join("")}
      </div>
    </div>
    <div class="stream" data-scroll-id="stream:agent:${esc(w.name)}:${curTurn}" data-scroll-mode="bottom" style="max-height:${maxH||"360px"}">
      ${evs.length ? evs.map(ev => `<div class="ev">
        <div class="ev-hdr">${kindPill(ev)}<span class="mono muted" style="font-size:11px">${esc(w.name)} · turn-${curTurn}.jsonl</span></div>
        <div class="ev-body ${S.rawMode||ev.kind==="tool_use"||ev.kind==="tool_result"?"mono":""}">${esc(S.rawMode && ev.raw ? ev.raw : (ev.text || ev.summary))}</div>
      </div>`).join("") : `<div class="empty">${curTurn ? `No "${esc(S.kindFilter)}" events in turn #${curTurn}.` : "Waiting for turn output..."}</div>`}
    </div>
    ${w.last_error ? `<div class="banner pill-warning" style="margin:0"><span>Last error: ${esc(w.last_error)}</span></div>` : ""}
  </div>`;
}

function renderCostBars(){
  const ws = ((S.snap && S.snap.workers) || []).slice().sort((a,b) => getUsage(b.name).cost_usd - getUsage(a.name).cost_usd);
  if(!ws.length) return `<div class="empty">No usage recorded yet.</div>`;
  const maxC = Math.max(0.0001, ...ws.map(w => Number(getUsage(w.name).cost_usd||0)));
  const cols = ["var(--c1)","var(--c2)","var(--c3)","var(--c4)","var(--c5)"];
  return ws.map((w,i) => {
    const u = getUsage(w.name);
    const pct = Math.max(3, Math.round((Number(u.cost_usd||0)/maxC)*100));
    return `<div class="bar-row">
      <div class="row" style="justify-content:space-between;font-size:12px">
        <span class="mono">${esc(w.name)} <span class="muted">(${esc(w.model||w.runner)})</span></span>
        <span class="mono num">${fmtUsd(u.cost_usd)} · ${u.turns}t</span>
      </div>
      <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${cols[i%cols.length]}"></div></div>
    </div>`;
  }).join("");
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
  const vis = visibleWorkers();
  return `<div class="space-y">
    ${filterOverride === undefined ? `<div class="row" style="justify-content:space-between">
      <div class="row">
        <button class="btn btn-sm ${f==="all"?"btn-primary":""}" data-bfilter="all">All (${S.messages.length})</button>
        <button class="btn btn-sm ${f==="alerts"?"btn-primary":""}" data-bfilter="alerts">Alerts</button>
        ${vis.map(w => `<button class="btn btn-sm mono ${f===w.name?"btn-primary":""}" data-bfilter="${esc(w.name)}">${esc(w.name)}</button>`).join("")}
      </div>
      <input type="text" data-board-search value="${esc(S.boardSearch)}" placeholder="Search messages..." style="width:170px">
    </div>` : ""}
    <div class="stream" data-scroll-id="stream:board:${esc(f)}" data-scroll-mode="prepend" style="max-height:${maxH||"320px"}">
      ${msgs.length ? msgs.map(m => `<div class="ev ${m.sender==="system"?"pill-warning":""}">
        <div class="ev-hdr">
          <div class="row" style="gap:6px">
            <span class="mono muted">#${m.seq}</span>
            <span class="mono" style="font-weight:700">${esc(m.sender)}</span>
            ${(m.mentions||[]).length ? `<span class="muted">→</span> ${(m.mentions||[]).map(t => `<span class="mono" style="color:var(--primary)">@${esc(t)}</span>`).join(" ")}` : ""}
          </div>
          <span class="mono muted" style="font-size:11px">${esc(m.created_at||"")}</span>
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
          <button class="btn btn-sm" data-open-swarm="${esc(sw.swarm_id)}">Open</button>
          <button class="btn btn-sm btn-danger" data-del-swarm="${esc(sw.swarm_id)}" ${sw.can_delete?"":"disabled"} title="${esc(sw.can_delete?"Delete this inactive swarm from disk":(sw.delete_blocked_reason||"Active swarm cannot be deleted"))}">Delete</button>
        </td>
      </tr>`).join("")}
    </tbody>
  </table></div>`;
}

// ---------- Tab Views ----------
function renderWidgetContent(id){
  const vis = visibleWorkers();
  const fw = vis.find(w => w.name === S.focusWidgetAgent) || vis[0];
  if(id === "kpi") return renderKPIs();
  if(id === "roster") return renderRoster(vis, fw ? fw.name : "", "w-focus", true);
  if(id === "costs") return renderCostBars();
  if(id === "board") return renderBoard(undefined, "270px");
  if(id === "swarms") return renderSwarmsTable(true);
  if(id === "agent_focus"){
    return `<div class="space-y">
      <div class="row" style="padding-bottom:6px;border-bottom:1px solid var(--border-soft)">
        ${vis.length ? vis.map(w => `<button class="btn btn-sm mono ${fw&&w.name===fw.name?"btn-primary":""}" data-w-focus="${esc(w.name)}">${esc(w.name)}</button>`).join("") : `<span class="muted">No visible agents</span>`}
      </div>
      ${renderAgentOutput(fw, "250px")}
    </div>`;
  }
  if(id === "lanes"){
    if(!vis.length) return `<div class="empty">No active/visible agents.</div>`;
    return `<div class="lanes">${vis.map(w => {
      const t = getActiveTurn(w.name);
      const evs = getTurnEvents(w.name, t).slice(-4);
      const u = getUsage(w.name);
      return `<div class="lane">
        <div class="row" style="justify-content:space-between">
          <button class="btn btn-sm mono" data-jump-agent="${esc(w.name)}" style="font-weight:700">${esc(w.name)}</button>
          ${statePill(w.state)}
        </div>
        <div class="row muted mono" style="justify-content:space-between;font-size:11px">
          <span>${esc(w.runner)}/${esc(w.model||"-")} · T${Number(w.turn_count||0)}</span>
          <span>${fmtUsd(u.cost_usd)}</span>
        </div>
        <div class="space-y" style="gap:5px">
          ${evs.length ? evs.map(e => `<div class="ev" style="padding:5px 7px">
            <div style="margin-bottom:2px">${kindPill(e)}</div>
            <div class="clamp3">${esc(e.text || e.summary)}</div>
          </div>`).join("") : `<div class="muted" style="font-size:11px">No events yet</div>`}
        </div>
      </div>`;
    }).join("")}</div>`;
  }
  return "";
}

function renderOverviewTab(){
  const visW = S.widgets.filter(w => w.visible);
  return `<div class="space-y">
    <div class="card"><div class="card-hdr">
      <div class="row">
        <span class="muted" style="font-weight:600">Presets:</span>
        <button class="btn btn-sm" data-preset="default">Default Ops</button>
        <button class="btn btn-sm" data-preset="debug">Deep Debug</button>
        <button class="btn btn-sm" data-preset="costs">Cost &amp; Storage</button>
        <button class="btn btn-sm ${S.editWidgets?"btn-primary":""}" id="btn-edit-widgets">${S.editWidgets?"Done Customizing":"Customize Widgets"}</button>
      </div>
      <span class="muted" style="font-size:11px">${S.editWidgets?"Drag headers or use arrows to reorder, resize 1/2/3 cols, toggle widgets.":"Layout saved locally in browser storage."}</span>
    </div>
    ${S.editWidgets ? `<div class="card-body row" style="padding-top:10px;padding-bottom:10px;background:var(--surface2)">
      <span class="muted" style="font-size:11px;font-weight:600">Widgets:</span>
      ${S.widgets.map(w => `<button class="btn btn-sm ${w.visible?"pill-success":""}" data-wtoggle="${w.id}">${w.visible?"✓ ":"+ "}${esc(w.title)}</button>`).join("")}
    </div>` : ""}
    </div>
    <div class="wgrid">${visW.map((w, idx) => `
      <section class="card span-${w.span}" data-wcard="${w.id}" draggable="${S.editWidgets?"true":"false"}">
        <div class="card-hdr ${S.editWidgets?"drag-hdr":""}">
          <div class="row">${S.editWidgets?'<span class="muted">⋮⋮</span>':""}<h3 class="card-title">${esc(w.title)}</h3></div>
          <div class="row">
            ${S.editWidgets ? `
              <button class="btn btn-sm" data-wmove="${w.id}:-1" ${idx===0?"disabled":""}>←</button>
              <button class="btn btn-sm" data-wmove="${w.id}:1" ${idx===visW.length-1?"disabled":""}>→</button>
              <button class="btn btn-sm mono" data-wspan="${w.id}">${w.span}/3</button>
              <button class="btn btn-sm" data-wtoggle="${w.id}">✕</button>
            ` : `<button class="btn btn-sm mono muted" data-wspan="${w.id}" title="Cycle width">${w.span} col</button>`}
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
  let body = "";
  if(S.agentSubTab === "output") body = renderAgentOutput(w, "420px");
  else if(S.agentSubTab === "board") body = renderBoard(w.name, "420px");
  else if(S.agentSubTab === "usage"){
    body = `<div class="space-y">
      <div class="kpi-grid">
        <div class="kpi"><div class="muted">Agent Cost</div><div class="kpi-val num">${fmtUsd(u.cost_usd)}</div></div>
        <div class="kpi"><div class="muted">In / Out Tokens</div><div class="kpi-val num">${fmtTok(u.input_tokens)} / ${fmtTok(u.output_tokens)}</div></div>
        <div class="kpi"><div class="muted">Cache Read / Write</div><div class="kpi-val num">${fmtTok(u.cache_read_tokens)} / ${fmtTok(u.cache_write_tokens)}</div></div>
      </div>
      <div class="tbl-wrap" data-scroll-id="tbl:turns:${esc(w.name)}"><table>
        <thead><tr><th>Turn</th><th>Model</th><th class="r">In</th><th class="r">Out</th><th class="r">Cache R</th><th class="r">Duration</th><th class="r">Exit</th><th class="r">Cost</th></tr></thead>
        <tbody>${tRows.length ? tRows.map(tr => `<tr>
          <td class="mono">#${tr.turn_no}</td><td class="mono muted">${esc(tr.model||"-")}</td>
          <td class="r num">${fmtTok(tr.input_tokens)}</td><td class="r num">${fmtTok(tr.output_tokens)}</td>
          <td class="r num muted">${fmtTok(tr.cache_read_tokens)}</td><td class="r num">${(Number(tr.duration_ms||0)/1000).toFixed(1)}s</td>
          <td class="r mono">${tr.exit_code}</td><td class="r num">${fmtUsd(tr.cost_usd)}</td>
        </tr>`).join("") : `<tr><td colspan="8" class="empty">No per-turn usage rows yet.</td></tr>`}</tbody>
      </table></div>
    </div>`;
  } else {
    const kvs = [
      ["Runner / Model", `${w.runner} / ${w.model||"(default)"}`],
      ["State", w.state],
      ["Permission Mode", w.permission_mode],
      ["Workspace Mode", w.workspace_mode],
      ["Git Branch", w.branch_name || "(inherits repo root)"],
      ["Workspace Path", w.workspace_path],
      ["Session ID", w.session_id || "-"],
      ["Turn / Stall Timeout", `${w.timeout_sec}s / ${w.stall_timeout_sec}s`],
      ["Allow Write", w.allow_write_json || "[]"],
      ["Last Activity", w.last_activity_at || "-"]
    ];
    body = `<div class="kv-grid">${kvs.map(([k,v]) => `<div class="kv"><div class="kv-k">${esc(k)}</div><div class="kv-v mono">${esc(v)}</div></div>`).join("")}</div>`;
  }
  return `<div class="card">
    <div class="card-hdr">
      <div class="row">
        <span class="mono" style="font-weight:700;font-size:14px">${esc(w.name)}</span>
        ${statePill(w.state)}
        <span class="mono muted">${esc(w.runner)}/${esc(w.model||"-")}</span>
      </div>
      <span class="mono muted" style="font-size:11px">${esc(w.branch_name || w.permission_mode)} · ${fmtUsd(u.cost_usd)}</span>
    </div>
    <div style="display:flex;gap:4px;padding:0 12px;border-bottom:1px solid var(--border-soft)">
      ${[["output","Turn Output"],["board","Board Thread"],["usage","Turn Costs"],["config","Worktree & Limits"]].map(([k,l]) =>
        `<button class="tab ${S.agentSubTab===k?"active":""}" data-asub="${k}">${l}</button>`
      ).join("")}
    </div>
    <div class="card-body">${body}</div>
  </div>`;
}

function renderAgentsTab(){
  const vis = visibleWorkers();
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
  const railList = sortedWorkers(vis);
  return `<div class="split">
    <aside class="card">
      <div class="card-hdr">
        <h3 class="card-title">Agents (${vis.length})</h3>
        <button class="btn btn-sm" data-amode="table">Table View</button>
      </div>
      <div class="card-body space-y" style="gap:8px">
        <input type="text" data-roster-search value="${esc(S.search)}" placeholder="Search agents..." style="width:100%">
        <div class="row" style="justify-content:space-between">
          <span class="muted" style="font-size:11px">Sort:</span>
          <select data-sort-sel>
            ${[["state","State"],["cost","Cost"],["turns","Turns"],["name","Name"],["activity","Activity"]].map(([k,l]) =>
              `<option value="${k}" ${S.sortBy===k?"selected":""}>${l}</option>`
            ).join("")}
          </select>
        </div>
        <div class="space-y" data-scroll-id="rail:agents" style="gap:4px;max-height:540px;overflow:auto">
          ${railList.length ? railList.map(w => {
            const u = getUsage(w.name);
            const t = getActiveTurn(w.name);
            const last = getTurnEvents(w.name, t).slice(-1)[0];
            const dotCls = w.state==="working"?"dot-live":w.state==="waiting"?"dot-idle":w.state==="stopped"?"dot-warn":"dot-muted";
            return `<button class="agent-btn ${selW&&w.name===selW.name?"sel":""}" data-pick-agent="${esc(w.name)}">
              <div class="row" style="justify-content:space-between;width:100%">
                <span class="mono truncate" style="font-weight:700">${esc(w.name)}</span>
                <span class="dot ${dotCls}"></span>
              </div>
              <div class="row muted mono" style="justify-content:space-between;width:100%;font-size:11px">
                <span>${esc(w.model||w.runner)} · T${Number(w.turn_count||0)}</span>
                <span>${fmtUsd(u.cost_usd)}</span>
              </div>
              ${last ? `<div class="muted truncate" style="font-size:11px;width:100%">${esc(last.summary)}</div>` : ""}
            </button>`;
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
      edges[k] = (edges[k]||0) + 1;
    }
  }
  const edgeRows = Object.entries(edges).sort((a,b) => b[1]-a[1]);
  return `<div class="wgrid">
    <div class="card span-2">
      <div class="card-hdr"><h3 class="card-title">Board Timeline</h3><span class="mono muted" style="font-size:11px">head_seq=${S.snap?S.snap.head_seq:0}</span></div>
      <div class="card-body">${renderBoard(undefined, "520px")}</div>
    </div>
    <div class="card span-1">
      <div class="card-hdr"><h3 class="card-title">@Mention Communication Edges</h3></div>
      <div class="card-body space-y" data-scroll-id="list:edges" style="gap:6px;max-height:520px;overflow:auto">
        ${edgeRows.length ? edgeRows.map(([k,c]) => `<div class="ev" style="display:flex;justify-content:space-between;align-items:center">
          <span class="mono">${esc(k)}</span><span class="pill pill-primary mono">${c}</span>
        </div>`).join("") : `<div class="empty">No @mentions yet.</div>`}
      </div>
    </div>
  </div>`;
}

function renderStorageTab(){
  const ws = (S.snap && S.snap.workers) || [];
  return `<div class="space-y">
    <div class="wgrid">
      <div class="card span-1">
        <div class="card-hdr"><h3 class="card-title">Current Swarm Cost Breakdown</h3></div>
        <div class="card-body">${renderCostBars()}</div>
      </div>
      <div class="card span-2">
        <div class="card-hdr"><h3 class="card-title">Token &amp; Cache Efficiency (worker_usage_totals)</h3></div>
        <div class="card-body"><div class="tbl-wrap" data-scroll-id="tbl:usage"><table>
          <thead><tr><th>Agent</th><th class="r">Turns</th><th class="r">In</th><th class="r">Out</th><th class="r">Cache R/W</th><th class="r">Duration</th><th class="r">Cost</th></tr></thead>
          <tbody>${ws.length ? ws.map(w => {
            const u = getUsage(w.name);
            return `<tr>
              <td class="mono">${esc(w.name)}</td><td class="r num">${u.turns}</td>
              <td class="r num">${fmtTok(u.input_tokens)}</td><td class="r num">${fmtTok(u.output_tokens)}</td>
              <td class="r num muted">${fmtTok(u.cache_read_tokens)} / ${fmtTok(u.cache_write_tokens)}</td>
              <td class="r num muted">${(Number(u.duration_ms||0)/1000).toFixed(1)}s</td>
              <td class="r num" style="font-weight:600">${fmtUsd(u.cost_usd)}</td>
            </tr>`;
          }).join("") : `<tr><td colspan="7" class="empty">No workers in current swarm.</td></tr>`}</tbody>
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

function sevBadge(sev, count){
  const cls = sev === "blocker" ? "sev-blocker" : sev === "warn" ? "sev-warn" : "sev-note";
  const lbl = count === undefined ? sev : `${count} ${sev}`;
  return `<span class="pill ${cls}">${esc(lbl)}</span>`;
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
  const allWorkers = (d && d.workers) || [];
  const q = S.reviewSearch.trim().toLowerCase();
  const vis = allWorkers.filter(w => {
    if(!q) return true;
    return [w.name, w.role, w.parent_worker, w.task_summary, w.branch_name].some(v => String(v||"").toLowerCase().includes(q));
  });
  const sel = vis.find(w => w.name === S.reviewSelectedWorker) || vis[0] || null;
  const hdr = `<div class="card"><div class="card-hdr">
    <div class="row">
      <h3 class="card-title">Code Review (Read-Only)</h3>
      ${d ? `<span class="pill mono">v${Number(d.user_version||0)} · ${allWorkers.length} worker${allWorkers.length===1?"":"s"}</span>` : ""}
    </div>
    <div class="row">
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
    <div class="card-body space-y" style="gap:8px">
      <input type="text" data-review-search value="${esc(S.reviewSearch)}" placeholder="Filter worker, role, task..." style="width:100%">
      <div class="space-y" data-scroll-id="rail:review" style="gap:6px;max-height:580px;overflow:auto">
        ${vis.length ? vis.map(w => {
          const sn = w.snapshot;
          const fc = w.flag_counts || {};
          const fCount = sn ? (sn.files || []).length : 0;
          const cCount = sn ? Number(sn.commit_count || 0) : 0;
          return `<button class="agent-btn ${sel&&w.name===sel.name?"sel":""}" data-review-worker="${esc(w.name)}">
            <div class="row" style="justify-content:space-between;width:100%">
              <span class="mono truncate" style="font-weight:700">${esc(w.name)}</span>
              ${statePill(w.state)}
            </div>
            <div class="row" style="gap:4px">
              <span class="pill">${esc(w.role||"builder")}</span>
              ${w.parent_worker ? `<span class="pill pill-primary mono">mgr: ${esc(w.parent_worker)}</span>` : ""}
            </div>
            ${w.task_summary ? `<div class="muted clamp3" style="font-size:11px;width:100%">${esc(w.task_summary)}</div>` : ""}
            <div class="row muted mono" style="justify-content:space-between;width:100%;font-size:11px">
              <span class="truncate" style="max-width:130px">${esc(w.branch_name || w.workspace_mode || "-")}</span>
              <span>${sn ? `${cCount}c · ${fCount}f` : "no snap"}</span>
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
        <div class="row">
          <span class="mono" style="font-weight:700;font-size:14px">${esc(sel.name)}</span>
          <span class="pill">${esc(sel.role||"builder")}</span>
          ${sel.parent_worker ? `<span class="pill pill-primary mono">mgr: ${esc(sel.parent_worker)}</span>` : ""}
          ${sel.branch_name ? `<span class="pill mono">${esc(sel.branch_name)}</span>` : ""}
        </div>
        <div class="row">
          ${turns.length ? `<select data-review-turn="${esc(sel.name)}">${turns.slice().reverse().map(t =>
            `<option value="${t}" ${t===activeTurn?"selected":""}>Turn #${t}</option>`
          ).join("")}</select>` : ""}
        </div>
      </div>
      ${sel.task_summary ? `<div class="card-body" style="padding:8px 14px;border-bottom:1px solid var(--border-soft)"><span class="muted">Task:</span> ${esc(sel.task_summary)}</div>` : ""}
      <div class="card-body space-y">
        ${!sn ? `<div class="empty">No review snapshot captured for this worker (${esc(sel.workspace_mode||"inherit")} mode or no completed turns yet).</div>` : `
          ${diffRes && diffRes.truncated ? `<div class="banner pill-warning" style="margin:0"><span>Snapshot diff was truncated to stay within review capture bounds.</span></div>` : ""}
          ${flags.length ? `<div class="space-y" style="gap:6px">
            <div class="card-title">Reviewer Flags (${flags.length})</div>
            ${flags.map(fl => {
              const loc = fl.file_path ? `${fl.file_path}${fl.line_start?":"+fl.line_start+(fl.line_end&&fl.line_end!==fl.line_start?"-"+fl.line_end:""):""}` : "worker-wide";
              return `<div class="ev">
                <div class="ev-hdr">
                  <div class="row">${sevBadge(fl.severity)}<span class="mono">${esc(loc)}</span></div>
                  <span class="mono muted" style="font-size:11px">by ${esc(fl.reviewer_name||"reviewer")} · T${Number(fl.turn_no||0)}</span>
                </div>
                <div class="ev-body">${esc(fl.summary)}</div>
              </div>`;
            }).join("")}
          </div>` : `<div class="muted" style="font-size:12px">No reviewer flags for this snapshot.</div>`}

          <div class="space-y" style="gap:6px">
            <div class="card-title">Commits (${commits.length})</div>
            ${commits.length ? `<div class="tbl-wrap"><table>
              <thead><tr><th>SHA</th><th>Subject</th><th>Author Time</th></tr></thead>
              <tbody>${commits.map(c => `<tr>
                <td class="mono">${esc(String(c.sha||"").slice(0,7))}</td>
                <td>${esc(c.subject||"")}</td>
                <td class="mono muted">${esc(c.author_time||"")}</td>
              </tr>`).join("")}</tbody>
            </table></div>` : `<div class="muted" style="font-size:12px">No commits recorded (uncommitted/empty).</div>`}
          </div>

          <div class="space-y" style="gap:6px">
            <div class="card-title">Changed Files (${files.length})</div>
            ${files.length ? `<div class="tbl-wrap"><table>
              <thead><tr><th>Path</th><th class="r">+ / -</th><th>Flags</th></tr></thead>
              <tbody>${files.map(f => `<tr>
                <td class="mono">${esc(f.path)}</td>
                <td class="r mono num">${f.binary ? "binary" : `+${Number(f.added||0)} / -${Number(f.deleted||0)}`}</td>
                <td>${[f.binary?"binary":"", f.untracked?"untracked":"", f.truncated?"truncated":""].filter(Boolean).map(t => `<span class="pill">${esc(t)}</span>`).join(" ") || "-"}</td>
              </tr>`).join("")}</tbody>
            </table></div>` : `<div class="muted" style="font-size:12px">No changed files.</div>`}
          </div>

          <div class="space-y" style="gap:6px">
            <div class="row" style="justify-content:space-between">
              <div class="card-title">Unified Diff ${diffRes ? `(${fmtBytes(diffRes.diff_bytes)})` : ""}</div>
              ${isLoading ? `<span class="muted" style="font-size:11px">Loading diff...</span>` : ""}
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
  // Header controls — only rebuild <select> options when list actually changes so open menus never snap shut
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
    const rl = meta.rate_limited_at ? `<div class="banner pill-warning"><span><strong>Rate-Limited:</strong> ${esc(meta.rate_limit_reason||"paused")}</span><span class="mono">hivectl --swarm ${esc(S.swarmId)} resume</span></div>` : "";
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
  document.querySelectorAll("[data-sort]").forEach(el => {
    el.onclick = () => { const c = el.dataset.sort; if(S.sortBy===c) S.sortDir = S.sortDir==="asc"?"desc":"asc"; else { S.sortBy=c; S.sortDir="asc"; } render(); };
  });
  document.querySelectorAll("[data-sort-sel]").forEach(el => { el.onchange = () => { S.sortBy = el.value; render(); }; });
  document.querySelectorAll("[data-roster-search]").forEach(el => {
    el.oninput = e => { const p = e.target.selectionStart; S.search = e.target.value; render(); const n = document.querySelector("[data-roster-search]"); if(n){ n.focus(); n.setSelectionRange(p,p); } };
  });
  document.querySelectorAll("[data-st-filter]").forEach(el => { el.onclick = () => { S.stateFilter = el.dataset.stFilter; render(); }; });
  document.querySelectorAll("[data-kind]").forEach(el => { el.onclick = () => { S.kindFilter = el.dataset.kind; render(); }; });
  document.querySelectorAll("[data-toggle-raw]").forEach(el => { el.onclick = () => { S.rawMode = !S.rawMode; render(); }; });
  document.querySelectorAll("[data-bfilter]").forEach(el => { el.onclick = () => { S.boardFilter = el.dataset.bfilter; render(); }; });
  document.querySelectorAll("[data-board-search]").forEach(el => {
    el.oninput = e => { const p = e.target.selectionStart; S.boardSearch = e.target.value; render(); const n = document.querySelector("[data-board-search]"); if(n){ n.focus(); n.setSelectionRange(p,p); } };
  });
  document.querySelectorAll("[data-turn-sel]").forEach(el => {
    el.onchange = () => { const w = el.dataset.turnSel, t = Number(el.value); S.selectedTurn[w] = t; render(); fetchTurnLogs(w, t); };
  });
  document.querySelectorAll("[data-w-focus]").forEach(el => { el.onclick = () => { S.focusWidgetAgent = el.dataset.wFocus; render(); }; });
  document.querySelectorAll("[data-jump-agent]").forEach(el => { el.onclick = () => { S.selectedAgent = el.dataset.jumpAgent; S.tab = "agents"; S.agentsMode = "split"; render(); }; });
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
      const q = S.reviewSearch.trim().toLowerCase();
      const vis = ((S.reviewData && S.reviewData.workers) || []).filter(w => !q || [w.name, w.role, w.parent_worker, w.task_summary, w.branch_name].some(v => String(v||"").toLowerCase().includes(q)));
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
    el.onclick = () => { S.widgets = PRESETS[el.dataset.preset].map(x => ({...x})); saveWidgets(); render(); };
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

poll();
setInterval(() => { if(S.polling) poll(); }, 500);
</script>
</body>
</html>
"""
