import {describe, expect, it} from "vitest";
import {boxGap, distToBox, pickNamed, type Box} from "./parts";

const B = (x: number, y: number, w = 10, h = 10): Box => ({x, y, w, h});

describe("box geometry", () => {
  it("distToBox is 0 inside and the edge distance outside", () => {
    expect(distToBox({x: 5, y: 5}, B(0, 0))).toBe(0);
    expect(distToBox({x: 13, y: 14}, B(0, 0))).toBe(5);
  });
  it("boxGap is 0 for touching or overlapping boxes", () => {
    expect(boxGap(B(0, 0), B(10, 0))).toBe(0);
    expect(boxGap(B(0, 0), B(5, 5))).toBe(0);
    expect(boxGap(B(0, 0), B(13, 14))).toBe(5);
  });
});

describe("pickNamed: which shapes of a name belong to the label", () => {
  // two pieces of one bracket on the left (A, B), a third piece chained to B (D), a second bracket far right (C)
  const boxes = [B(0, 0), B(12, 0), B(100, 0), B(24, 0)];
  it("takes the shape nearest the anchor first", () => {
    expect(pickNamed(boxes, {x: 105, y: 5}, 5)).toEqual([2]);
  });
  it("adds same-named shapes close to it, chained, but not the far object", () => {
    expect(pickNamed(boxes, {x: 0, y: 20}, 5)).toEqual([0, 1, 3]);
  });
  it("on a tie prefers the smallest shape", () => {
    expect(pickNamed([B(0, 0, 100, 100), B(40, 40, 10, 10)], {x: 45, y: 45}, 1)).toEqual([1, 0]);
  });
  it("returns nothing for no shapes", () => {
    expect(pickNamed([], {x: 0, y: 0}, 5)).toEqual([]);
  });
});
