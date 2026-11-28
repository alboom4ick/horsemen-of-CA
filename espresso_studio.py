"""Espresso Studio — a local web app for F13's Espresso API, with saved request history.

Run:   python3 espresso_studio.py        then open http://localhost:8013
Needs only Python 3 (no packages). The key is read from ESPRESSO_API_KEY or asked in the terminal.
History is saved next to this file in ./espresso_history (one .json + .svg [+ .png] per picture).
"""
import base64
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

API = os.environ.get("ESPRESSO_API_URL",
                     "https://ls-espresso-openai-yezmxbhcwq-ew.a.run.app/v1/chat/completions")
PORT = int(os.environ.get("PORT", "8013"))
HIST = Path(__file__).resolve().parent / "espresso_history"
ID_RE = re.compile(r"^\d+-[0-9a-f]{6}$")
KEY = ""

PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Espresso Studio</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,400;8..60,500&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#FAF9F5;--side:#F3F1EA;--panel:#FFFFFF;--text:#141413;--muted:#73726C;--faint:#A3A199;
  --border:#E6E3D9;--hover:#EAE7DD;--bubble:#F0EEE6;--accent:#D97757;--accent-2:#C6613F;
  --danger:#B5432F;--ok:#5B8C51;--canvas:#FFFFFF;
  --shadow:0 1px 2px rgba(20,20,19,.04),0 6px 24px rgba(20,20,19,.05);
  --serif:"Source Serif 4",Georgia,"Times New Roman",serif;
  --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
[data-theme=dark]{
  --bg:#262624;--side:#1F1E1D;--panel:#30302E;--text:#F2F1EC;--muted:#A8A69E;--faint:#77756E;
  --border:#3D3C38;--hover:#35342F;--bubble:#3A3935;--canvas:#FBFAF7;
  --shadow:0 1px 2px rgba(0,0,0,.2),0 6px 24px rgba(0,0,0,.25);
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;display:flex;background:var(--bg);color:var(--text);font:14.5px/1.5 var(--sans);-webkit-font-smoothing:antialiased}
button,select,input,textarea{font:inherit;color:inherit}
button{cursor:pointer}
svg.i{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}

