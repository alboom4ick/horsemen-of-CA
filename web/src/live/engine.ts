/* ====================================================================================================
   LIVE — the picture on screen becomes a simulation.
   Espresso drew the SVG once; everything below moves its own vector parts in the browser:
   part index → SimSpec from Gemini (/api/simulate) → RK4 engine → bindings, drag, sliders, live plots.
   React draws the panels (components/LivePanel.tsx); this module drives the SVG and the fast-changing numbers.
   ==================================================================================================== */
import type {SimSpec} from "../lib/types";
import {fmt} from "../lib/util";
import {toast, useStore} from "../store/store";
import type {Env} from "./expr";
import {mapPt, mixColors, svgEl, unmapPt, type P2} from "./geom";
import {drawnCount, layoutParticles, moveParticles, mulberry32, type Box} from "./particles";
import type {Part, PartIndex} from "./indexParts";
import {advanceFlow, compileSpec, derive, flowDot, onCarrier, paramLimits, partMatrix, riderPos, stepSim, type Compiled, type Plot} from "./model";

const PALETTE = ["#0047FF", "#FF7A45", "#12A37A", "#8E5BB5"];

interface Drag { P: Part; grab: P2; id: string; eps: number; s: number; param?: SimSpec["params"][number]; last: number; pointerId: number; }
export const LIVE = {
  on: false, svg: null as SVGSVGElement | null, idx: null as PartIndex | null, c: null as Compiled | null, env: null as Env | null,
  playing: true, speed: 1, drag: null as Drag | null, raf: 0, last: 0, tick: 0,
  solved: false, solvedIn: 0, armed: false, t0: 0, vb0: [0, 0, 640, 480], vb: [0, 0, 640, 480],
  ov: null as SVGGElement | null, u: 1, say: (_t: string) => {},
};

/** DOM the panel registers, so the engine can update numbers 60 times a second without re-rendering React. */
export const liveDom = {
  params: new Map<string, {input: HTMLInputElement; output: HTMLOutputElement; show?: (v: number, text: string) => void}>(),
  readouts: [] as (HTMLElement | null)[],
  particles: [] as (HTMLElement | null)[],
  time: null as HTMLElement | null,
};

/** Spoken event lines. The same line (a ball that keeps bouncing) speaks at most once per `repeat` ms; different lines
    (stage 1, stage 2…) are all said, one after another, because narrate() cuts off whatever is still playing. */
export function makeSayer(speak: (text: string) => void, repeat = 6000) {
  const saidAt = new Map<string, number>(), queue: string[] = []; let until = 0;
  const flush = (now: number) => {
    if (!queue.length || now < until) return;
    const text = queue.shift()!; until = now + Math.min(6000, 1200 + 60 * text.length);   // roughly how long it takes to say
    speak(text);
  };
  const say = (text: string, now: number) => {
    if (!text || queue.includes(text) || now - (saidAt.get(text) ?? -Infinity) < repeat) return;
    saidAt.set(text, now); queue.push(text); if (queue.length > 3) queue.shift();   // never fall far behind the run
    flush(now);
  };
  return {say, flush, clear: () => { saidAt.clear(); queue.length = 0; until = 0; }};
}
const sayer = makeSayer(text => LIVE.say(text));

/** One group of particles: dots in the overlay, laid out once for `max` and shown up to the current count. */
interface Swarm { spec: NonNullable<SimSpec["particles"]>[number]; box: Box; pts: P2[]; els: SVGCircleElement[]; rnd: () => number; r: number; }
let swarms: Swarm[] = [];

const set = useStore.setState;
function setLive(p: Partial<ReturnType<typeof useStore.getState>["live"]>) { set(s => ({live: {...s.live, ...p}})); }

export function resetState(C: Compiled, env: Env, keep?: Env | null) {
  env.t = 0; C.spec.state.forEach(s => (env[s.id] = keep && Number.isFinite(keep[s.id]) ? keep[s.id] : s.init)); derive(C, env);
  C.events.forEach(ev => (ev.was = !!ev.when(env))); C.plots.forEach(pl => { pl.data = []; pl.lo = pl.hi = undefined; }); C.trails.forEach(t => (t.pts = []));
  LIVE.solved = false; LIVE.armed = !!C.check && !C.check(env); LIVE.t0 = performance.now(); showChallenge();
}

