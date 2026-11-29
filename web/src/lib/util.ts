// Small helpers shared by the stage, the journey map and LIVE.

/** Several SVGs on one page share an id namespace: prefix each picture's ids so clip paths and gradients don't collide.
    The prefix is spliced into attributes, so anything outside [A-Za-z0-9_-] is replaced (defense in depth: level ids
    come from published wonderflows too, and the server already refuses odd ones). */
export function scopeIds(s: string, p: string): string {
  p = p.replace(/[^A-Za-z0-9_-]/g, "_");
  const ids = new Set([...s.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
  if (!ids.size) return s;
  return s.replace(/\sid="([^"]+)"/g, (_m, id) => ` id="${p}${id}"`)
    .replace(/url\(\s*['"]?#([^)'"]+)['"]?\s*\)/g, (m, id) => (ids.has(id) ? `url(#${p}${id})` : m))
    .replace(/href="#([^"]+)"/g, (m, id) => (ids.has(id) ? `href="#${p}${id}"` : m));
}

export function norm(x: unknown): string {
  return String(x ?? "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

export function sameLabel(a: unknown, b: unknown): boolean {
  const x = norm(a), y = norm(b);
  return !!x && !!y && (x === y || (Math.min(x.length, y.length) >= 3 && (x.includes(y) || y.includes(x))));
}

/** Render an SVG string to a PNG data URL (for Gemini's vision checks). */
export function toPng(svg: string): Promise<string> {
  return new Promise((ok, bad) => {
    const img = new Image(), url = URL.createObjectURL(new Blob([svg], {type: "image/svg+xml"}));
    img.onload = () => {
      const k = 1024 / Math.max(img.naturalWidth || 1024, img.naturalHeight || 1024);
      const c = document.createElement("canvas");
      c.width = Math.round((img.naturalWidth || 1024) * k); c.height = Math.round((img.naturalHeight || 1024) * k);
      const ctx = c.getContext("2d")!;
      ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); ok(c.toDataURL("image/png"));
    };
    img.onerror = bad; img.src = url;
  });
}

export function svgThumb(svg: string): string {
  return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
}

/** Number formatting for readouts and plots. */
export function fmt(v: number): string {
  if (!Number.isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a < 1e-9) return "0";
  if (a >= 1e6 || a < 1e-3) return v.toExponential(2);
  return String(+v.toPrecision(3));
}
