/* ---------- stage: picture layers and the zoom animations ----------
   Each picture is a .layer div holding the Espresso SVG. Zooming in pushes the old layer toward the clicked point while
   the next level is made, then the new layer grows out of that point. Zooming out does the reverse. */
import type {LevelNode} from "../lib/types";
import {norm, sameLabel, scopeIds} from "../lib/util";
import {sanitizeSvg, sanitizeSvgElement} from "../lib/sanitize";
import {hint} from "../store/store";
import {clearHighlight, highlightPart, meta, partAtPoint, partIndex} from "./parts";
import {dom} from "./dom";

/** Set by the controller, so the stage can call back without importing it. */
export const stageHooks = {
  clickPart: (_label: string, _rect: DOMRect) => {},
  isLive: () => false,
  stopLive: () => {},
  onShown: (_node: LevelNode) => {},
};

const drift = new WeakMap<HTMLElement, number>();
const HINT_IDLE = "Click any label to zoom in · ⚡ bring it to life · ask anything";

export function currentLayer(): HTMLDivElement | null {
  return (dom.layers?.querySelector(".layer.current") as HTMLDivElement) ?? null;
}
export function currentSvg(): SVGSVGElement | null { return currentLayer()?.querySelector("svg") ?? null; }
export function idleHint(on: boolean) { hint(on ? HINT_IDLE : null); }

function showPart(svg: SVGSVGElement, t: SVGTextElement, label: string) {
  meta(svg).hov = t; hint(`Zoom into “${label}”`); highlightPart(svg, t, label);
}
export function hidePart(svg: SVGSVGElement) { meta(svg).hov = null; hint(HINT_IDLE); clearHighlight(svg); }

/* Which texts are names of things you can zoom into. Library diagrams mark symbols (L, θ), formulas and values with a
   data-role; illustrations do not, so we also skip numbers, one-letter symbols, equations and "10 cm"-style values. */
const NOT_NAMES = new Set(["letter", "working", "value", "legend"]);
const UNIT = "(?:[kMGcmµμn]?(?:m|g|s|N|J|W|V|A|Hz|Pa|L|l|mol|K|Ω|eV|T|C|F)|min|h|hr|atm|bar|rad|rpm|lbs?|ft|in|mph|k?cal|°[CF]?|%|‰)";
const NUM_UNIT = new RegExp(`^[~≈<>±+\\-−]?\\s*\\d[\\d\\s.,]*(?:\\s*[×x·]\\s*10\\^?[\\-−]?\\d+)?\\s*${UNIT}(?:\\s*[/·]\\s*${UNIT})*(?:[²³]|\\^?[\\-−]?\\d)?$`, "u");
export function isZoomLabel(label: string, role?: string | null): boolean {
  if (!label || label.length > 60 || (role && NOT_NAMES.has(role))) return false;
  if (/^[\d\s.,:%°′″'"+\-−–—/()$€£×x]+$/i.test(label)) return false;   // numbers & axis ticks
  if (!/\p{L}[^\p{L}]*\p{L}/u.test(label)) return false;                // a symbol: θ, F₁, L
  return !label.includes("=") && !NUM_UNIT.test(label);                 // an equation or a value
}

function makeLayer(node: LevelNode): HTMLDivElement {
  const L = document.createElement("div"); L.className = "layer";
  // the picture is third-party markup: clean it, and insert the parsed tree instead of re-parsing a string
  const markup = scopeIds(node.svg ?? "", "z" + node.id + "_"), clean = sanitizeSvgElement(markup);
  if (clean) L.appendChild(document.importNode(clean, true)); else L.innerHTML = sanitizeSvg(markup);
  const svg = L.querySelector("svg");
  if (svg) {
    if (!svg.getAttribute("viewBox")) {
      const w = parseFloat(svg.getAttribute("width") || "") || 800, h = parseFloat(svg.getAttribute("height") || "") || 600;
      svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    }
    svg.removeAttribute("width"); svg.removeAttribute("height");
    const M = meta(svg);
    svg.querySelectorAll("text").forEach(t => {
      const label = (t.textContent || "").replace(/\s+/g, " ").trim();
      if (!isZoomLabel(label, t.closest("[data-role]")?.getAttribute("data-role"))) return;
      t.classList.add("zt"); M.labels.push({t, label});
      t.addEventListener("click", e => { e.stopPropagation(); clearHighlight(svg); stageHooks.clickPart(label, t.getBoundingClientRect()); });
      t.addEventListener("mouseenter", () => { M.labelHover = true; if (!stageHooks.isLive()) showPart(svg, t, label); });
      t.addEventListener("mouseleave", () => { M.labelHover = false; hidePart(svg); });
    });
    // the other direction: hovering a part lights up its label; clicking a part zooms into it.
    // Hit-test by point, because leader lines and their dots often sit on top of the part.
    let raf = 0;
    svg.addEventListener("mousemove", e => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        if (M.labelHover || stageHooks.isLive()) return;   // in live mode parts are grabbed, not highlighted
        const h = partAtPoint(svg, e.clientX, e.clientY);
        if (h) { if (M.hov !== h.t) showPart(svg, h.t, h.label); }
        else if (M.hov) hidePart(svg);
      });
    });
    svg.addEventListener("mouseleave", () => hidePart(svg));
    svg.addEventListener("click", e => {
      if ((e.target as Element).closest?.(".zt") || stageHooks.isLive()) return;
      const h = partAtPoint(svg, e.clientX, e.clientY);
      if (h) { hidePart(svg); stageHooks.clickPart(h.label, h.t.getBoundingClientRect()); }
    });
  }
  return L;
}

