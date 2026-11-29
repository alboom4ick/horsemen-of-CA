/* ---------- 1. index the SVG: which shapes form which named part ----------
   Espresso diagrams come as <g data-part="bob">; illustrations name each shape with a comment (<!--spring-->). */
import {distToBox, endpoints, mapLabel, meta, rootBox} from "../engine/parts";
import {sameLabel} from "../lib/util";
import type {Fn} from "./expr";
import {mapPt, type Mat, type P2} from "./geom";

const LSHAPES = "path,rect,circle,ellipse,polygon,polyline,line";

export interface Follower { el: Element; anchor?: P2; t0?: string; }
export interface Transform { attr: string; f: Fn; src: string; dir?: string; origin: P2; v0: number; sign: number; }
export interface StyleBinding { attr: string; f: Fn; range: [number, number]; colors: number[][]; }
export interface Part {
  key: string; name: string; label: string; note?: string;
  els: Element[]; shapes: SVGGraphicsElement[]; followers: Follower[];
  geo: Record<string, unknown>[]; pts: P2[]; bbox: [number, number, number, number]; center: P2;
  shapeM?: Map<Element, Mat>;   // a shape's own coordinates → root user space at the drawn pose (absent: identity)
  // filled in by compileSpec
  tf: Transform[]; styles: StyleBinding[]; M: Mat | null; dash: number; moves: boolean;
  parent: Part | null; pin: boolean; pinAt?: P2; span?: {axis: 0 | 1; lo: number; hi: number};
}
export interface PartIndex {
  list: Part[];
  byKey: Map<string, Part>;
  summary: {key: string; name: string; label: string; note: string; bbox: number[]; shapes: Record<string, unknown>[]}[];
}

type Raw = Omit<Part, "geo" | "pts" | "bbox" | "center" | "tf" | "styles" | "M" | "dash" | "moves" | "parent" | "pin"> & Partial<Part>;

