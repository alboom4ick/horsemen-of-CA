/* ---------- 2. compile a SimSpec against the indexed parts, and the RK4 engine ---------- */
import {distToBox} from "../engine/parts";
import type {SimSpec} from "../lib/types";
import {compileExpr, type Env, type Fn} from "./expr";
import {hexRgb, mapPt, mmul, type Mat, type P2} from "./geom";
import type {Part, PartIndex, Transform} from "./indexParts";

const TF = ["translateX", "translateY", "rotate", "scale", "scaleX", "scaleY"];

export interface Plot { title: string; xy?: [string, string]; series: string[]; data: number[][]; lo?: number; hi?: number; cv?: HTMLCanvasElement | null; }
export interface Vector { label: string; at: P2 | Part; dx: Fn; dy: Fn; color: string; g?: SVGGElement; line?: SVGLineElement; head?: SVGPolygonElement; text?: SVGTextElement; }
export interface Trail { P: Part; color: string; pts: P2[]; el?: SVGPolylineElement; }
// len and phase are along the shape's own path; m maps that path to root space and k = root units per path unit
export interface Flow { P: Part; g: SVGGeometryElement; m: Mat | null; k: number; len: number; speed: Fn; count: number; color: string; phase: number; dots?: SVGCircleElement[]; }
export interface Event { when: Fn; say: string; was: boolean; set: [string, Fn][]; }
export interface Guard { P: Part; id: string; ok: boolean; }
export interface Compiled {
  spec: SimSpec; ids: string[]; ts: number; sync: Record<string, () => void>; parts: Part[];
  eq: Fn[]; derived: {id: string; f: Fn}[]; events: Event[]; check: Fn | null; vel: Record<string, string[]>;
  vectors: Vector[]; trails: Trail[]; flows: Flow[]; meta: Record<string, {label?: string; unit?: string}>;
  plots: Plot[]; readouts: string[]; lim: Record<string, [number, number]>; guards: Guard[];
}

function originOf(o: unknown, P: Part, byKey: Map<string, Part>): P2 {
  const [x, y, w, h] = P.bbox;
  if (Array.isArray(o) && o.length === 2 && o.every(Number.isFinite)) return o as P2;
  if (typeof o === "string") {
    const k = ({top: [x + w / 2, y], bottom: [x + w / 2, y + h], left: [x, y + h / 2], right: [x + w, y + h / 2]} as Record<string, P2>)[o];
    if (k) return k;
    if (byKey.has(o)) return byKey.get(o)!.center;
  }
  return [x + w / 2, y + h / 2];
}

/** Gemini says where a part goes on screen when its physical quantity grows ("up", "right"…). We measure what the binding
    really does at the drawn pose and flip it if it disagrees, so y-down and clockwise-positive never bite. */
function signFor(b: Transform, P: Part, base: Env, C: Compiled): number {
  const spin = b.attr === "rotate" && (b.dir === "clockwise" ? 1 : b.dir === "counterclockwise" ? -1 : 0);
  let dot = spin as number;   // > 0: a growing expr value already moves the part the stated way
  if (!spin) {
    const want = ({left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1]} as Record<string, P2>)[b.dir ?? ""]; if (!want) return 1;
    const got: P2 | null = b.attr === "translateX" ? [1, 0] : b.attr === "translateY" ? [0, 1] : b.attr === "rotate" ? [-(P.center[1] - b.origin[1]), P.center[0] - b.origin[0]] : null;
    if (!got) return 1;
    const len = Math.hypot(got[0], got[1]); dot = got[0] * want[0] + got[1] * want[1];
    // turning about (almost) its own centre: "up"/"down" says nothing about the direction, so do not guess
    if (b.attr === "rotate" && len < 0.12 * Math.hypot(P.bbox[2], P.bbox[3])) return 1;
    if (!(len > 1e-6) || Math.abs(dot) < 0.15 * len) return 1;
  }
  const named = b.src.match(/[A-Za-z_]\w*/g) || [], params = C.spec.params.map(p => p.id);
  const order = [...named.filter(x => C.ids.includes(x)), ...C.ids, ...named.filter(x => params.includes(x))];
  for (const id of order) {   // the quantity this binding follows: the first variable that actually changes it
    const v = base[id], eps = 1e-4 * Math.max(1, Math.abs(v));
    base[id] = v + eps; derive(C, base); const hi = b.f(base); base[id] = v - eps; derive(C, base); const lo = b.f(base); base[id] = v; derive(C, base);
    const d = hi - lo; if (!Number.isFinite(d) || Math.abs(d) < 1e-12) continue;
    // A minus sign written into the expression means the model already thought about screen direction: trust it as written.
    // The hint only corrects the naive form (value grows with the quantity), where both readings of the hint agree.
    return d > 0 && dot < 0 ? -1 : 1;
  }
  return 1;
}

