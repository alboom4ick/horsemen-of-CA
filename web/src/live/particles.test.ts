import {describe, expect, it} from "vitest";
import {drawnCount, layoutParticles, mulberry32, moveParticles} from "./particles";

const BOX: [number, number, number, number] = [0, 0, 100, 50];
const inside = (p: [number, number]) => p[0] >= 4 && p[0] <= 96 && p[1] >= 2 && p[1] <= 48;

describe("particles", () => {
  it("drawnCount rounds and clamps", () => {
    expect(drawnCount(5.6, 30)).toBe(6);
    expect(drawnCount(60, 40)).toBe(40);
    expect(drawnCount(-1, 10)).toBe(0);
    expect(drawnCount(NaN, 10)).toBe(0);
  });
  it("layout is deterministic and inside the inset box", () => {
    const a = layoutParticles(20, BOX, 1);
    expect(a).toHaveLength(20);
    expect(a.every(inside)).toBe(true);
    expect(layoutParticles(20, BOX, 1)).toEqual(a);
    expect(layoutParticles(20, BOX, 2)).not.toEqual(a);
  });
  it("random walk and drift keep points inside the box; still does not move", () => {
    for (const motion of ["random_walk", "drift"] as const) {
      const pts = layoutParticles(20, BOX, 3), rnd = mulberry32(4);
      for (let i = 0; i < 1000; i++) moveParticles(pts, BOX, motion, 0.016, rnd);
      expect(pts.every(inside)).toBe(true);
    }
    const pts = layoutParticles(5, BOX, 3), before = JSON.stringify(pts);
    moveParticles(pts, BOX, "still", 0.5, mulberry32(1));
    expect(JSON.stringify(pts)).toBe(before);
  });
  it("random walk actually moves", () => {
    const pts = layoutParticles(5, BOX, 3), before = JSON.stringify(pts);
    moveParticles(pts, BOX, "random_walk", 0.1, mulberry32(1));
    expect(JSON.stringify(pts)).not.toBe(before);
  });
});