function vpRect(): DOMRect { return dom.vp!.getBoundingClientRect(); }

/** The held picture is on its way out: it takes no hovers or clicks until the next level replaces it (or we release it). */
function holdLayer(L: HTMLDivElement) {
  L.style.pointerEvents = "none";
  const svg = L.querySelector("svg"); if (svg) { const M = meta(svg); M.labelHover = false; M.hov = null; clearHighlight(svg); }
  hint(null);
}

/** Push the current picture toward the clicked point while the next level is being made: feels like flying in. */
/* The lens: a ring that opens where you clicked and stays while the next picture is being made. */
function lens(cx: number, cy: number, size: number) {
  dropLens();
  if (!dom.vp) return;
  const d = document.createElement("div");
  d.className = "lens"; d.style.left = cx + "px"; d.style.top = cy + "px"; d.style.setProperty("--s", Math.max(70, Math.min(220, size)) + "px");
  dom.vp.appendChild(d);
}
function dropLens() { dom.vp?.querySelectorAll(".lens").forEach(l => { l.classList.add("out"); setTimeout(() => l.remove(), 500); }); }

export function holdZoom(rect?: DOMRect | null) {
  const L = currentLayer(); if (!L) return;
  holdLayer(L);
  const vr = vpRect();
  const cx = rect ? rect.left + rect.width / 2 - vr.left : vr.width / 2;
  const cy = rect ? rect.top + rect.height / 2 - vr.top : vr.height / 2;
  lens(vr.width / 2, vr.height / 2, rect ? Math.max(rect.width, rect.height) * 2.4 : 160);
  const tx = vr.width / 2 - cx, ty = vr.height / 2 - cy;
  L.style.transformOrigin = `${cx}px ${cy}px`;
  L.style.transition = "transform 1.4s cubic-bezier(.6,0,.25,1), filter 1.4s, opacity 1.4s";
  L.style.transform = `translate(${tx}px,${ty}px) scale(${rect ? 2.4 : 1.6})`;
  L.style.filter = "blur(1px)"; L.style.opacity = ".6";
  drift.set(L, window.setTimeout(() => {  // then keep drifting in slowly while Espresso draws
    L.style.transition = "transform 40s linear, opacity 40s, filter 40s";
    L.style.transform = `translate(${tx}px,${ty}px) scale(${rect ? 4.5 : 3})`; L.style.opacity = ".25"; L.style.filter = "blur(3px)";
  }, 1400));
}
export function holdZoomOut() {
  const L = currentLayer(); if (!L) return;
  holdLayer(L);
  L.style.transformOrigin = "50% 50%";
  L.style.transition = "transform 1.4s cubic-bezier(.6,0,.25,1), filter 1.4s, opacity 1.4s";
  L.style.transform = "scale(.72)"; L.style.opacity = ".6"; L.style.filter = "blur(1px)";
  drift.set(L, window.setTimeout(() => {
    L.style.transition = "transform 40s linear, opacity 40s, filter 40s";
    L.style.transform = "scale(.4)"; L.style.opacity = ".25"; L.style.filter = "blur(3px)";
  }, 1400));
}
export function releaseZoom() {
  dropLens();
  const L = currentLayer(); if (!L) return; clearTimeout(drift.get(L));
  L.style.transition = "transform .8s ease, filter .8s, opacity .8s"; L.style.transform = "none"; L.style.filter = "none"; L.style.opacity = "1";
  L.style.pointerEvents = ""; idleHint(true);
}

