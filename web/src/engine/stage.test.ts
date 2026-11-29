import {describe, expect, it} from "vitest";
import {isZoomLabel} from "./stage";

describe("zoom labels", () => {
  it("keeps names of things", () => {
    for (const s of ["Spring", "Equilibrium position", "optic nerve", "Fulcrum", "2 atria", "4 chambers", "3D printer", "pH scale"])
      expect(isZoomLabel(s), s).toBe(true);
    expect(isZoomLabel("Support", "label")).toBe(true);
  });
  it("skips numbers, ticks and one-letter symbols", () => {
    for (const s of ["", "12", "30°", "x", "θ", "L", "d", "F", "F₁", "(3)"]) expect(isZoomLabel(s), s).toBe(false);
  });
  it("skips equations and values with units", () => {
    for (const s of ["E × dE = L × dL", "F = ma", "10 cm", "9.8 m/s²", "5 kg", "100 °C", "20 Hz", "3.2 × 10^5 Pa"])
      expect(isZoomLabel(s), s).toBe(false);
  });
  it("skips texts a library diagram marks as symbols, formulas, values or legend", () => {
    expect(isZoomLabel("dE", "letter")).toBe(false);
    expect(isZoomLabel("glucose + oxygen", "working")).toBe(false);
    expect(isZoomLabel("Oxygenated blood", "legend")).toBe(false);
    expect(isZoomLabel("2.4 m", "value")).toBe(false);
  });
  it("skips very long texts", () => {
    expect(isZoomLabel("a".repeat(61))).toBe(false);
  });
});