export function compileSpec(spec: SimSpec, idx: PartIndex): Compiled {
  const C = {spec, ids: spec.state.map(s => s.id), ts: spec.time_scale && spec.time_scale > 0 ? spec.time_scale : 1, sync: {}, parts: []} as unknown as Compiled;
  C.eq = C.ids.map(id => compileExpr(spec.equations[id] ?? "0"));
  C.derived = (spec.derived || []).map(d => ({id: d.id, f: compileExpr(d.expr)}));
  C.events = (spec.events || []).map(ev => ({when: compileExpr(ev.when), say: ev.say || "", was: false, set: Object.entries(ev.set || {}).map(([id, x]) => [id, compileExpr(x)] as [string, Fn])}));
  C.check = spec.challenge ? compileExpr(spec.challenge.check) : null;
  // x' = v: while x is being dragged its velocity is held at zero
  C.vel = {}; C.ids.forEach(id => { const src = String(spec.equations[id] ?? "").trim(); C.vel[id] = C.ids.includes(src) && src !== id ? [src] : []; });
  idx.list.forEach(P => { P.tf = []; P.styles = []; P.M = null; P.dash = 0; P.moves = false; P.parent = null; P.pin = false; });
  const use = (key: unknown): Part | undefined => { const P = idx.byKey.get(String(key)); if (P && !C.parts.includes(P)) C.parts.push(P); return P; };
  for (const b of spec.bindings || []) {
    const P = use(b.part); if (!P) continue;
    const f = compileExpr(b.expr);
    if (TF.includes(b.attr)) { P.tf.push({attr: b.attr, f, src: String(b.expr), dir: b.increase_moves, origin: originOf(b.origin, P, idx.byKey), v0: 0, sign: 1}); P.moves = true; }
    else P.styles.push({attr: b.attr, f, range: b.range || [0, 1], colors: (b.colors || ["#9CC7F0", "#E5533C"]).map(hexRgb)});
  }
  for (const a of spec.attach || []) {   // the child inherits the carrier's motion: bound once, connected at every angle
    const P = use(a.part), Q = use(a.to); if (!P || !Q || P === Q) continue;
    let loop = false; for (let n: Part | null = Q, i = 0; n && i < 8; n = n.parent, i++) if (n === P) loop = true;
    if (loop) continue;
    P.parent = Q; P.pin = a.mode === "pin"; P.moves = true;
    if (P.pin) {   // an upright rider follows the point where it touches its carrier
      const [x, y, w, h] = P.bbox, qb = {x: Q.bbox[0], y: Q.bbox[1], w: Q.bbox[2], h: Q.bbox[3]};
      P.pinAt = ([[x + w / 2, y], [x + w / 2, y + h], [x, y + h / 2], [x + w, y + h / 2], P.center] as P2[])
        .map(q => [distToBox({x: q[0], y: q[1]}, qb), q] as [number, P2]).sort((u, v) => u[0] - v[0])[0][1];
    }
    carrierSpan(P);
  }
  C.vectors = (spec.vectors || []).map(v => ({label: v.label, at: (Array.isArray(v.at) ? v.at : use(v.at)) as P2 | Part, dx: compileExpr(v.dx), dy: compileExpr(v.dy), color: v.color})).filter(v => v.at);
  C.trails = (spec.trails || []).map(t => ({P: use(t.part)!, color: t.color, pts: [] as P2[]})).filter(t => t.P);
  C.flows = (spec.flows || []).map(fl => {
    const P = use(fl.along), g = P && (P.shapes.find(s => (s as SVGGeometryElement).getTotalLength && (s as SVGGeometryElement).getTotalLength() > 20) as SVGGeometryElement | undefined);
    if (!g || !P) return null;
    const m = P.shapeM?.get(g) ?? null, k = m ? Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2])) : 1;
    return {P, g, m, k: k > 1e-9 ? k : 1, len: g.getTotalLength(), speed: compileExpr(fl.speed), count: fl.count, color: fl.color, phase: 0};
  }).filter((x): x is Flow => !!x);
  const meta: Compiled["meta"] = {}; [...spec.state, ...(spec.derived || []), ...spec.params].forEach(x => (meta[x.id] = x));
  C.meta = meta;
  C.plots = (spec.plots || []).map(pl => (pl.x ? {title: pl.title, xy: [pl.x, pl.y ?? ""] as [string, string], series: [], data: []} : {title: pl.title, series: pl.series ?? [], data: []}));
  C.readouts = (spec.readouts && spec.readouts.length ? spec.readouts : [...C.ids, ...(spec.derived || []).map(d => d.id)]).slice(0, 6);
  // reference pose: the picture as Espresso drew it. Every transform is measured relative to it.
  const base: Env = Object.create(null); base.t = 0;
  spec.params.forEach(p => (base[p.id] = spec.drawn?.[p.id] ?? p.value));
  spec.state.forEach(s => (base[s.id] = spec.drawn?.[s.id] ?? s.init));
  derive(C, base);
  C.parts.forEach(P => P.tf.forEach(b => {
    const v = b.f(base), sc = b.attr.startsWith("scale");
    b.v0 = Number.isFinite(v) ? v : (sc ? 1 : 0); if (sc && Math.abs(b.v0) < 1e-9) b.v0 = 1;
    b.sign = signFor(b, P, base, C);
  }));
  return C;
}

