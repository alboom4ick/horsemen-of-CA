/* ---------- label <-> part mapping and highlighting ----------
   Espresso connects most labels to their part with a thin leader line. We follow the line from the label to its far end
   and take the smallest filled shape under that point. Labels without a line use the shape they sit on. All in the browser. */
import {dom} from "./dom";

const NS = "http://www.w3.org/2000/svg";
const SHAPES = "path,rect,circle,ellipse,polygon";

export interface Pt { x: number; y: number; }
export interface Box { x: number; y: number; w: number; h: number; }
export interface PartMap { target: SVGGraphicsElement | null; leader: SVGGeometryElement | null; }
export interface LabelRef { t: SVGTextElement; label: string; }
export interface IndexEntry extends LabelRef { target: SVGGraphicsElement; area: number; }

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
function usable(el: Element): boolean { return !el.closest("defs,clipPath,mask,pattern,symbol,marker,.hl-layer"); }
export function endpoints(svg: SVGSVGElement, el: Element): [DOMPoint, DOMPoint] | null {
  const m = rootMatrix(svg, el), tag = el.tagName.toLowerCase();
  if (tag === "line") return [pt(svg, +el.getAttribute("x1")!, +el.getAttribute("y1")!, m), pt(svg, +el.getAttribute("x2")!, +el.getAttribute("y2")!, m)];
  try {
    const g = el as SVGGeometryElement, L = g.getTotalLength(); if (!L) return null;
    const a = g.getPointAtLength(0), b = g.getPointAtLength(L);
    return [pt(svg, a.x, a.y, m), pt(svg, b.x, b.y, m)];
  } catch { return null; }
}

export function mapLabel(svg: SVGSVGElement, t: SVGTextElement): PartMap {
  const cached = partCache.get(t); if (cached) return cached;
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
  const res: PartMap = {target, leader};
  partCache.set(t, res);
  return res;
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
  c.setAttribute("transform", `matrix(${m.a},${m.b},${m.c},${m.d},${m.e},${m.f})`);
  c.classList.add(cls); layer.appendChild(c);
}

/** `spoken`: lit by the narrator, not by the mouse — a softer dim and a plain name tag. */
export function highlightPart(svg: SVGSVGElement, t: SVGTextElement, label: string, spoken = false) {
  clearHighlight(svg);
  let part: PartMap = {target: null, leader: null};
  try { part = mapLabel(svg, t); } catch { /* ignore */ }
  const layer = document.createElementNS(NS, "g") as SVGGElement; layer.setAttribute("class", "hl-layer");
  if (part.target) cloneOnTop(svg, layer, part.target, "hl-target");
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
    let target: SVGGraphicsElement | null = null; try { target = mapLabel(svg, t).target; } catch { /* ignore */ }
    if (!target) return;
    let area = 0; try { const b = rootBox(svg, target); area = b.w * b.h; } catch { /* ignore */ }
    target.classList.add("zp"); idx.push({t, label, target, area});
  });
  idx.sort((a, b) => a.area - b.area);  // smallest first: the most specific part wins
  M.index = idx;
  return idx;
}
export function partAt(svg: SVGSVGElement, n: Element | null): IndexEntry | null {
  if (!n || n.closest?.(".hl-layer,.zt")) return null;
  return partIndex(svg).find(x => x.target === n || x.target.contains(n)) || null;
}
export function partAtPoint(svg: SVGSVGElement, x: number, y: number): IndexEntry | null {
  for (const n of document.elementsFromPoint(x, y)) {
    if (!svg.contains(n) || n === (svg as Element)) continue;
    const h = partAt(svg, n); if (h) return h;
  }
  return null;
}
