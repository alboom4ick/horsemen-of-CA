/* ---------- SVG sanitising ----------
   Pictures come from a third-party model (Espresso) and are kept in IndexedDB, so they are untrusted markup. Before a
   picture goes into the page we remove everything that can run code or leave the page: scripts, foreignObject and
   embedded documents, SMIL animation (it can rewrite href), every on* handler, and links other than '#…' or data:image.
   <a> is unwrapped so its label stays. Ids, styles, <style>, data-part / data-label / data-role and comments are kept:
   the engine finds parts by data-part and by the <!--name--> comment before each shape. */

const SVG_NS = "http://www.w3.org/2000/svg";
const DROP = new Set(["script", "foreignobject", "iframe", "object", "embed", "set", "animate", "animatemotion", "animatetransform",
  "animatecolor", "handler", "listener"]);
const IMG = new Set(["image", "feimage"]);   // the only elements where a data:image href is a picture, not a document

function okHref(tag: string, v: string): boolean {
  v = v.trim();
  return v.startsWith("#") || (IMG.has(tag) && /^data:image\//i.test(v));
}

/** Clean a parsed <svg> element in place (it must belong to an inert document, e.g. one made by DOMParser). */
export function cleanSvgTree(root: Element): void {
  for (const el of [root, ...root.querySelectorAll("*")]) {
    const tag = el.localName.toLowerCase();
    // anything outside the SVG namespace (XHTML inside <desc>/<title>, stray HTML) is not picture content
    if (el !== root && (DROP.has(tag) || el.namespaceURI !== SVG_NS)) { el.remove(); continue; }
    if (tag === "a" && el !== root) { el.replaceWith(...el.childNodes); continue; }
    for (const at of [...el.attributes]) {
      const n = at.localName.toLowerCase();
      if (n.startsWith("on") || ((n === "href" || n === "src") && !okHref(tag, at.value))) el.removeAttributeNode(at);
    }
  }
  // CDATA (inside <style>) becomes plain text, which every document type can hold
  const w = root.ownerDocument.createTreeWalker(root, 0x8 /* NodeFilter.SHOW_CDATA_SECTION */), cd: Node[] = [];
  for (let n = w.nextNode(); n; n = w.nextNode()) cd.push(n);
  cd.forEach(n => n.parentNode?.replaceChild(root.ownerDocument.createTextNode(n.nodeValue || ""), n));
}

/** Last resort when there is no DOM parser: remove the same things by pattern. Also used before the forgiving HTML parse. */
export function scrubSvgText(s: string): string {
  let out = s, prev = "";
  while (out !== prev) {   // repeat: removing one piece can join the text around it into a new one
    prev = out;
    out = out
      .replace(/<(script|foreignObject|iframe|object|embed)\b[\s\S]*?<\/\1\s*>/gi, "")
      .replace(/<\/?(?:script|foreignObject|iframe|object|embed|set|animate\w*|handler|listener|a)\b[^>]*>/gi, "")
      .replace(/([\s/"'])(?:[\w-]+:)?on[\w-]*\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]*)/gi, "$1")
      .replace(/([\s/"'])((?:[\w-]+:)?(?:href|src))\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]*))/gi,
        (m, pre: string, _n: string, a?: string, b?: string, c?: string) => (/^\s*(?:#|data:image\/)/i.test(a ?? b ?? c ?? "") ? m : pre));
  }
  return out;
}

const stripDoctype = (s: string) => s.replace(/<!DOCTYPE[^[>]*(?:\[[\s\S]*?\])?\s*>/i, "");   // no DTD entities to expand

/** Parse and clean an SVG string. Returns the <svg> element (owned by an inert document: import it with
    document.importNode before inserting), or null when there is no DOM parser or no <svg>. Strict XML first (Espresso
    output is XML); if that fails, the forgiving HTML parser, as innerHTML would have used. Neither runs scripts. */
export function sanitizeSvgElement(markup: string): Element | null {
  if (typeof DOMParser === "undefined") return null;
  const P = new DOMParser(), src = stripDoctype(markup);
  let root: Element | null = null;
  try {
    const x = P.parseFromString(src, "image/svg+xml");
    const r = x.documentElement;
    if (!x.querySelector("parsererror") && r && r.localName === "svg" && r.namespaceURI === SVG_NS) root = r;
  } catch { /* fall through */ }
  if (!root) {
    const h = P.parseFromString(scrubSvgText(src), "text/html");
    const r = h.body?.querySelector("svg");
    if (r && r.namespaceURI === SVG_NS) root = r;
  }
  if (!root) return null;
  cleanSvgTree(root);
  return root;
}

/** String in, string out (for code that must keep markup). The serialized result is safe to give to innerHTML. */
export function sanitizeSvg(markup: string): string {
  const el = sanitizeSvgElement(markup);
  if (!el) return typeof DOMParser === "undefined" ? scrubSvgText(stripDoctype(markup)) : "";
  // HTML ends a comment that starts with ">" or "->" at once (XML does not): pad them so a re-parse cannot break out
  const w = el.ownerDocument.createTreeWalker(el, 0x80 /* NodeFilter.SHOW_COMMENT */);
  for (let n = w.nextNode(); n; n = w.nextNode()) if (/^-?>/.test(n.nodeValue || "")) n.nodeValue = " " + n.nodeValue;
  return new XMLSerializer().serializeToString(el);
}