/** Flow speed is in root units/s (Gemini sees root-space boxes); the dots walk the shape's own path. */
export function advanceFlow(fl: Flow, speed: number, dt: number) { if (Number.isFinite(speed)) fl.phase += speed * dt / fl.k; }
/** Where dot i of a flow is, in root space: along the shape's path, up to root space, then moved with its part. */
export function flowDot(fl: Flow, i: number): P2 {
  const s = (((fl.phase + i * fl.len / fl.count) % fl.len) + fl.len) % fl.len, q0 = fl.g.getPointAtLength(s);
  return mapPt(fl.P.M, mapPt(fl.m, [q0.x, q0.y]));
}

export function ownMatrix(P: Part, env: Env): Mat {
  let tx = 0, ty = 0, rot = 0, ro: P2 | null = null, sx = 1, sy = 1, so: P2 | null = null;
  for (const b of P.tf) {
    const v = b.f(env); if (!Number.isFinite(v)) continue;
    if (b.attr === "translateX") tx += b.sign * (v - b.v0);
    else if (b.attr === "translateY") ty += b.sign * (v - b.v0);
    else if (b.attr === "rotate") { rot += b.sign * (v - b.v0); ro = b.origin; }
    else { let k = v / b.v0; k = Math.min(Math.max(k, -40), 40); if (Math.abs(k) < 1e-3) k = 1e-3; so = b.origin; if (b.attr !== "scaleY") sx *= k; if (b.attr !== "scaleX") sy *= k; }
  }
  let M: Mat = so ? [sx, 0, 0, sy, so[0] - sx * so[0], so[1] - sy * so[1]] : [1, 0, 0, 1, 0, 0];
  if (ro) { const a = rot * Math.PI / 180, c = Math.cos(a), s = Math.sin(a); M = mmul([c, s, -s, c, ro[0] - c * ro[0] + s * ro[1], ro[1] - s * ro[0] - c * ro[1]], M); }
  M[4] += tx; M[5] += ty;
  return M;
}
export function partMatrix(P: Part, env: Env, depth = 0): Mat {
  const own = ownMatrix(P, env), Q = P.parent;
  if (!Q || depth > 6) return own;
  const pm = partMatrix(Q, env, depth + 1);
  if (!P.pin) return mmul(pm, own);
  const c = mapPt(own, P.pinAt || P.center), q = mapPt(pm, c);
  own[4] += q[0] - c[0]; own[5] += q[1] - c[1];
  return own;
}

/** Things have size: a part that sits on another part (a weight on a beam, a block on a ramp) must stay on it.
    The span is measured once from the drawn geometry, along the carrier's long side. */