/* ---------- sidebar ---------- */
aside{width:280px;flex:none;background:var(--side);border-right:1px solid var(--border);display:flex;flex-direction:column;min-height:0;transition:margin .2s}
.brand{display:flex;align-items:center;gap:10px;padding:16px 16px 10px}
.logo{width:28px;height:28px;border-radius:8px;background:var(--accent);display:grid;place-items:center;color:#fff}
.logo svg{width:17px;height:17px}
.brand b{font:500 17px var(--serif);letter-spacing:-.01em}
.brand small{display:block;color:var(--muted);font-size:11.5px;margin-top:-2px}
.newbtn{margin:6px 12px 8px;display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;border:1px solid var(--border);background:var(--panel);box-shadow:var(--shadow)}
.newbtn:hover{border-color:var(--faint)}
.search{margin:0 12px 6px;display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:10px;color:var(--muted)}
.search:focus-within{background:var(--hover)}
.search input{border:0;outline:0;background:transparent;width:100%;color:var(--text)}
#list{flex:1;overflow:auto;padding:4px 8px 12px}
.group{font-size:11.5px;color:var(--faint);padding:12px 10px 4px;font-weight:500}
.hitem{display:flex;align-items:center;gap:9px;width:100%;text-align:left;border:0;background:transparent;padding:7px 10px;border-radius:8px;color:var(--text)}
.hitem:hover,.hitem.active{background:var(--hover)}
.hitem span{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;flex:1}
.hitem .k{color:var(--muted)}
.hitem.pending .k{color:var(--accent)}
.hitem.error .k{color:var(--danger)}
.sidefoot{border-top:1px solid var(--border);padding:10px 14px;display:flex;align-items:center;gap:10px;color:var(--muted);font-size:12.5px}
.sidefoot .dot{width:7px;height:7px;border-radius:50%;background:var(--ok)}
.sidefoot .sp{flex:1}
.iconbtn{border:0;background:transparent;padding:6px;border-radius:8px;color:var(--muted);display:grid;place-items:center}
.iconbtn:hover{background:var(--hover);color:var(--text)}

/* ---------- main ---------- */
main{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
header{height:52px;flex:none;display:flex;align-items:center;gap:8px;padding:0 14px;border-bottom:1px solid transparent}
header.scrolled{border-bottom-color:var(--border)}
header .title{font-weight:500;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
header .count{color:var(--faint);font-size:12.5px}
header .sp{flex:1}
#menu{display:none}
#feed{flex:1;overflow:auto;scroll-behavior:smooth}
.col{max-width:780px;margin:0 auto;padding:8px 24px 24px}

/* empty state */
#empty{padding-top:12vh;text-align:center}
#empty h1{font:400 38px/1.15 var(--serif);letter-spacing:-.02em;margin:0 0 8px}
#empty h1 .spark{color:var(--accent)}
#empty p{color:var(--muted);margin:0 0 28px}
.examples{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;text-align:left}
.ex{border:1px solid var(--border);background:var(--panel);border-radius:12px;padding:12px 14px;box-shadow:var(--shadow);text-align:left}
.ex:hover{border-color:var(--faint)}
.ex small{display:block;color:var(--accent-2);font-size:11.5px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;margin-bottom:2px}
[data-theme=dark] .ex small{color:var(--accent)}

/* turns */
.turn{padding:18px 0 8px;scroll-margin-top:12px}
.turn.flash .canvas{box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 45%,transparent)}
.user{display:flex;justify-content:flex-end;margin-bottom:14px}
.bubble{background:var(--bubble);padding:9px 14px;border-radius:16px;max-width:85%;white-space:pre-wrap;word-break:break-word}
.opts{display:flex;gap:6px;justify-content:flex-end;margin:-8px 0 12px}
.tag{font:11.5px var(--mono);color:var(--muted);border:1px solid var(--border);border-radius:6px;padding:0 6px}
.meta{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:13px;margin-bottom:10px}
.meta .glyph{color:var(--accent);font-size:16px;width:16px;text-align:center}
.meta b{color:var(--text);font-weight:500}
.meta .mono{font-family:var(--mono);font-size:12px}
.canvas{background:var(--canvas);border:1px solid var(--border);border-radius:14px;padding:18px;display:grid;place-items:center;transition:box-shadow .3s;min-height:120px}
.frame{position:relative;width:100%}
.frame img{position:absolute;inset:0;width:100%;height:100%;border-radius:4px}
.frame .art{position:relative;width:100%;height:100%}
.frame svg{display:block;width:100%;height:100%}
.skeleton{width:100%;height:300px;border-radius:10px;background:linear-gradient(100deg,#f1efe8 30%,#faf9f5 50%,#f1efe8 70%);background-size:300% 100%;animation:sh 1.6s linear infinite}
@keyframes sh{to{background-position:-150% 0}}
[data-theme=dark] .canvas:has(.skeleton){background:var(--panel)}
[data-theme=dark] .skeleton{background-image:linear-gradient(100deg,#353431 30%,#3f3e3a 50%,#353431 70%)}
.ex .tag{margin-left:6px}
.fade{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:12.5px;margin-top:10px}
.fade input{flex:1;accent-color:var(--accent)}
.actions{display:flex;gap:2px;margin-top:8px;flex-wrap:wrap}
.act{display:flex;align-items:center;gap:6px;border:0;background:transparent;color:var(--muted);padding:5px 9px;border-radius:8px;font-size:13px}
.act:hover{background:var(--hover);color:var(--text)}
.act.danger:hover{color:var(--danger)}
.act.confirm{color:#fff;background:var(--danger)}
.errbox{border:1px solid color-mix(in srgb,var(--danger) 35%,var(--border));background:color-mix(in srgb,var(--danger) 6%,var(--panel));border-radius:12px;padding:12px 14px}
.errbox code{font:12.5px var(--mono);color:var(--danger)}

/* composer */
.composer-wrap{flex:none;padding:0 24px 18px}
.composer{max-width:780px;margin:0 auto;background:var(--panel);border:1px solid var(--border);border-radius:18px;box-shadow:var(--shadow);padding:12px 12px 8px 16px;transition:border-color .15s}
.composer:focus-within{border-color:var(--faint)}
.composer textarea{width:100%;border:0;outline:0;resize:none;background:transparent;font-size:15.5px;line-height:1.45;max-height:220px;min-height:24px;padding:2px 0}
.composer textarea::placeholder{color:var(--faint)}
.tools{display:flex;align-items:center;gap:6px;margin-top:8px}
.pill{display:flex;align-items:center;gap:6px;border:1px solid var(--border);background:transparent;padding:4px 10px;border-radius:999px;font-size:12.5px;color:var(--muted)}
.pill:hover{color:var(--text);border-color:var(--faint)}
.pill.on{color:var(--accent-2);border-color:color-mix(in srgb,var(--accent) 55%,transparent);background:color-mix(in srgb,var(--accent) 9%,transparent)}
[data-theme=dark] .pill.on{color:var(--accent)}
.pill select{border:0;background:transparent;outline:0;padding:0;font-size:12.5px;cursor:pointer}
.pill select option{background:var(--panel)}
.tools .sp{flex:1}
.hint{color:var(--faint);font-size:12px}
.send{width:34px;height:34px;border-radius:10px;border:0;background:var(--accent);color:#fff;display:grid;place-items:center;transition:background .15s,opacity .15s}
.send:hover{background:var(--accent-2)}
.send:disabled{opacity:.35;cursor:default}
.send svg{width:18px;height:18px;stroke-width:2.2}
.footnote{text-align:center;color:var(--faint);font-size:11.5px;margin-top:8px}
.toast{position:fixed;left:50%;bottom:110px;transform:translateX(-50%) translateY(10px);background:var(--text);color:var(--bg);padding:7px 14px;border-radius:10px;font-size:13px;opacity:0;transition:.2s;pointer-events:none}
.toast.show{opacity:1;transform:translateX(-50%)}

@media (max-width:820px){
  aside{position:fixed;z-index:10;inset:0 auto 0 0;margin-left:-290px;box-shadow:var(--shadow)}
  body.side-open aside{margin-left:0}
  #menu{display:grid}
  .examples{grid-template-columns:1fr}
  .col{padding:8px 14px 20px}.composer-wrap{padding:0 12px 12px}
  .hint{display:none}
}
</style></head>
<body>
<aside>
  <div class="brand">
    <div class="logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9h13v5a6 6 0 0 1-6 6h-1a6 6 0 0 1-6-6z"/><path d="M17 11h1.5a2.5 2.5 0 0 1 0 5H17"/><path d="M8 3c-.5 1 .5 2 0 3M12 3c-.5 1 .5 2 0 3"/></svg></div>
    <div><b>Espresso Studio</b><small>words → vector pictures</small></div>
  </div>
  <button class="newbtn" id="new"><svg class="i" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>New picture</button>
  <label class="search"><svg class="i" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><input id="q" placeholder="Search history"></label>
  <div id="list"></div>
  <div class="sidefoot"><span class="dot" id="health"></span><span id="htext">Connected</span><span class="sp"></span>
    <button class="iconbtn" id="theme" title="Toggle theme"><svg class="i" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg></button></div>
</aside>

<main>
  <header id="hdr">
    <button class="iconbtn" id="menu"><svg class="i" viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button>
    <span class="title">All pictures</span><span class="count" id="count"></span><span class="sp"></span>
  </header>
  <div id="feed"><div class="col">
    <section id="empty">
      <h1><span class="spark">✻</span> What should we draw?</h1>
      <p>Drawings, textbook diagrams, charts and maps — returned as live SVG.</p>
      <div class="examples" id="examples"></div>
    </section>
    <div id="turns"></div>
  </div></div>
  <div class="composer-wrap">
    <div class="composer">
      <textarea id="ta" rows="1" placeholder="Describe a picture — “a labelled plant cell”, “map of Peru”, “pie chart of…”"></textarea>
      <div class="tools">
        <button class="pill" id="labels" title="Name each part of a drawing"><svg class="i" viewBox="0 0 24 24"><path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.2"/></svg>Labels</button>
        <label class="pill" title="Language of a drawing's labels"><svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg><select id="lang"></select></label>
        <button class="pill" id="photo" title="Also return a matching photo"><svg class="i" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m21 16-5-5-8 8"/></svg>Photo</button>
        <span class="sp"></span><span class="hint">↵ send · ⇧↵ new line</span>
        <button class="send" id="send" disabled title="Send"><svg class="i" viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button>
      </div>
    </div>
    <div class="footnote">Powered by F13 Espresso · one picture per request · history saved locally</div>
  </div>
</main>
<div class="toast" id="toast"></div>

<script>
const $ = id => document.getElementById(id);
const LANGS = "en fr de es it pt-PT pt-BR nl ca eu gl cy ga mt sv da nb fi is pl cs sk hu sl hr ro et lv lt bg sr sr-Latn bs mk sq el tr uk ru be zh-Hans zh-Hant ja ko id ms fil vi th hi bn ar fa ur he".split(" ");
const EXAMPLES = [
  ["Drawing", "an espresso machine", {labels: true}],
  ["Diagram", "the human heart, labelled", {photo: true}],
  ["Chart", "flowchart of how a pull request gets merged", {}],
  ["Map", "map of Kazakhstan with Almaty and Astana marked", {}],
];
const GLYPHS = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];
const VERBS = ["Brewing", "Sketching", "Pulling a shot", "Tamping", "Inking", "Vectorizing", "Frothing", "Plotting", "Steaming"];
const ICON = {
  play: '<path d="M7 4v16l13-8z"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>',
  down: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  img: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m21 16-5-5-8 8"/>',
  redo: '<path d="M3 12a9 9 0 0 1 15.5-6.2L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15.5 6.2L3 16"/><path d="M3 21v-5h5"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  drawing: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  diagram: '<circle cx="12" cy="12" r="2.5"/><circle cx="12" cy="12" r="9"/><path d="M12 3v6.5M21 12h-6.5"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  map: '<path d="m9 4-6 2v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
};
const icon = (n, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24">${ICON[n]}</svg>`;

const state = {items: [], labels: false, photo: false, language: "en"};
let seq = 0;

/* ---------- helpers ---------- */
function kindOf(p) {
  p = p.toLowerCase();
  if (/\bmap\b|\bthe (rhine|danube|nile|amazon)\b/.test(p)) return "map";
  if (/chart|\bplot\b|gantt|timeline|flowchart|sequence diagram|decision tree|mind map|org chart|venn|matrix|cycle diagram/.test(p)) return "chart";
  if (/diagram|labell?ed|model of|structure of|cross-section|\bcycle\b|layers of|phases of|graph of|number line|spectrum|circuit|\bscale\b/.test(p)) return "diagram";
  return "drawing";
}
function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 1600); }
function download(blob, name) { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); }
function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "espresso"; }
function fmtKB(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
// Several SVGs on one page share an id namespace: prefix each picture's ids so clip paths and gradients don't collide.
function scopeIds(s, p) {
  const ids = new Set([...s.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
  if (!ids.size) return s;
  return s.replace(/\sid="([^"]+)"/g, (m, id) => ` id="${p}${id}"`)
          .replace(/url\(\s*['"]?#([^)'"]+)['"]?\s*\)/g, (m, id) => ids.has(id) ? `url(#${p}${id})` : m)
          .replace(/href="#([^"]+)"/g, (m, id) => ids.has(id) ? `href="#${p}${id}"` : m);
}

/* ---------- sidebar ---------- */
function renderSide() {
  const q = $("q").value.trim().toLowerCase(), list = $("list");
  list.innerHTML = "";
  const now = new Date(), day = 864e5;
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const bucket = t => t >= startToday ? "Today" : t >= startToday - day ? "Yesterday" : t >= startToday - 7 * day ? "Previous 7 days" : "Older";
  let last = null;
  [...state.items].reverse().filter(it => !q || it.prompt.toLowerCase().includes(q)).forEach(it => {
    const b = bucket(it.created);
    if (b !== last) { list.appendChild(el("div", "group", b)); last = b; }
    const btn = el("button", "hitem " + (it.status || ""));
    btn.innerHTML = icon(kindOf(it.prompt), "i k");
    const sp = el("span"); sp.textContent = it.prompt; btn.appendChild(sp);
    btn.title = it.prompt;
    btn.onclick = () => focusTurn(it);
    list.appendChild(btn);
  });
  if (!list.children.length) list.appendChild(el("div", "group", q ? "No matches" : "No pictures yet"));
  const n = state.items.filter(i => i.status === "ok").length;
  $("count").textContent = n ? `· ${n} picture${n > 1 ? "s" : ""}` : "";
  $("empty").style.display = state.items.length ? "none" : "";
}
function focusTurn(it) {
  document.body.classList.remove("side-open");
  if (!it._el) return;
  it._el.scrollIntoView({block: "start"});
  it._el.classList.add("flash"); setTimeout(() => it._el.classList.remove("flash"), 1200);
  document.querySelectorAll(".hitem").forEach(h => h.classList.toggle("active", h.title === it.prompt));
}

/* ---------- turns ---------- */
const lazy = new IntersectionObserver(entries => entries.forEach(e => {
  if (e.isIntersecting) { lazy.unobserve(e.target); loadArt(e.target._item); }
}), {root: $("feed"), rootMargin: "800px"});

function addTurn(it) {
  const t = el("article", "turn");
  it._el = t; t._item = it;
  const u = el("div", "user"), b = el("div", "bubble"); b.textContent = it.prompt; u.appendChild(b); t.appendChild(u);
  const tags = [];
  if (it.labels) tags.push("labels" + (it.language && it.language !== "en" ? ":" + it.language : ""));
  else if (it.language && it.language !== "en") tags.push("lang:" + it.language);
  if (it.photo) tags.push("photo");
  if (tags.length) t.appendChild(el("div", "opts", tags.map(x => `<span class="tag">${x}</span>`).join("")));
  t.appendChild(el("div", "reply"));
  $("turns").appendChild(t);
  renderTurn(it);
}

function renderTurn(it) {
  const r = it._el.querySelector(".reply");
  clearInterval(it._spin);
  r.innerHTML = "";
  if (it.status === "pending") {
    const m = el("div", "meta", `<span class="glyph">·</span><b class="verb"></b><span class="mono el">0s</span>`);
    r.appendChild(m); r.appendChild(el("div", "canvas", `<div class="skeleton"></div>`));
    let i = 0; const v = VERBS[Math.floor(Math.random() * VERBS.length)];
    const tick = () => {
      m.querySelector(".glyph").textContent = GLYPHS[i % GLYPHS.length];
      m.querySelector(".verb").textContent = VERBS[(VERBS.indexOf(v) + Math.floor(i / 25)) % VERBS.length] + "…";
      m.querySelector(".el").textContent = Math.floor((Date.now() - it.created) / 1000) + "s";
      i++;
    };
    tick(); it._spin = setInterval(tick, 120);
    return;
  }
  if (it.status === "error") {
    const e = it.error || {};
    r.appendChild(el("div", "meta", `<span class="glyph" style="color:var(--danger)">✕</span><b>Couldn’t draw that</b>`));
    const box = el("div", "errbox"); const c = el("code"); c.textContent = `${e.status || ""} ${e.code || "error"} — ${e.message || "Unknown error"}`; box.appendChild(c);
    r.appendChild(box);
    const a = el("div", "actions");
    a.appendChild(action("redo", "Retry", () => { removeItem(it); send(it.prompt, it); }));
    a.appendChild(action("pen", "Edit prompt", () => { reuse(it); removeItem(it); }));
    r.appendChild(a);
    return;
  }
  const kind = kindOf(it.prompt);
  r.appendChild(el("div", "meta", `<span class="glyph">✻</span><b>${kind[0].toUpperCase() + kind.slice(1)}</b>
    <span class="mono">${(it.duration_ms / 1000).toFixed(1)}s · ${fmtKB(it.bytes)}${it.has_photo ? " · +photo" : ""}</span>
    <span class="mono shapes"></span>`));
  const canvas = el("div", "canvas", `<div class="skeleton"></div>`);
  r.appendChild(canvas);
  if (it.has_photo) {
    const f = el("div", "fade", `${icon("pen")} Drawing <input type="range" min="0" max="100" value="100"> Photo ${icon("img")}`);
    f.querySelector("input").oninput = ev => { const art = canvas.querySelector(".art"); if (art) art.style.opacity = ev.target.value / 100; };
    r.appendChild(f);
  }
  const a = el("div", "actions");
  a.appendChild(action("play", "Animate", () => animate(it)));
  a.appendChild(action("copy", "Copy SVG", async () => { await navigator.clipboard.writeText(await raw(it)); toast("SVG copied"); }));
  a.appendChild(action("down", "SVG", async () => download(new Blob([await raw(it)], {type: "image/svg+xml"}), slug(it.prompt) + ".svg")));
  a.appendChild(action("img", "PNG", () => toPng(it)));
  a.appendChild(action("redo", "Reuse", () => reuse(it)));
  const del = action("trash", "Delete", () => {
    if (!del.classList.contains("confirm")) { del.classList.add("confirm"); del.lastChild.textContent = "Confirm"; setTimeout(() => { del.classList.remove("confirm"); del.lastChild.textContent = "Delete"; }, 2500); return; }
    fetch("/api/item/" + it.id, {method: "DELETE"}).then(() => { removeItem(it); toast("Deleted"); });
  });
  del.classList.add("danger"); a.appendChild(del);
  r.appendChild(a);
  lazy.observe(it._el);
}
function action(ic, label, fn) { const b = el("button", "act", icon(ic)); b.appendChild(document.createTextNode(label)); b.onclick = fn; return b; }
function removeItem(it) { clearInterval(it._spin); it._el?.remove(); state.items = state.items.filter(x => x !== it); renderSide(); }
function reuse(it) {
  $("ta").value = it.prompt; setToggle("labels", !!it.labels); setToggle("photo", !!it.photo);
  state.language = it.language || "en"; $("lang").value = state.language; autosize(); $("ta").focus();
}

async function raw(it) {
  if (!it._raw) it._raw = await (await fetch("/api/svg/" + it.id)).text();
  return it._raw;
}
async function loadArt(it) {
  const canvas = it._el.querySelector(".canvas");
  try {
    const s = scopeIds(await raw(it), "p" + (++seq) + "_");
    const frame = el("div", "frame"), art = el("div", "art", s);
    const svg = art.querySelector("svg");
    const vb = (svg.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number);
    let w = vb[2] || parseFloat(svg.getAttribute("width")) || 4, h = vb[3] || parseFloat(svg.getAttribute("height")) || 3;
    if (!svg.getAttribute("viewBox")) svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.removeAttribute("width"); svg.removeAttribute("height");
    frame.style.aspectRatio = `${w} / ${h}`;
    frame.style.maxWidth = `min(100%, ${Math.round(540 * w / h)}px)`;
    if (it.has_photo) { const img = el("img"); img.src = "/api/photo/" + it.id; img.alt = ""; frame.appendChild(img); }
    frame.appendChild(art);
    canvas.innerHTML = ""; canvas.appendChild(frame);
    const n = svg.querySelectorAll("path,line,polyline,polygon,circle,ellipse,rect,text").length;
    const sh = it._el.querySelector(".shapes"); if (sh) sh.textContent = `· ${n} shapes`;
  } catch (e) { canvas.innerHTML = `<div class="errbox"><code>Could not load this picture</code></div>`; }
}

/* Draw every shape stroke by stroke, then fill it in — only possible because the picture is vector. */
function animate(it) {
  const svg = it._el.querySelector(".art svg"); if (!svg) return;
  const art = it._el.querySelector(".art"); art.style.opacity = 1;
  const range = it._el.querySelector(".fade input"); if (range) range.value = 100;
  const shapes = [...svg.querySelectorAll("path,line,polyline,polygon,circle,ellipse,rect")].filter(e => !e.closest("defs,clipPath,mask,pattern,symbol"));
  const texts = [...svg.querySelectorAll("text")];
  const step = Math.min(60, Math.max(3, 2600 / Math.max(shapes.length, 1)));
  shapes.forEach((s, i) => {
    let len; try { len = s.getTotalLength(); } catch { return; }
    if (!len) return;
    const cs = getComputedStyle(s);
    const color = cs.stroke !== "none" ? cs.stroke : (cs.fill !== "none" && !cs.fill.startsWith("url") ? cs.fill : "#555");
    const o = {stroke: s.style.stroke, sw: s.style.strokeWidth, fo: s.style.fillOpacity, da: s.style.strokeDasharray, dof: s.style.strokeDashoffset, tr: s.style.transition};
    Object.assign(s.style, {transition: "none", stroke: color, strokeWidth: cs.stroke !== "none" ? cs.strokeWidth : "1.2", strokeDasharray: len, strokeDashoffset: len, fillOpacity: 0});
    s.getBoundingClientRect();
    setTimeout(() => {
      s.style.transition = "stroke-dashoffset .9s ease, fill-opacity .6s ease .7s";
      s.style.strokeDashoffset = 0; s.style.fillOpacity = o.fo || 1;
      setTimeout(() => Object.assign(s.style, {transition: o.tr, stroke: o.stroke, strokeWidth: o.sw, strokeDasharray: o.da, strokeDashoffset: o.dof}), 1700);
    }, i * step);
  });
  texts.forEach(t => { t.style.transition = "none"; t.style.opacity = 0; t.getBoundingClientRect();
    setTimeout(() => { t.style.transition = "opacity .5s"; t.style.opacity = 1; }, shapes.length * step + 600); });
}

async function toPng(it) {
  const s = await raw(it);
  const url = URL.createObjectURL(new Blob([s], {type: "image/svg+xml"}));
  const img = new Image();
  try {
    await new Promise((ok, bad) => { img.onload = ok; img.onerror = bad; img.src = url; });
    const k = Math.max(1, 2048 / Math.max(img.naturalWidth || 1024, img.naturalHeight || 1024));
    const c = document.createElement("canvas");
    c.width = Math.round((img.naturalWidth || 1024) * k); c.height = Math.round((img.naturalHeight || 1024) * k);
    const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);
    c.toBlob(b => download(b, slug(it.prompt) + ".png"), "image/png");
  } catch { toast("PNG export failed"); }
  URL.revokeObjectURL(url);
}

/* ---------- sending ---------- */
async function send(prompt, opts) {
  prompt = prompt.trim(); if (!prompt) return;
  const it = {prompt, labels: opts.labels, photo: opts.photo, language: opts.language, created: Date.now(), status: "pending"};
  state.items.push(it); addTurn(it); renderSide();
  requestAnimationFrame(() => it._el.scrollIntoView({block: "start"}));
  try {
    const r = await fetch("/api/draw", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({prompt, labels: it.labels, photo: it.photo, language: it.language})});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign({status: r.status}, d.error || {message: r.statusText});
    const pendingCreated = it.created;
    Object.assign(it, d, {status: "ok", created: pendingCreated});
  } catch (e) {
    it.status = "error"; it.error = e instanceof Error ? {message: e.message} : e;
  }
  renderTurn(it); renderSide();
  if (it.status === "ok" && document.hidden) document.title = "✻ Ready — Espresso Studio";
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) document.title = "Espresso Studio"; });

/* ---------- composer ---------- */
const ta = $("ta");
function autosize() { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; $("send").disabled = !ta.value.trim(); }
function submit() { if (!ta.value.trim()) return; send(ta.value, {labels: state.labels, photo: state.photo, language: state.language}); ta.value = ""; autosize(); }
ta.addEventListener("input", autosize);
ta.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });
$("send").onclick = submit;
function setToggle(k, v) { state[k] = v; $(k).classList.toggle("on", v); }
$("labels").onclick = () => setToggle("labels", !state.labels);
$("photo").onclick = () => setToggle("photo", !state.photo);
LANGS.forEach(l => $("lang").appendChild(new Option(l, l)));
$("lang").onchange = e => { state.language = e.target.value; };
$("new").onclick = () => { ta.value = ""; autosize(); ta.focus(); document.body.classList.remove("side-open"); $("feed").scrollTop = $("feed").scrollHeight; };
$("q").oninput = renderSide;
$("menu").onclick = () => document.body.classList.toggle("side-open");
$("feed").addEventListener("scroll", () => $("hdr").classList.toggle("scrolled", $("feed").scrollTop > 4));
document.addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("q").focus(); } });