export function showChallenge() {
  const ch = LIVE.c?.spec.challenge; const ui = useStore.getState().live.ui; if (!ui) return;
  setLive({ui: {...ui, challenge: ch ? {goal: ch.goal, solved: LIVE.solved, solvedIn: LIVE.solvedIn} : null}});
}

export function loadSpec(spec: SimSpec, opts: {keep?: boolean; state?: Env | null} = {}) {
  clearVisuals();
  const C = compileSpec(spec, LIVE.idx!), old = LIVE.env, env: Env = Object.create(null);
  spec.params.forEach(p => (env[p.id] = p.value));
  const keep = opts.keep && old ? Object.assign({}, old, opts.state || {}) : (opts.state || null);
  LIVE.c = C; LIVE.env = env;
  C.lim = {}; spec.params.forEach(p => (C.lim[p.id] = [p.min, p.max]));
  buildUi(C, spec);
  resetState(C, env, keep);
  C.lim = paramLimits(C, env);
  spec.params.forEach(p => (env[p.id] = Math.min(Math.max(env[p.id], C.lim[p.id][0]), C.lim[p.id][1]))); derive(C, env);
  // a state variable that slides a rider along its carrier stops at the carrier's end
  C.guards = [];
  C.parts.filter(P => P.parent && P.tf.length).forEach(P => C.ids.forEach(id => {
    const v = env[id], eps = 1e-3 * Math.max(1, Math.abs(v)), a = riderPos(P, env);
    env[id] = v + eps; derive(C, env); const b = riderPos(P, env); env[id] = v; derive(C, env);
    if (Math.abs(b - a) > 1e-9) C.guards.push({P, id, ok: onCarrier(P, env)});
  }));
  if (opts.keep && old) env.t = old.t;
  if ("keep" in opts) {   // a what-if reload: the stage on screen is not news, so its line must not cut off the reply being spoken
    derive(C, env); const probe: Env = Object.assign(Object.create(null), env, {t: Math.max(env.t, 1e-9)});
    C.events.forEach(ev => (ev.was = !!ev.when(probe)));
  }
  buildUi(C, spec);   // again, now with the narrowed slider ranges
  spec.params.forEach(p => (C.sync[p.id] = () => syncParam(p.id)));
  // a reused slider only gets a new defaultValue from React, which does not move a thumb that was dragged: write the value
  spec.params.forEach(p => syncParam(p.id));
  LIVE.ov = svgEl("g", {class: "lv-ov"}, LIVE.svg!);
  LIVE.u = Math.max(LIVE.vb0[2], LIVE.vb0[3]) / 640;
  const u = LIVE.u;
  C.trails.forEach(t => (t.el = svgEl("polyline", {fill: "none", stroke: t.color, "stroke-width": 1.6 * u, "stroke-opacity": 0.55, "stroke-linejoin": "round"}, LIVE.ov!)));
  C.flows.forEach(fl => (fl.dots = Array.from({length: fl.count}, () => svgEl("circle", {r: 3 * u, fill: fl.color}, LIVE.ov!))));
  C.vectors.forEach(v => {
    v.g = svgEl("g", {}, LIVE.ov!);
    v.line = svgEl("line", {stroke: v.color, "stroke-width": 2.6 * u, "stroke-linecap": "round"}, v.g);
    v.head = svgEl("polygon", {fill: v.color}, v.g);
    v.text = svgEl("text", {fill: v.color, "font-size": 12 * u, "font-weight": 600, "text-anchor": "middle", "paint-order": "stroke", stroke: "#fff", "stroke-width": 3 * u}, v.g);
    v.text.textContent = v.label;
  });
  swarms = (spec.particles || []).map((sp, gi) => {
    const part = sp.part ? LIVE.idx!.byKey.get(sp.part) : null, box = (part ? part.bbox : LIVE.vb0) as Box, seed = gi + 1;
    return {spec: sp, box, pts: layoutParticles(sp.max, box, seed), els: [], rnd: mulberry32(seed), r: 0.012 * Math.min(box[2], box[3])};
  });
  C.parts.forEach(P => { if (P.moves) P.els.forEach(e => e.classList.add("lv-grab")); });
  render(0);
}

