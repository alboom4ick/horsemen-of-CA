/* ---------- label <-> part mapping and highlighting ----------
   The pictures usually say which part a label names: library diagrams pair <g data-label="spring"> with
   <g data-part="spring">, illustrations put <!--spring--> before each shape. We use those exact names first.
   Otherwise we follow the label's thin leader line to its far end and take the smallest filled shape under that point;
   labels without a line use the shape they sit on. All in the browser. */
import {norm} from "../lib/util";
import {dom} from "./dom";

const NS = "http://www.w3.org/2000/svg";
const SHAPES = "path,rect,circle,ellipse,polygon";
const LSHAPES = "path,rect,circle,ellipse,polygon,polyline,line";   // named parts can be strokes (a spring, a string)

export interface Pt { x: number; y: number; }
export interface Box { x: number; y: number; w: number; h: number; }
/** `extra`: more shapes of the same part (an illustration names each shape of an object separately). */
export interface PartMap { target: SVGGraphicsElement | null; leader: SVGGeometryElement | null; extra?: SVGGraphicsElement[]; }
export interface LabelRef { t: SVGTextElement; label: string; }
export interface IndexEntry extends LabelRef { target: SVGGraphicsElement; extra?: SVGGraphicsElement[]; area: number; }

/** Per-picture bookkeeping, kept outside the DOM element. */
export interface SvgMeta { labels: LabelRef[]; index: IndexEntry[] | null; hov: SVGTextElement | null; labelHover: boolean; }
const metas = new WeakMap<SVGSVGElement, SvgMeta>();
export function meta(svg: SVGSVGElement): SvgMeta {
  let m = metas.get(svg);
  if (!m) { m = {labels: [], index: null, hov: null, labelHover: false}; metas.set(svg, m); }
  return m;
}
const partCache = new WeakMap<Element, PartMap>();

export function rootMatrix(svg: SVGSVGElement, el: Element): DOMMatrix {
  return (svg.getScreenCTM() as DOMMatrix).inverse().multiply((el as SVGGraphicsElement).getScreenCTM() as DOMMatrix);
}
export function pt(svg: SVGSVGElement, x: number, y: number, m?: DOMMatrix): DOMPoint {
  const p = svg.createSVGPoint(); p.x = x; p.y = y;
  return (m ? p.matrixTransform(m) : p) as DOMPoint;
}
export function rootBox(svg: SVGSVGElement, el: Element): Box {
  const b = (el as SVGGraphicsElement).getBBox(), m = rootMatrix(svg, el);
  const c = [pt(svg, b.x, b.y, m), pt(svg, b.x + b.width, b.y, m), pt(svg, b.x, b.y + b.height, m), pt(svg, b.x + b.width, b.y + b.height, m)];
  const xs = c.map(p => p.x), ys = c.map(p => p.y);
  return {x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys)};
}
export function distToBox(p: Pt, b: Box): number {
  const dx = Math.max(b.x - p.x, 0, p.x - b.x - b.w), dy = Math.max(b.y - p.y, 0, p.y - b.y - b.h);
  return Math.hypot(dx, dy);
}
export function boxGap(a: Box, b: Box): number {
  return Math.hypot(Math.max(a.x - b.x - b.w, b.x - a.x - a.w, 0), Math.max(a.y - b.y - b.h, b.y - a.y - a.h, 0));
}
/** Shapes that carry the label's name: the one nearest the anchor (smallest on a tie), then every shape of that name
    within `gap` of the ones taken (one object drawn as several shapes). Two objects of one name far apart stay separate,
    as in LIVE's splitObjects. Returns indices into `boxes`, nearest first. */
export function pickNamed(boxes: Box[], at: Pt, gap: number): number[] {
  if (!boxes.length) return [];
  let first = 0, bd = Infinity, ba = Infinity;
  boxes.forEach((b, i) => {
    const d = distToBox(at, b), a = b.w * b.h;
    if (d < bd - 1e-6 || (d <= bd + 1e-6 && a < ba)) { first = i; bd = d; ba = a; }
  });
  const out = [first], left = new Set(boxes.keys()); left.delete(first);
  for (let k = 0; k < out.length; k++) for (const j of [...left]) if (boxGap(boxes[out[k]], boxes[j]) < gap) { out.push(j); left.delete(j); }
  return out;
}
function usable(el: Element): boolean { return !el.closest("defs,clipPath,mask,pattern,symbol,marker,.hl-layer"); }