EXAMPLES.forEach(([k, p, o]) => {
  const b = el("button", "ex"); b.innerHTML = `<small>${k}</small>`; b.appendChild(document.createTextNode(p));
  if (o.labels) b.appendChild(el("span", "tag", "labels"));
  if (o.photo) b.appendChild(el("span", "tag", "photo"));
  b.onclick = () => { setToggle("labels", !!o.labels); setToggle("photo", !!o.photo); send(p, {labels: !!o.labels, photo: !!o.photo, language: state.language}); };
  $("examples").appendChild(b);
});

/* ---------- theme ---------- */
function setTheme(t) { document.documentElement.dataset.theme = t; try { localStorage.setItem("es-theme", t); } catch {} }
let saved = null; try { saved = localStorage.getItem("es-theme"); } catch {}
setTheme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

/* ---------- boot ---------- */
(async () => {
  try {
    const items = await (await fetch("/api/history")).json();
    items.forEach(it => { it.status = "ok"; state.items.push(it); addTurn(it); });
  } catch { $("health").style.background = "var(--danger)"; $("htext").textContent = "Server offline"; }
  renderSide(); autosize();
  $("feed").style.scrollBehavior = "auto"; $("feed").scrollTop = $("feed").scrollHeight; $("feed").style.scrollBehavior = "";
  ta.focus();
})();
</script>
</body></html>"""


def item_path(item_id, ext):
    return HIST / f"{item_id}.{ext}"


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _id(self, prefix):
        item_id = urlparse(self.path).path[len(prefix):]
        return item_id if ID_RE.match(item_id) else None

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/api/history":
            items = []
            for f in HIST.glob("*.json"):
                try:
                    items.append(json.loads(f.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    pass
            return self._send(200, sorted(items, key=lambda i: i.get("created", 0)))
        for prefix, ext, ctype in (("/api/svg/", "svg", "image/svg+xml"), ("/api/photo/", "png", "image/png")):
            if path.startswith(prefix):
                item_id = self._id(prefix)
                f = item_id and item_path(item_id, ext)
                if f and f.exists():
                    return self._send(200, f.read_bytes(), ctype)
        self._send(404, {"error": {"code": "not_found", "message": "Not found"}})

    def do_DELETE(self):
        item_id = self._id("/api/item/")
        if not item_id:
            return self._send(404, {"error": {"code": "not_found", "message": "Not found"}})
        for ext in ("json", "svg", "png"):
            item_path(item_id, ext).unlink(missing_ok=True)
        print(f"deleted {item_id}")
        self._send(200, {"ok": True})

    def do_POST(self):
        if urlparse(self.path).path != "/api/draw":
            return self._send(404, {"error": {"code": "not_found", "message": "Not found"}})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            prompt = str(req["prompt"]).strip()
        except (ValueError, KeyError):
            return self._send(400, {"error": {"code": "invalid_request", "message": "Send {prompt: ...}"}})
        opts = {"labels": bool(req.get("labels")), "language": str(req.get("language") or "en"),
                "photo": bool(req.get("photo"))}
        payload = {"model": "espresso", "messages": [{"role": "user", "content": prompt}], **opts}
        api_req = urllib.request.Request(API, data=json.dumps(payload).encode(), headers={
            "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
        t0 = time.time()
        print(f"…    {prompt[:70]}")
        try:
            with urllib.request.urlopen(api_req, timeout=300) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read()
            try:
                json.loads(body)
            except ValueError:
                body = json.dumps({"error": {"code": "http_error", "message": body.decode(errors="replace")[:300]}}).encode()
            print(f"{e.code}  {prompt[:70]}")
            return self._send(e.code, body)
        except Exception as e:  # timeout, network, bad JSON
            print(f"ERR  {prompt[:70]}  ({e})")
            return self._send(504, {"error": {"code": "proxy_error", "message": str(e)}})

        svg = data["choices"][0]["message"]["content"] or ""
        item_id = f"{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        photo_b64 = ((data.get("generated_image") or {}).get("image") or {}).get("b64_json")
        if photo_b64:
            item_path(item_id, "png").write_bytes(base64.b64decode(photo_b64))
        item_path(item_id, "svg").write_text(svg, encoding="utf-8")
        meta = {"id": item_id, "prompt": prompt, **opts, "has_photo": bool(photo_b64),
                "created": int(t0 * 1000), "duration_ms": int((time.time() - t0) * 1000),
                "bytes": len(svg.encode())}
        item_path(item_id, "json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        print(f"200  {prompt[:70]}  ({meta['duration_ms'] / 1000:.1f}s)")
        self._send(200, meta)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HIST.mkdir(exist_ok=True)
    for port in range(PORT, PORT + 20):  # if the port is busy (e.g. an old copy still running), take the next one
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            print(f"Port {port} is busy, trying {port + 1}…")
    else:
        raise SystemExit(f"No free port between {PORT} and {PORT + 19}.")
    KEY = os.environ.get("ESPRESSO_API_KEY") or input("Paste your Espresso API key: ").strip()
    url = f"http://localhost:{port}"
    print(f"Espresso Studio → {url}   (history: {HIST})   Ctrl+C to stop")
    webbrowser.open(url)
    server.serve_forever()
