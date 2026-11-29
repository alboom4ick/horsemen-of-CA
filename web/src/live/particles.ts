// Particles for LIVE: a swarm of dots whose count follows a model variable (gas molecules, ions, ...).
import type {SimParticles} from "../lib/types";
import type {P2} from "./geom";

export type Box = [number, number, number, number];   // x, y, width, height
const INSET = 0.04;

/** Small seeded PRNG (mulberry32): same seed, same sequence. */
export function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function drawnCount(value: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(Math.max(Math.round(value), 0), Math.max(0, max));
}

const bounds = (b: Box) => ({x0: b[0] + b[2] * INSET, x1: b[0] + b[2] * (1 - INSET), y0: b[1] + b[3] * INSET, y1: b[1] + b[3] * (1 - INSET)});

export function layoutParticles(n: number, box: Box, seed: number): P2[] {
  const r = mulberry32(seed), {x0, x1, y0, y1} = bounds(box);
  return Array.from({length: n}, () => [x0 + r() * (x1 - x0), y0 + r() * (y1 - y0)] as P2);
}

/** Moves the points in place, keeping them inside the inset box. */
export function moveParticles(pts: P2[], box: Box, motion: SimParticles["motion"], dt: number, rnd: () => number): void {
  if (motion === "still" || !(dt > 0)) return;
  const {x0, x1, y0, y1} = bounds(box), step = 0.6 * Math.min(box[2], box[3]) * Math.sqrt(dt), clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);
  for (const p of pts) {
    if (motion === "random_walk") {
      p[0] = clamp(p[0] + (rnd() - 0.5) * 2 * step, x0, x1);
      p[1] = clamp(p[1] + (rnd() - 0.5) * 2 * step, y0, y1);
    } else {   // drift: slow rise with a little sway, wrapping from the top back to the bottom
      p[1] -= 0.12 * (y1 - y0) * dt;
      if (p[1] < y0) p[1] = y1 - (y0 - p[1]) % Math.max(y1 - y0, 1e-9);
      p[0] = clamp(p[0] + (rnd() - 0.5) * 0.3 * step, x0, x1);
    }
  }
}