/** Illustrations name every shape with the comment just before it (<!--pulley wheel-->): normalized name -> shapes. */
const namedCache = new WeakMap<SVGSVGElement, Map<string, SVGGraphicsElement[]>>();
function namedShapes(svg: SVGSVGElement): Map<string, SVGGraphicsElement[]> {
  let m = namedCache.get(svg); if (m) return m;
  m = new Map();
  const w = document.createTreeWalker(svg, NodeFilter.SHOW_COMMENT);
  for (let c = w.nextNode(); c; c = w.nextNode()) {
    const name = norm(c.nodeValue); let s = c.nextSibling; while (s && s.nodeType !== 1) s = s.nextSibling;
    const el = s as Element | null;
    if (!name || !el || !el.matches(LSHAPES) || !usable(el) || el.closest("[data-labels]") || el.getAttribute("data-role") === "background") continue;
    const list = m.get(name); if (list) list.push(el as SVGGraphicsElement); else m.set(name, [el as SVGGraphicsElement]);
  }
  namedCache.set(svg, m);
  return m;
}
export function endpoints(svg: SVGSVGElement, el: Element): [DOMPoint, DOMPoint] | null {
  const m = rootMatrix(svg, el), tag = el.tagName.toLowerCase();
  if (tag === "line") return [pt(svg, +el.getAttribute("x1")!, +el.getAttribute("y1")!, m), pt(svg, +el.getAttribute("x2")!, +el.getAttribute("y2")!, m)];
  try {
    const g = el as SVGGeometryElement, L = g.getTotalLength(); if (!L) return null;
    const a = g.getPointAtLength(0), b = g.getPointAtLength(L);
    return [pt(svg, a.x, a.y, m), pt(svg, b.x, b.y, m)];
  } catch { return null; }
}

const keep = (t: SVGTextElement, res: PartMap): PartMap => { partCache.set(t, res); return res; };