function buildUi(C: Compiled, spec: SimSpec) {
  const env = LIVE.env!;
  const grab = C.parts.filter(P => P.moves).map(P => P.label || P.name || P.key).slice(0, 3);
  setLive({ui: {
    title: spec.title || "", explain: spec.explain || "",
    params: spec.params.map(p => ({id: p.id, label: p.label, unit: p.unit, min: C.lim[p.id][0], max: C.lim[p.id][1], value: env[p.id], widget: p.widget, options: p.options})),
    readouts: C.readouts.map(id => ({id, label: C.meta[id]?.label || id})),
    challenge: spec.challenge ? {goal: spec.challenge.goal, solved: LIVE.solved, solvedIn: LIVE.solvedIn} : null,
    whatIf: spec.what_if || [], plots: C.plots.length,
    tip: grab.length ? "Grab and drag: " + grab.join(", ") : "",
    presets: spec.presets || [],
    particles: (spec.particles || []).map(sp => ({label: sp.label || C.meta[sp.count_from]?.label || sp.count_from, color: sp.color})),
  }});
}

/** Slider moved by the learner. */
export function setParam(id: string, value: number) {
  const C = LIVE.c, env = LIVE.env; if (!C || !env) return;
  const lim = C.lim[id]; if (lim && Number.isFinite(value)) value = Math.min(Math.max(value, lim[0]), lim[1]);
  env[id] = value; derive(C, env); syncParam(id, true);
}
/** A preset button: every entry goes through setParam (clamped), and the controls are redrawn from the new values. */
export function applyPreset(values: Record<string, number>) {
  for (const id in values) if (LIVE.c?.lim[id]) { setParam(id, values[id]); syncParam(id); }
}
export function syncParam(id: string, outputOnly = false) {
  const r = liveDom.params.get(id), env = LIVE.env, C = LIVE.c; if (!r || !env || !C) return;
  if (r.show) { r.show(env[id], fmt(env[id])); return; }   // toggle / select / stepper draw themselves
  if (!outputOnly) r.input.value = String(env[id]);
  const unit = C.meta[id]?.unit; r.output.textContent = fmt(env[id]) + (unit ? " " + unit : "");
}
export function registerPlot(i: number, cv: HTMLCanvasElement | null) { const pl = LIVE.c?.plots[i]; if (pl) pl.cv = cv; }

export function clearVisuals() {
  sayer.clear();   // nothing queued outlives the model it belongs to
  if (!LIVE.idx) return;
  LIVE.ov?.remove(); LIVE.ov = null; swarms.forEach(s => s.els.forEach(c => c.remove())); swarms = [];
  LIVE.idx.list.forEach(P => {
    P.els.forEach(e => { e.removeAttribute("transform"); e.classList.remove("lv-grab"); (e as SVGElement).style.opacity = ""; });
    P.followers.forEach(f => { if (f.t0) f.el.setAttribute("transform", f.t0); else f.el.removeAttribute("transform"); });
    P.shapes.forEach(s => { s.style.fill = s.style.stroke = s.style.strokeWidth = s.style.strokeDasharray = s.style.strokeDashoffset = ""; });
  });
}

/* ---------- the frame: advance, move the parts, draw the plots ---------- */
export function frame(now: number) {
  if (!LIVE.on) return;
  const real = Math.min(0.05, Math.max(0, (now - LIVE.last) / 1000)); LIVE.last = now;
  const C = LIVE.c!, run = LIVE.playing && !LIVE.drag;
  if (run) advance(real * LIVE.speed * C.ts);
  render(run ? real * LIVE.speed : 0);
  sayer.flush(now);
  LIVE.raf = requestAnimationFrame(frame);
}
export function advance(simDt: number) {
  const C = LIVE.c!, env = LIVE.env!, n = 16, h = simDt / n;
  for (let i = 0; i < n; i++) {
    const before = C.guards.map(g => env[g.id]);
    if (!stepSim(C, env, h, liveSay)) { setPlaying(false); resetState(C, env); toast("The numbers ran away, so I restarted the run. Try gentler settings."); break; }
    C.guards.forEach((g, k) => {   // reached the end of what it sits on: stay there, lose the speed
      const now = onCarrier(g.P, env);
      if (g.ok && !now) { env[g.id] = before[k]; C.vel[g.id].forEach(v => (env[v] = 0)); derive(C, env); } else g.ok = now;
    });
  }
  for (const pl of C.plots) {
    if (pl.xy) { pl.data.push([env[pl.xy[0]], env[pl.xy[1]]]); if (pl.data.length > 1500) pl.data.shift(); }
    else { pl.data.push([env.t, ...pl.series.map(id => env[id])]); const win = 10 * C.ts; while (pl.data.length > 2 && pl.data[0][0] < env.t - win) pl.data.shift(); }
  }
  const won = !!C.check && !LIVE.solved && !!C.check(env);
  if (C.check && !LIVE.armed && !won) LIVE.armed = true;   // a goal that is already met at the start only counts after it was lost once
  if (won && LIVE.armed) {
    LIVE.solved = true; LIVE.solvedIn = (performance.now() - LIVE.t0) / 1000; showChallenge();
    toast("Challenge solved!"); liveSay("Challenge solved. Nicely done.");
  }
}
function liveSay(text: string) { sayer.say(text, performance.now()); }