function carrierSpan(P: Part) {
  const q = P.parent!.bbox, c0 = P.pinAt || P.center, horiz = q[2] >= q[3], half = 0.5 * (horiz ? P.bbox[2] : P.bbox[3]);
  const a = horiz ? q[0] : q[1], b = a + (horiz ? q[2] : q[3]), c = horiz ? c0[0] : c0[1];
  P.span = {axis: horiz ? 0 : 1, lo: Math.min(a + half, c), hi: Math.max(b - half, c)};   // the drawn position is always allowed
}
export function onCarrier(P: Part, env: Env): boolean {
  const c = mapPt(ownMatrix(P, env), P.pinAt || P.center)[P.span!.axis];
  return !Number.isFinite(c) || (c >= P.span!.lo - 0.5 && c <= P.span!.hi + 0.5);
}
export function riderPos(P: Part, env: Env): number { return mapPt(ownMatrix(P, env), P.pinAt || P.center)[P.span!.axis]; }

/** Slider and drag range of every parameter, narrowed to the values where all riders it moves are still on their carriers. */
export function paramLimits(C: Compiled, env: Env): Record<string, [number, number]> {
  const riders = C.parts.filter(P => P.parent && P.tf.length), lim: Record<string, [number, number]> = {}, N = 120;
  for (const p of C.spec.params) {
    lim[p.id] = [p.min, p.max];
    if (!riders.length || !(p.max > p.min)) continue;
    const keep = env[p.id], at = (i: number) => p.min + (p.max - p.min) * i / N, ok: boolean[] = [];
    for (let i = 0; i <= N; i++) { env[p.id] = at(i); derive(C, env); ok.push(riders.every(P => onCarrier(P, env))); }
    env[p.id] = keep; derive(C, env);
    if (!ok.includes(false) || !ok.includes(true)) continue;   // this parameter moves nobody off a carrier (or nothing can be done)
    const ref = C.spec.drawn?.[p.id] ?? p.value;
    let i0 = Math.min(N, Math.max(0, Math.round((ref - p.min) / (p.max - p.min) * N)));
    if (!ok[i0]) { let best = -1; ok.forEach((v, i) => { if (v && (best < 0 || Math.abs(i - i0) < Math.abs(best - i0))) best = i; }); i0 = best; }
    let a = i0, b = i0; while (a > 0 && ok[a - 1]) a--; while (b < N && ok[b + 1]) b++;
    lim[p.id] = [at(a), at(b)];
  }
  return lim;
}

/* ---------- 3. the engine: RK4 with instant events ---------- */
export function derive(C: Compiled, env: Env) { for (const d of C.derived) { const v = d.f(env); env[d.id] = Number.isFinite(v) ? v : 0; } }
function rhs(C: Compiled, env: Env, y: number[], t: number, out: number[]) {
  for (let i = 0; i < y.length; i++) env[C.ids[i]] = y[i];
  env.t = t; derive(C, env);
  for (let i = 0; i < y.length; i++) out[i] = C.eq[i](env);
}
export function stepSim(C: Compiled, env: Env, h: number, say: (text: string) => void): boolean {
  const n = C.ids.length, t0 = env.t, y0 = C.ids.map(id => env[id]);
  const y = new Array<number>(n), k1 = new Array<number>(n), k2 = new Array<number>(n), k3 = new Array<number>(n), k4 = new Array<number>(n);
  rhs(C, env, y0, t0, k1);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h / 2 * k1[i]; rhs(C, env, y, t0 + h / 2, k2);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h / 2 * k2[i]; rhs(C, env, y, t0 + h / 2, k3);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h * k3[i]; rhs(C, env, y, t0 + h, k4);
  let ok = true;
  for (let i = 0; i < n; i++) { y[i] = y0[i] + h / 6 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]); if (!Number.isFinite(y[i])) ok = false; }
  if (!ok) { for (let i = 0; i < n; i++) env[C.ids[i]] = y0[i]; env.t = t0; derive(C, env); return false; }
  for (let i = 0; i < n; i++) env[C.ids[i]] = y[i];
  env.t = t0 + h; derive(C, env);
  for (const ev of C.events) {
    const on = !!ev.when(env);
    if (on && ev.set.length) { const vals = ev.set.map(([id, f]) => [id, f(env)] as [string, number]); vals.forEach(([id, v]) => { if (Number.isFinite(v)) env[id] = v; }); derive(C, env); }
    if (on && !ev.was && ev.say) say(ev.say);
    ev.was = on;
  }
  return true;
}