export function mapLabel(svg: SVGSVGElement, t: SVGTextElement): PartMap {
  const cached = partCache.get(t); if (cached) return cached;
  // 0. library diagrams state the mapping: <g data-label="spring"> (text + leader) names <g data-part="spring">
  const lg = t.closest("[data-label]"), key = lg?.getAttribute("data-label");
  if (lg && key) {
    const gs = [...svg.querySelectorAll<SVGGraphicsElement>("[data-part]")].filter(g => g.getAttribute("data-part") === key && !g.closest("[data-labels]") && usable(g)
      && [...g.querySelectorAll(LSHAPES)].some(s => s.getAttribute("data-role") !== "leader"));   // an empty named group: use the geometry below
    if (gs.length) return keep(t, {target: gs[0], leader: lg.querySelector<SVGGeometryElement>('line[data-role="leader"],polyline[data-role="leader"],path[data-role="leader"]'), extra: gs.slice(1)});
  }
  const vb = svg.viewBox.baseVal, W = vb.width || 800, H = vb.height || 600, AREA = W * H;
  const lb = rootBox(svg, t), labelArea = Math.max(1, lb.w * lb.h);
  // 1. the leader line: a thin unfilled stroke whose one end touches this label
  let leader: SVGGeometryElement | null = null, anchor: Pt | null = null, best = Math.max(W, H) * 0.045;
  svg.querySelectorAll("line,polyline,path").forEach(el => {
    if (!usable(el)) return;
    const cs = getComputedStyle(el);
    if (cs.stroke === "none" || (el.tagName !== "line" && cs.fill !== "none" && cs.fillOpacity !== "0")) return;
    const ends = endpoints(svg, el); if (!ends) return;
    const d0 = distToBox(ends[0], lb), d1 = distToBox(ends[1], lb);
    const d = Math.min(d0, d1), far = d0 <= d1 ? ends[1] : ends[0];
    if (d < best && distToBox(far, lb) > Math.max(lb.h, 6)) { best = d; leader = el as SVGGeometryElement; anchor = far; }
  });
  const viaLine = !!anchor;
  const at: Pt = anchor ?? pt(svg, lb.x + lb.w / 2, lb.y + lb.h / 2);
  // 1b. illustrations name each shape (<!--pulley wheel-->): of the shapes named like the label, the one the leader
  //     points at (or nearest the label) and the same-named shapes next to it
  const named = namedShapes(svg).get(norm(t.textContent));
  if (named?.length) {
    const boxes: Box[] = [], els: SVGGraphicsElement[] = [];
    named.forEach(el => { try { boxes.push(rootBox(svg, el)); els.push(el); } catch { /* not rendered */ } });
    const pick = pickNamed(boxes, at, 0.05 * Math.max(W, H)).map(i => els[i]);
    if (pick.length) {
      const ld = leader as SVGGeometryElement | null;   // a stroke of the part itself is not its leader
      return keep(t, {target: pick[0], leader: ld && !pick.some(e => e === ld || e.contains(ld)) ? ld : null, extra: pick.slice(1)});
    }
  }
  // 2. the smallest filled shape under the anchor (skip the background, marker dots, and the label's own box)
  let hit: SVGGraphicsElement | null = null, hitArea = Infinity, boxHit: SVGGraphicsElement | null = null, boxArea = Infinity;
  svg.querySelectorAll<SVGGeometryElement>(SHAPES).forEach(el => {
    if (!usable(el) || el === leader) return;
    const cs = getComputedStyle(el); if (cs.fill === "none" || cs.visibility === "hidden") return;
    let b: Box; try { b = rootBox(svg, el); } catch { return; }
    const a = b.w * b.h;
    if (a > AREA * 0.55 || a < AREA * 0.00025) return;
    if (!viaLine && a < labelArea * 3) return;
    if (distToBox(at, b) > 0) return;
    let inside = false;
    try { inside = el.isPointInFill(pt(svg, at.x, at.y, rootMatrix(svg, el).inverse())); } catch { /* old browsers */ }
    if (inside && a < hitArea) { hit = el; hitArea = a; }
    if (a < boxArea) { boxHit = el; boxArea = a; }
  });
  let target: SVGGraphicsElement | null = hit || (viaLine ? boxHit : null);
  // parts are often drawn as a small group of shapes: take the group when it is only a little bigger than the shape
  if (target) {
    const g = (target as Element).parentElement;
    if (g && g !== (svg as Element) && g.tagName.toLowerCase() === "g" && usable(g)) {
      try {
        const gb = rootBox(svg, g);
        if (gb.w * gb.h < Math.max(hitArea === Infinity ? boxArea : hitArea, 1) * 2.5 && gb.w * gb.h < AREA * 0.3) target = g as unknown as SVGGraphicsElement;
      } catch { /* ignore */ }
    }
  }
  return keep(t, {target, leader});
}

/* Espresso often sets font, size and colour on a parent <g>; a clone moved to the top would lose them
   (a different font drawn over the original looks like the label is written twice). Copy them over. */
const KEEP = ["font-family", "font-size", "font-weight", "font-style", "letter-spacing", "text-anchor", "dominant-baseline",
  "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-dasharray"];
function copyStyle(from: Element, to: Element) {
  const cs = getComputedStyle(from), st = (to as SVGElement).style;
  KEEP.forEach(k => { const v = cs.getPropertyValue(k); if (v) st.setProperty(k, v); });
}
function cloneOnTop(svg: SVGSVGElement, layer: SVGGElement, el: Element, cls: string) {
  const c = el.cloneNode(true) as Element, m = rootMatrix(svg, el);
  const src = [el, ...el.querySelectorAll("*")], dst = [c, ...c.querySelectorAll("*")];
  src.forEach((x, i) => { if (dst[i]) copyStyle(x, dst[i]); });
  c.removeAttribute("id"); c.querySelectorAll("[id]").forEach(x => x.removeAttribute("id"));
  // the copy must not look like a part: LIVE indexes parts by data-part/data-label and by <!--name--> comments,
  // and may do so while a highlight is showing
  for (const x of [c, ...c.querySelectorAll("[data-part],[data-label]")]) { x.removeAttribute("data-part"); x.removeAttribute("data-label"); }
  const cw = document.createTreeWalker(c, NodeFilter.SHOW_COMMENT), cs: Node[] = [];
  for (let n = cw.nextNode(); n; n = cw.nextNode()) cs.push(n);
  cs.forEach(n => n.parentNode?.removeChild(n));
  c.setAttribute("transform", `matrix(${m.a},${m.b},${m.c},${m.d},${m.e},${m.f})`);
  c.classList.add(cls); layer.appendChild(c);
}