function finishReveal(node: LevelNode, L: HTMLDivElement) {
  setTimeout(() => { L.classList.add("pulse"); setTimeout(() => L.classList.remove("pulse"), 3000); }, 1200);
  idleHint(true);
  stageHooks.onShown(node);
  const sv = L.querySelector("svg");
  if (sv) setTimeout(() => (window.requestIdleCallback || setTimeout)(() => partIndex(sv)), 1300);
}

export function reveal(node: LevelNode, dir: "in" | "out") {
  stageHooks.stopLive();   // a simulation belongs to the picture it runs on
  dropLens();
  const old = currentLayer(); if (old) clearTimeout(drift.get(old));
  const L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0";
  L.style.transform = dir === "out" ? "scale(2.4)" : "scale(.35)";
  dom.layers!.appendChild(L); L.getBoundingClientRect();
  L.style.transition = "transform 1.2s cubic-bezier(.16,.8,.24,1), opacity .9s ease";
  L.style.transform = "none"; L.style.opacity = "1";
  if (old) {
    old.classList.remove("current");
    old.style.transition = "transform 1.1s cubic-bezier(.5,0,.75,.3), opacity .8s, filter .8s";
    old.style.transform = (old.style.transform && old.style.transform !== "none" ? old.style.transform : "") + (dir === "out" ? " scale(.3)" : " scale(2.5)");
    old.style.opacity = "0"; old.style.filter = "blur(4px)";
    setTimeout(() => old.remove(), 1300);
  }
  finishReveal(node, L);
}

function findLabel(L: HTMLElement, label: string): SVGTextElement | null {
  const ts = [...L.querySelectorAll<SVGTextElement>("text.zt")];
  return ts.find(t => norm(t.textContent) === norm(label)) || ts.find(t => sameLabel(t.textContent, label)) || null;
}

/** Zoom OUT into a bigger picture: the new picture starts magnified on the part we came from, then pulls back. */
export function revealOut(node: LevelNode, childLabel?: string) {
  stageHooks.stopLive();
  const old = currentLayer(); if (old) clearTimeout(drift.get(old));
  const L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0"; dom.layers!.appendChild(L);
  const t = childLabel ? findLabel(L, childLabel) : null, vr = vpRect();
  let start = "scale(2.6)";
  if (t) {
    const r = t.getBoundingClientRect(), cx = r.left + r.width / 2 - vr.left, cy = r.top + r.height / 2 - vr.top;
    L.style.transformOrigin = `${cx}px ${cy}px`;
    start = `translate(${vr.width / 2 - cx}px,${vr.height / 2 - cy}px) scale(3.2)`;
  }
  L.style.transform = start; L.getBoundingClientRect();
  L.style.transition = "transform 1.6s cubic-bezier(.16,.8,.24,1), opacity .9s ease";
  L.style.transform = "none"; L.style.opacity = "1";
  if (old) {
    old.classList.remove("current");
    old.style.transition = "transform 1.2s cubic-bezier(.3,0,.3,1), opacity .9s, filter .9s";
    old.style.transformOrigin = "50% 50%"; old.style.transform = "scale(.22)"; old.style.opacity = "0"; old.style.filter = "blur(3px)";
    setTimeout(() => old.remove(), 1300);
  }
  finishReveal(node, L);
  const shown = () => L.isConnected && L.classList.contains("current");   // the learner may have moved on meanwhile
  if (t) setTimeout(() => {  // show where we came from
    const svg = L.querySelector("svg"); if (!svg || !shown() || meta(svg).hov) return;
    highlightPart(svg, t, (t.textContent || "").trim());
    setTimeout(() => { if (shown() && !meta(svg).hov) clearHighlight(svg); }, 2600);
  }, 1700);
}

/** Replace the picture of the level on screen (same level, better drawing): a quiet cross-fade, no zoom. */
export function swapPicture(node: LevelNode) {
  stageHooks.stopLive();
  const old = currentLayer(), L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0"; dom.layers!.appendChild(L); L.getBoundingClientRect();
  L.style.transition = "opacity .6s ease"; L.style.opacity = "1";
  if (old) {
    clearTimeout(drift.get(old)); old.classList.remove("current");
    old.style.transition = "opacity .5s"; old.style.opacity = "0"; setTimeout(() => old.remove(), 600);
  }
  finishReveal(node, L);
}

export function clearLayers() { dropLens(); dom.layers?.querySelectorAll(".layer").forEach(l => l.remove()); hint(null); }