export function indexParts(svg: SVGSVGElement): PartIndex {
  const parts = new Map<string, Raw>();
  const get = (key: string, name?: string): Raw => {
    if (!parts.has(key)) parts.set(key, {key, name: name || "", label: "", els: [], shapes: [], followers: []});
    const P = parts.get(key)!; if (name && !P.name) P.name = name; return P;
  };
  const slug = (s: string) => s.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
  const firstComment = (g: Element) => { for (const n of g.childNodes) if (n.nodeType === 8 && (n.nodeValue || "").trim()) return (n.nodeValue || "").trim(); return ""; };
  const isBg = (s: Element) => s.getAttribute("data-role") === "background";
  if (svg.querySelector("[data-part]")) {
    svg.querySelectorAll("[data-part]").forEach(g => {
      if (g.closest("[data-labels]")) return;
      const P = get(g.getAttribute("data-part")!, firstComment(g));
      const shapes = [...g.querySelectorAll<SVGGraphicsElement>(LSHAPES)].filter(s => !s.closest("[data-label]") && !isBg(s));
      if (shapes.length) { P.els.push(g); P.shapes.push(...shapes); } else P.followers.push({el: g});   // a label-only group follows its part
    });
    svg.querySelectorAll("[data-labels] [data-label]").forEach(g => { const P = parts.get(g.getAttribute("data-label")!); if (P) P.followers.push({el: g}); });
  } else {
    const w = document.createTreeWalker(svg, NodeFilter.SHOW_COMMENT); let c: Node | null, found = 0;
    while ((c = w.nextNode())) {
      const name = (c.nodeValue || "").trim(); let s = c.nextSibling; while (s && s.nodeType !== 1) s = s.nextSibling;
      const el = s as Element | null;
      if (!name || !el || !el.matches(LSHAPES) || isBg(el)) continue;
      const P = get(slug(name) || "part", name), holder = el.closest("g[data-component-id]") || el;
      if (!P.els.includes(holder)) P.els.push(holder); P.shapes.push(el as SVGGraphicsElement); found++;
    }
    if (!found) [...svg.querySelectorAll<SVGGraphicsElement>(LSHAPES)].filter(s => !isBg(s)).slice(0, 60).forEach((s, i) => { const P = get("e" + (i + 1)); P.els.push(s); P.shapes.push(s); });
    else splitObjects(parts, svg);
  }
  const r1 = (v: number) => Math.round(v * 10) / 10, num = (s: Element, k: string) => parseFloat(s.getAttribute(k) || "") || 0;
  // getBBox() and the geometry attributes are in each shape's own coordinates; the engine works in the root's user space
  // (pointer, particles, rotation origins), so a part drawn inside a scaled <g transform> is mapped up first
  const rootInv = (() => { try { return svg.getScreenCTM()?.inverse() ?? null; } catch { return null; } })();
  const list: Part[] = [];
  for (const R of parts.values()) {
    if (!R.els.length) continue;
    const P = R as Part;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; P.geo = []; P.pts = []; P.shapeM = new Map();
    for (const s of P.shapes) {
      let b0: DOMRect; try { b0 = s.getBBox(); } catch { continue; }
      const M = toRoot(rootInv, s), b = boxIn(M, b0), pt = (x: number, y: number) => mapPt(M, [x, y]).map(r1);
      if (M) P.shapeM.set(s, M);   // flow dots walk the shape's own path (getPointAtLength) and need this to land in root space
      const k = M ? Math.sqrt(Math.abs(M[0] * M[3] - M[1] * M[2])) : 1;
      x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y); x1 = Math.max(x1, b.x + b.width); y1 = Math.max(y1, b.y + b.height);
      P.pts.push([b.x + b.width / 2, b.y + b.height / 2]);
      if (P.geo.length >= 6) continue;
      const tag = s.tagName.toLowerCase();
      if (tag === "line") P.geo.push({t: "line", from: pt(num(s, "x1"), num(s, "y1")), to: pt(num(s, "x2"), num(s, "y2"))});
      else if (tag === "circle") P.geo.push({t: "circle", c: pt(num(s, "cx"), num(s, "cy")), r: r1(num(s, "r") * k)});
      else if (tag === "ellipse") P.geo.push({t: "ellipse", c: pt(num(s, "cx"), num(s, "cy")), rx: r1(num(s, "rx") * k), ry: r1(num(s, "ry") * k)});
      else if (tag === "polygon" || tag === "polyline") {
        const v = (s.getAttribute("points") || "").trim().split(/[\s,]+/).slice(0, 16).map(parseFloat), pts: number[] = [];
        for (let i = 0; i + 1 < v.length; i += 2) pts.push(...pt(v[i], v[i + 1]));
        P.geo.push({t: tag, pts});
      }
      else P.geo.push({t: tag, box: [r1(b.x), r1(b.y), r1(b.width), r1(b.height)]});
    }
    if (!Number.isFinite(x0)) continue;
    P.bbox = [x0, y0, x1 - x0, y1 - y0]; P.center = [(x0 + x1) / 2, (y0 + y1) / 2];
    for (const f of P.followers) {   // a label follows the point of its part it is attached to
      const dot = f.el.querySelector('circle[data-role="leader"]'); let c: P2;
      if (dot) c = mapPt(toRoot(rootInv, dot), [num(dot, "cx"), num(dot, "cy")]);
      else { let b: Rect | null; try { b = (f.el as SVGGraphicsElement).getBBox(); } catch { b = null; } if (b) b = boxIn(toRoot(rootInv, f.el), b); c = b ? [b.x + b.width / 2, b.y + b.height / 2] : P.center; }
      f.anchor = dot ? c : P.pts.reduce((best, q) => (Math.hypot(q[0] - c[0], q[1] - c[1]) < Math.hypot(best[0] - c[0], best[1] - c[1]) ? q : best), P.center);
      const tx = f.el.querySelector("text"); if (tx && !P.label) P.label = (tx.textContent || "").trim();
    }
    list.push(P);
  }
  if (!svg.querySelector("[data-part]")) attachLabels(svg, list);
  list.forEach(P => P.followers.forEach(f => (f.t0 = f.el.getAttribute("transform") || "")));   // indexed before anything moves
  return {
    list, byKey: new Map(list.map(P => [P.key, P])),
    summary: list.slice(0, 48).map(P => ({key: P.key, name: P.name, label: P.label, note: P.note || "", bbox: P.bbox.map(r1), shapes: P.geo})),
  };
}