/** `spoken`: lit by the narrator, not by the mouse — a softer dim and a plain name tag. */
export function highlightPart(svg: SVGSVGElement, t: SVGTextElement, label: string, spoken = false) {
  clearHighlight(svg);
  let part: PartMap = {target: null, leader: null};
  try { part = mapLabel(svg, t); } catch { /* ignore */ }
  const layer = document.createElementNS(NS, "g") as SVGGElement; layer.setAttribute("class", "hl-layer");
  if (part.target) [part.target, ...(part.extra || [])].forEach(el => cloneOnTop(svg, layer, el, "hl-target"));
  if (part.leader) cloneOnTop(svg, layer, part.leader, "hl-leader");
  cloneOnTop(svg, layer, t, "hl-label");
  t.classList.add("hl-src");   // hide the original under the copy
  svg.appendChild(layer); svg.classList.add("hl-on"); svg.classList.toggle("hl-spoken", spoken);
  const tip = dom.tip, vp = dom.vp; if (!tip || !vp) return;
  const r = t.getBoundingClientRect(), v = vp.getBoundingClientRect();
  tip.textContent = label;
  if (!spoken) {
    const small = document.createElement("small");
    small.textContent = part.target ? "click to zoom in" : "click to zoom in · part not found in picture";
    tip.appendChild(small);
  }
  tip.style.left = Math.min(v.width - 20, Math.max(20, r.left - v.left + r.width / 2)) + "px";
  tip.style.top = Math.max(8, r.top - v.top - 8) + "px";
  tip.classList.add("show");
}
export function clearHighlight(svg: SVGSVGElement) {
  svg.querySelectorAll(".hl-layer").forEach(x => x.remove()); svg.classList.remove("hl-on", "hl-spoken");
  svg.querySelectorAll(".hl-src").forEach(x => x.classList.remove("hl-src"));
  dom.tip?.classList.remove("show");
}

/** Index of label -> part, built once per picture (lazily, or when the browser is idle after the picture appears). */
export function partIndex(svg: SVGSVGElement): IndexEntry[] {
  const M = meta(svg);
  if (M.index) return M.index;
  const idx: IndexEntry[] = [];
  M.labels.forEach(({t, label}) => {
    let part: PartMap | null = null; try { part = mapLabel(svg, t); } catch { /* ignore */ }
    const target = part?.target; if (!target) return;
    const extra = part!.extra || [];
    let area = 0;
    [target, ...extra].forEach(el => { try { const b = rootBox(svg, el); area += b.w * b.h; } catch { /* ignore */ } el.classList.add("zp"); });
    idx.push({t, label, target, extra, area});
  });
  idx.sort((a, b) => a.area - b.area);  // smallest first: the most specific part wins
  M.index = idx;
  return idx;
}
export function partAt(svg: SVGSVGElement, n: Element | null): IndexEntry | null {
  if (!n || n.closest?.(".hl-layer,.zt")) return null;
  const has = (el: Element) => el === n || el.contains(n);
  return partIndex(svg).find(x => has(x.target) || !!x.extra?.some(has)) || null;
}
export function partAtPoint(svg: SVGSVGElement, x: number, y: number): IndexEntry | null {
  for (const n of document.elementsFromPoint(x, y)) {
    if (!svg.contains(n) || n === (svg as Element)) continue;
    const h = partAt(svg, n); if (h) return h;
  }
  return null;
}
