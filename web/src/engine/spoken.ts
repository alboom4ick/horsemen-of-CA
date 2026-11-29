/* ---------- spoken highlight: light up what the narrator is talking about ----------
   We find every place the narration mentions one of the picture's labels (full name, singular/plural, or a unique
   head noun like "nerve" for "optic nerve"). As the narration plays, the most recent mention lights up its part and
   label, and stays lit until the next mention or a few seconds after. Hovering by the user always wins. */
import {clearHighlight, highlightPart, meta, type LabelRef} from "./parts";
import {currentSvg, stageHooks} from "./stage";

export interface Mention { start: number; end: number; ref: LabelRef; }

const HOLD = 95;   // characters (~6 s at 1x) a mention stays lit when nothing new is mentioned
const LEAD = 4;    // light up as the word starts, not after it
const STOP = new Set(["part", "parts", "side", "area", "layer", "layers", "region", "the", "and", "with", "front", "back", "top", "bottom", "left", "right", "inner", "outer", "upper", "lower", "main", "small", "large"]);

const cache = new WeakMap<SVGSVGElement, {text: string; mentions: Mention[]}>();
let shown: {svg: SVGSVGElement; t: SVGTextElement} | null = null;

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const words = (s: string) => s.toLowerCase().replace(/\(.*?\)/g, " ").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
function forms(w: string): string[] {
  const f = new Set([w]);
  if (w.endsWith("ies")) f.add(w.slice(0, -3) + "y");
  else if (w.endsWith("es")) { f.add(w.slice(0, -2)); f.add(w.slice(0, -1)); }
  else if (w.endsWith("s") && !w.endsWith("ss")) { f.add(w.slice(0, -1)); f.add(w + "es"); }   // "lens" -> "lenses"
  else { f.add(w + "s"); f.add(w + "es"); if (w.endsWith("y")) f.add(w.slice(0, -1) + "ies"); }
  return [...f];
}
function phraseRe(ws: string[]): RegExp {
  const last = ws[ws.length - 1];
  const body = ws.slice(0, -1).map(esc).concat(`(?:${forms(last).map(esc).join("|")})`).join("[\\s\\-]+");
  return new RegExp(`(?<![\\p{L}\\p{N}])${body}(?![\\p{L}\\p{N}])`, "giu");
}

export function findMentions(text: string, labels: LabelRef[]): Mention[] {
  const all: (Mention & {len: number})[] = [];
  const seen = new Set<string>();
  // head nouns that only one label ends with ("nerve" is fine if only "optic nerve" ends with it)
  const heads = new Map<string, number>();
  labels.forEach(r => { const w = words(r.label); if (w.length > 1) heads.set(w[w.length - 1], (heads.get(w[w.length - 1]) || 0) + 1); });
  const singles = new Set(labels.map(r => words(r.label)).filter(w => w.length === 1).map(w => w[0]));
  labels.forEach(ref => {
    const w = words(ref.label); if (!w.length) return;
    const key = w.join(" "); if (seen.has(key)) return; seen.add(key);
    const tries: string[][] = [w];
    const head = w[w.length - 1];
    if (w.length > 1 && head.length >= 4 && !STOP.has(head) && heads.get(head) === 1 && !singles.has(head)) tries.push([head]);
    tries.forEach((ws, i) => {
      if (ws.length === 1 && (ws[0].length < 3 || STOP.has(ws[0]))) return;
      for (const m of text.matchAll(phraseRe(ws))) all.push({start: m.index!, end: m.index! + m[0].length, ref, len: m[0].length + (i ? 0 : 1000)});
    });
  });
  // overlapping matches: the longer, full-name one wins
  all.sort((a, b) => b.len - a.len);
  const kept: Mention[] = [];
  all.forEach(m => { if (!kept.some(k => m.start < k.end && k.start < m.end)) kept.push(m); });
  return kept.sort((a, b) => a.start - b.start);
}

export function active(mentions: Mention[], pos: number): Mention | null {
  let i = -1;
  for (let k = 0; k < mentions.length && mentions[k].start <= pos + LEAD; k++) i = k;
  if (i < 0) return null;
  const m = mentions[i];
  return pos < m.end + HOLD ? m : null;
}

/** Called by the narrator every frame with the position in the narration, or null when it stops. */
export function spokenAt(text: string, pos: number | null) {
  const svg = currentSvg();
  if (pos === null || !svg || stageHooks.isLive()) { clearSpoken(); return; }
  if (shown && shown.svg !== svg) clearSpoken();
  let c = cache.get(svg);
  if (!c || c.text !== text) { c = {text, mentions: findMentions(text, meta(svg).labels)}; cache.set(svg, c); }
  const M = meta(svg);
  if (M.hov || M.labelHover) { shown = null; return; }         // the user is pointing at something: leave it
  const m = active(c.mentions, pos);
  if (!m) { clearSpoken(); return; }
  if (shown?.t === m.ref.t && svg.classList.contains("hl-spoken")) return;
  highlightPart(svg, m.ref.t, m.ref.label, true);
  shown = {svg, t: m.ref.t};
}

export function clearSpoken() {
  if (!shown) return;
  const {svg} = shown; shown = null;
  if (!meta(svg).hov && svg.classList.contains("hl-spoken")) clearHighlight(svg);
}
