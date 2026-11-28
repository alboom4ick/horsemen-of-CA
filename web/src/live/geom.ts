// 2D affine matrices as [a, b, c, d, e, f] (same layout as SVG matrix()), plus colour helpers.
export type Mat = number[];
export type P2 = [number, number];
export const SVGNS = "http://www.w3.org/2000/svg";

export function mmul(A: Mat, B: Mat): Mat {
  return [A[0] * B[0] + A[2] * B[1], A[1] * B[0] + A[3] * B[1], A[0] * B[2] + A[2] * B[3], A[1] * B[2] + A[3] * B[3],
          A[0] * B[4] + A[2] * B[5] + A[4], A[1] * B[4] + A[3] * B[5] + A[5]];
}
export function mapPt(M: Mat | null | undefined, q: P2): P2 { return M ? [M[0] * q[0] + M[2] * q[1] + M[4], M[1] * q[0] + M[3] * q[1] + M[5]] : q; }
export function unmapPt(M: Mat | null | undefined, q: P2): P2 {
  if (!M) return q;
  const d = M[0] * M[3] - M[1] * M[2] || 1e-9, x = q[0] - M[4], y = q[1] - M[5];
  return [(M[3] * x - M[2] * y) / d, (-M[1] * x + M[0] * y) / d];
}
export function hexRgb(h: string): number[] {
  h = h.slice(1); if (h.length < 6) h = [...h.slice(0, 3)].map(c => c + c).join("");
  return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16));
}
export function mixColors(cols: number[][], k: number): string {
  k = Math.min(Math.max(k, 0), 1) * (cols.length - 1);
  const i = Math.min(Math.floor(k), cols.length - 2), f = k - i;
  return "rgb(" + cols[i].map((c, j) => Math.round(c + (cols[i + 1][j] - c) * f)).join(",") + ")";
}
export function svgEl<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, parent?: Element): SVGElementTagNameMap[K] {
  const e = document.createElementNS(SVGNS, tag);
  for (const k in attrs) e.setAttribute(k, String(attrs[k]));
  if (parent) parent.appendChild(e);
  return e;
}