export function render(dt: number) {
  const C = LIVE.c!, env = LIVE.env!, u = LIVE.u;
  for (const P of C.parts) {
    if (P.moves) {
      const M = partMatrix(P, env);
      if (M.every(Number.isFinite)) {
        P.M = M; const m = "matrix(" + M.map(v => +v.toFixed(4)).join(" ") + ")";
        P.els.forEach(e => e.setAttribute("transform", m));
        P.followers.forEach(f => { if (!f.anchor) return; const q = mapPt(M, f.anchor); f.el.setAttribute("transform", "translate(" + (q[0] - f.anchor[0]).toFixed(2) + " " + (q[1] - f.anchor[1]).toFixed(2) + ") " + f.t0); });
      }
    }
    for (const b of P.styles) {
      const v = b.f(env); if (!Number.isFinite(v)) continue;
      if (b.attr === "opacity") P.els.forEach(e => ((e as SVGElement).style.opacity = String(Math.min(Math.max(v, 0), 1))));
      else if (b.attr === "strokeWidth") P.shapes.forEach(s => (s.style.strokeWidth = String(Math.max(v, 0))));
      else if (b.attr === "dashFlow") {
        P.dash += v * dt;
        P.shapes.forEach(s => { if ((s.getAttribute("stroke") || "none") === "none") return; s.style.strokeDasharray = 7 * u + " " + 6 * u; s.style.strokeDashoffset = String(-P.dash); });
      } else {
        const col = mixColors(b.colors, (v - b.range[0]) / (b.range[1] - b.range[0]));
        P.shapes.forEach(s => { const cur = s.getAttribute(b.attr); if ((cur && cur !== "none") || (b.attr === "fill" && !cur)) (s.style as unknown as Record<string, string>)[b.attr] = col; });
      }
    }
  }
  for (const t of C.trails) {
    if (dt > 0) { const q = mapPt(t.P.M, t.P.center), l = t.pts[t.pts.length - 1]; if (!l || Math.hypot(q[0] - l[0], q[1] - l[1]) > 1.5 * u) { t.pts.push(q); if (t.pts.length > 400) t.pts.shift(); } }
    t.el?.setAttribute("points", t.pts.map(q => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" "));
  }
  for (const fl of C.flows) {
    advanceFlow(fl, fl.speed(env), dt);
    fl.dots?.forEach((d, i) => { const q = flowDot(fl, i); d.setAttribute("cx", q[0].toFixed(1)); d.setAttribute("cy", q[1].toFixed(1)); });
  }
  for (const v of C.vectors) {
    const a: P2 = Array.isArray(v.at) ? v.at : mapPt((v.at as Part).M, (v.at as Part).center), dx = v.dx(env), dy = v.dy(env), len = Math.hypot(dx, dy);
    if (!Number.isFinite(len) || len < 2 * u) { v.g!.setAttribute("visibility", "hidden"); continue; }
    v.g!.setAttribute("visibility", "visible");
    const k = Math.min(1, 400 * u / len), ex = a[0] + dx * k, ey = a[1] + dy * k, ux = dx / len, uy = dy / len, hs = 8 * u;
    v.line!.setAttribute("x1", String(a[0])); v.line!.setAttribute("y1", String(a[1])); v.line!.setAttribute("x2", String(ex - ux * hs)); v.line!.setAttribute("y2", String(ey - uy * hs));
    v.head!.setAttribute("points", [[ex, ey], [ex - ux * hs * 1.5 - uy * hs * 0.6, ey - uy * hs * 1.5 + ux * hs * 0.6], [ex - ux * hs * 1.5 + uy * hs * 0.6, ey - uy * hs * 1.5 - ux * hs * 0.6]].map(q => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" "));
    v.text!.setAttribute("x", String(ex + ux * 14 * u)); v.text!.setAttribute("y", String(ey + uy * 14 * u + 4 * u));
  }
  if (LIVE.tick++ % 5 === 0) {
    C.readouts.forEach((id, i) => { const cell = liveDom.readouts[i]; if (cell) cell.textContent = fmt(env[id]) + (C.meta[id]?.unit ? " " + C.meta[id].unit : ""); });
    if (liveDom.time) liveDom.time.textContent = "t = " + fmt(Math.round(env.t * 100) / 100) + " s";
    swarms.forEach((s, i) => { const cell = liveDom.particles[i], v = env[s.spec.count_from]; if (cell) cell.textContent = Number.isFinite(v) ? fmt(Math.round(v)) : "–"; });
  }
  drawParticles(dt);
  C.plots.forEach(drawPlot);
  camera();
}