type Rect = {x: number; y: number; width: number; height: number};
/** The element's coordinates → the root svg's user space (null when that is the identity, or the svg is not laid out). */
function toRoot(rootInv: DOMMatrix | null, el: Element): Mat | null {
  let m: DOMMatrix | null = null;
  try { m = rootInv && (el as SVGGraphicsElement).getScreenCTM ? (el as SVGGraphicsElement).getScreenCTM() : null; } catch { m = null; }
  if (!rootInv || !m) return null;
  const r = rootInv.multiply(m), M = [r.a, r.b, r.c, r.d, r.e, r.f];
  if (!M.every(Number.isFinite)) return null;
  return Math.abs(M[0] - 1) + Math.abs(M[1]) + Math.abs(M[2]) + Math.abs(M[3] - 1) < 1e-6 && Math.abs(M[4]) + Math.abs(M[5]) < 1e-3 ? null : M;
}
function boxIn(M: Mat | null, b: Rect): Rect {
  if (!M) return b;
  const q = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]].map(p => mapPt(M, p as P2));
  const xs = q.map(p => p[0]), ys = q.map(p => p[1]), x = Math.min(...xs), y = Math.min(...ys);
  return {x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y};
}

/** Two crates in one picture are both named "box frame". Shapes of one name that sit far apart are separate objects:
    box-frame, box-frame-2 … (left to right), so the model can move one and leave the other alone. */
function splitObjects(parts: Map<string, Raw>, svg: SVGSVGElement) {
  const vb = svg.viewBox.baseVal, thr = 0.05 * Math.max(vb.width || 800, vb.height || 600);
  for (const P of [...parts.values()]) {
    if (P.els.length < 2) continue;
    const boxes = P.els.map(e => { try { return (e as SVGGraphicsElement).getBBox(); } catch { return null; } }), grp = P.els.map((_, i) => i);
    const find = (i: number): number => (grp[i] === i ? i : (grp[i] = find(grp[i])));
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j]; if (!a || !b) continue;
      const dx = Math.max(a.x - b.x - b.width, b.x - a.x - a.width, 0), dy = Math.max(a.y - b.y - b.height, b.y - a.y - a.height, 0);
      if (Math.hypot(dx, dy) < thr) grp[find(i)] = find(j);
    }
    const roots = [...new Set(P.els.map((_, i) => find(i)))];
    if (roots.length < 2 || roots.length > 6) continue;
    parts.delete(P.key);
    roots.map(r => ({els: P.els.filter((_, i) => find(i) === r), x: Math.min(...boxes.filter((b, i) => b && find(i) === r).map(b => b!.x))}))
      .sort((a, b) => a.x - b.x).forEach((c, k) => {
        const key = k ? P.key + "-" + (k + 1) : P.key;
        parts.set(key, {key, name: P.name, label: "", els: c.els, followers: [], shapes: P.shapes.filter(s => c.els.some(e => e === s || e.contains(s))),
                        note: "separate object " + (k + 1) + " of " + roots.length + " named '" + P.name + "' (numbered left to right)"});
      });
  }
}

/** In illustrations the labels are loose <text> + leader line + dot. Tie each one to the part it points at (same mapping
    as the hover highlight), so the label travels with its part instead of pointing at empty space. */
function attachLabels(svg: SVGSVGElement, list: Part[]) {
  const dots = [...svg.querySelectorAll("circle")].filter(c => (parseFloat(c.getAttribute("r") || "") || 9) < 3), taken = new Set<Element>();
  meta(svg).labels.forEach(({t, label}) => {
    let m: ReturnType<typeof mapLabel> | null = null, anchor: P2;
    try { m = mapLabel(svg, t); } catch { /* ignore */ }
    try {
      const tb = rootBox(svg, t), ends = m && m.leader && endpoints(svg, m.leader);
      if (ends) { const far = distToBox(ends[0], tb) <= distToBox(ends[1], tb) ? ends[1] : ends[0]; anchor = [far.x, far.y]; }
      else anchor = [tb.x + tb.w / 2, tb.y + tb.h / 2];
    } catch { return; }
    const hit = m && m.target;
    const gap = (P: Part) => distToBox({x: anchor[0], y: anchor[1]}, {x: P.bbox[0], y: P.bbox[1], w: P.bbox[2], h: P.bbox[3]});
    let P = hit ? list.find(P => P.els.some(e => e === hit || e.contains(hit) || hit.contains(e))) : undefined;
    if (!P) P = list.filter(P => sameLabel(P.name, label)).sort((a, b) => gap(a) - gap(b))[0];   // no shape under the leader: go by name, nearest object
    if (!P) return;
    const dot = dots.find(c => Math.hypot((parseFloat(c.getAttribute("cx") || "") || 0) - anchor[0], (parseFloat(c.getAttribute("cy") || "") || 0) - anchor[1]) < 2.5);
    for (const e of [t, m && m.leader, dot]) if (e && !taken.has(e)) { taken.add(e); P.followers.push({el: e, anchor}); }   // one owner per element
    if (!P.label) P.label = label;
  });
}