function drawParticles(dt: number) {
  const env = LIVE.env!; if (!LIVE.ov) return;
  for (const s of swarms) {
    const n = drawnCount(env[s.spec.count_from], s.spec.max);
    while (s.els.length < n) s.els.push(svgEl("circle", {r: s.r, fill: s.spec.color, "fill-opacity": 0.85}, LIVE.ov));
    while (s.els.length > n) s.els.pop()!.remove();
    moveParticles(s.pts.slice(0, n), s.box, s.spec.motion, dt, s.rnd);
    s.els.forEach((c, i) => { c.setAttribute("cx", s.pts[i][0].toFixed(1)); c.setAttribute("cy", s.pts[i][1].toFixed(1)); });
  }
}

/** Follow the action: the viewBox grows (up to 2.5x) to keep every moving part in the picture, and eases back afterwards. */
function camera() {
  const v = LIVE.vb0, cur = LIVE.vb, m = 0.04 * Math.max(v[2], v[3]);
  let x0 = v[0], y0 = v[1], x1 = v[0] + v[2], y1 = v[1] + v[3];
  for (const P of LIVE.c!.parts) {
    if (!P.moves || !P.M) continue;
    const [bx, by, bw, bh] = P.bbox;
    for (const q of [[bx, by], [bx + bw, by], [bx, by + bh], [bx + bw, by + bh]] as P2[]) {
      const r = mapPt(P.M, q);
      if (r[0] < v[0]) x0 = Math.min(x0, r[0] - m); if (r[1] < v[1]) y0 = Math.min(y0, r[1] - m);
      if (r[0] > v[0] + v[2]) x1 = Math.max(x1, r[0] + m); if (r[1] > v[1] + v[3]) y1 = Math.max(y1, r[1] + m);
    }
  }
  x0 = Math.max(Math.min(x0, v[0]), v[0] - 0.75 * v[2]); x1 = Math.min(Math.max(x1, v[0] + v[2]), v[0] + 1.75 * v[2]);
  y0 = Math.max(Math.min(y0, v[1]), v[1] - 0.75 * v[3]); y1 = Math.min(Math.max(y1, v[1] + v[3]), v[1] + 1.75 * v[3]);
  const tgt = [x0, y0, x1 - x0, y1 - y0]; let moved = false;
  for (let i = 0; i < 4; i++) { const d = tgt[i] - cur[i]; if (Math.abs(d) > 0.05) { cur[i] += d * 0.14; moved = true; } }
  if (moved) LIVE.svg!.setAttribute("viewBox", cur.map(n => n.toFixed(2)).join(" "));
}

function drawPlot(pl: Plot) {
  const cv = pl.cv; if (!cv) return;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1; if (!W || !H) return;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const g = cv.getContext("2d")!; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const L = 46, R = 8, T = 20, B = 8, C = LIVE.c!, d = pl.data;
  g.font = "11px ui-sans-serif,system-ui,sans-serif"; g.textBaseline = "alphabetic"; g.fillStyle = "#5B6685"; g.textAlign = "left"; g.fillText(pl.title, 8, 13);
  if (!pl.xy && pl.series.length > 1) {
    let x = W - 8; g.textAlign = "right";
    pl.series.slice().reverse().forEach((id, j) => { const i = pl.series.length - 1 - j, name = C.meta[id]?.label || id; g.fillStyle = PALETTE[i % 4]; g.fillText(name, x, 13); x -= g.measureText(name).width + 12; });
  }
  if (d.length < 2) return;
  let xa: number, xb: number, lo = Infinity, hi = -Infinity;
  if (pl.xy) { xa = Infinity; xb = -Infinity; for (const q of d) { xa = Math.min(xa, q[0]); xb = Math.max(xb, q[0]); lo = Math.min(lo, q[1]); hi = Math.max(hi, q[1]); } }
  else { const win = 10 * C.ts; xb = Math.max(d[d.length - 1][0], win); xa = xb - win; for (const q of d) for (let j = 1; j < q.length; j++) { lo = Math.min(lo, q[j]); hi = Math.max(hi, q[j]); } }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return;
  const padY = (hi - lo) * 0.1 || Math.abs(hi) * 0.1 || 1; lo -= padY; hi += padY;
  pl.lo = pl.lo === undefined ? lo : Math.min(lo, pl.lo + (lo - pl.lo) * 0.08); pl.hi = pl.hi === undefined ? hi : Math.max(hi, pl.hi + (hi - pl.hi) * 0.08);
  if (xb - xa < 1e-12) { xa -= 1; xb += 1; } else if (pl.xy) { const px = (xb - xa) * 0.08; xa -= px; xb += px; }
  const plo = pl.lo, phi = pl.hi;
  const X = (v: number) => L + (v - xa) / (xb - xa) * (W - L - R), Y = (v: number) => T + (phi - v) / (phi - plo) * (H - T - B);
  g.strokeStyle = "#DFE5F2"; g.lineWidth = 1; g.beginPath(); g.moveTo(L, T); g.lineTo(L, H - B); g.lineTo(W - R, H - B); g.stroke();
  if (plo < 0 && phi > 0) { g.setLineDash([3, 3]); g.beginPath(); g.moveTo(L, Y(0)); g.lineTo(W - R, Y(0)); g.stroke(); g.setLineDash([]); }
  if (pl.xy && xa < 0 && xb > 0) { g.setLineDash([3, 3]); g.beginPath(); g.moveTo(X(0), T); g.lineTo(X(0), H - B); g.stroke(); g.setLineDash([]); }
  g.fillStyle = "#9AA3BC"; g.textAlign = "right"; g.font = "10px ui-monospace,Menlo,monospace"; g.fillText(fmt(phi), L - 4, T + 8); g.fillText(fmt(plo), L - 4, H - B);
  const n = pl.xy ? 1 : pl.series.length; g.lineWidth = 1.8; g.lineJoin = "round";
  for (let j = 0; j < n; j++) { g.strokeStyle = PALETTE[j % 4]; g.beginPath(); d.forEach((q, i) => { const x = X(q[0]), y = Y(q[j + 1]); if (i) g.lineTo(x, y); else g.moveTo(x, y); }); g.stroke(); }
  if (pl.xy) { const q = d[d.length - 1]; g.fillStyle = PALETTE[0]; g.beginPath(); g.arc(X(q[0]), Y(q[1]), 3.5, 0, 7); g.fill(); }
}

/* ---------- grab a part: the pointer pulls on whichever variable moves that part ---------- */
function svgPoint(e: PointerEvent): P2 | null {
  const m = LIVE.svg!.getScreenCTM(); if (!m) return null;
  const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()); return [q.x, q.y];
}
function partOf(target: EventTarget | null): Part | null {
  for (let n = target as Node | null; n && n !== LIVE.svg; n = n.parentNode) {
    const P = LIVE.c!.parts.find(P => P.moves && P.els.includes(n as Element)); if (P) return P;
  }
  return null;
}
function sensitivity(P: Part, grab: P2, id: string, eps: number): P2 {
  const env = LIVE.env!, v = env[id], a = mapPt(partMatrix(P, env), grab);
  env[id] = v + eps; derive(LIVE.c!, env); const b = mapPt(partMatrix(P, env), grab); env[id] = v; derive(LIVE.c!, env);
  return [(b[0] - a[0]) / eps, (b[1] - a[1]) / eps];
}
export function dragStart(e: PointerEvent) {
  if (LIVE.drag || e.button || (e.target as Element).closest("text.zt")) return;   // one finger holds a part; a second one does not take it over
  const P = partOf(e.target), q = P && svgPoint(e); if (!P || !q) return;
  const C = LIVE.c!, env = LIVE.env!, grab = unmapPt(partMatrix(P, env), q);
  let best: Omit<Drag, "P" | "grab" | "last" | "pointerId"> | null = null;   // prefer a state variable; fall back to a parameter (e.g. dragging a ramp changes its angle)
  for (const id of C.ids) {
    const eps = 1e-4 * Math.max(1, Math.abs(env[id])), J = sensitivity(P, grab, id, eps), s = Math.hypot(J[0], J[1]);
    if (Number.isFinite(s) && s > 1e-6 && (!best || s > best.s)) best = {id, eps, s};
  }
  if (!best) for (const p of C.spec.params) {
    const eps = (p.max - p.min) * 1e-4, J = sensitivity(P, grab, p.id, eps), s = Math.hypot(J[0], J[1]) * (p.max - p.min);
    if (Number.isFinite(s) && s > 1e-3 && (!best || s > best.s)) best = {id: p.id, eps, s, param: p};
  }
  if (!best) return;
  e.preventDefault(); LIVE.svg!.setPointerCapture(e.pointerId); LIVE.svg!.classList.add("lv-dragging");
  LIVE.drag = {P, grab, ...best, last: env[best.id], pointerId: e.pointerId};
}
export function dragMove(e: PointerEvent) {
  const D = LIVE.drag; if (!D || e.pointerId !== D.pointerId) return; const q = svgPoint(e); if (!q) return;
  const C = LIVE.c!, env = LIVE.env!;
  for (let k = 0; k < 4; k++) {   // a few Newton steps along the variable that moves this part
    const cur = mapPt(partMatrix(D.P, env), D.grab), J = sensitivity(D.P, D.grab, D.id, D.eps), jj = J[0] * J[0] + J[1] * J[1];
    if (!(jj > 1e-12)) break;
    let v = env[D.id] + ((q[0] - cur[0]) * J[0] + (q[1] - cur[1]) * J[1]) / jj;
    if (D.param) v = Math.min(Math.max(v, C.lim[D.id][0]), C.lim[D.id][1]);
    if (!Number.isFinite(v)) break;
    env[D.id] = v;
  }
  if (D.param) C.sync[D.id]?.(); else C.vel[D.id].forEach(v => (env[v] = 0));
  derive(C, env);
  if (!D.param) for (const g of C.guards) if (g.id === D.id && g.ok && !onCarrier(g.P, env)) { env[D.id] = D.last ?? env[D.id]; derive(C, env); return; }
  D.last = env[D.id];
}
export function dragEnd(e?: PointerEvent) {
  if (!LIVE.drag || (e && e.pointerId !== LIVE.drag.pointerId)) return;
  LIVE.drag = null; LIVE.svg?.classList.remove("lv-dragging");
  LIVE.c?.events.forEach(ev => (ev.was = !!ev.when(LIVE.env!)));
}

/* ---------- controls ---------- */
export function setPlaying(on: boolean) { LIVE.playing = on; setLive({playing: on}); }
export function setSpeed(s: number) { LIVE.speed = s; setLive({speed: s}); }
export function stepOnce() { if (!LIVE.on || !LIVE.c) return; setPlaying(false); advance(LIVE.c.ts / 30); }
export function restartRun() { if (!LIVE.on || !LIVE.c || !LIVE.env) return; resetState(LIVE.c, LIVE.env); setPlaying(true); }
export function resetAll() {
  if (!LIVE.on || !LIVE.c || !LIVE.env) return;
  const C = LIVE.c, env = LIVE.env;
  C.spec.params.forEach(p => {   // clamped like every other way of setting a parameter: a rider must not leave its carrier
    const [lo, hi] = C.lim[p.id] ?? [p.min, p.max]; env[p.id] = Math.min(Math.max(p.value, lo), hi); C.sync[p.id]?.();
  });
  resetState(C, env); setPlaying(true);
}
