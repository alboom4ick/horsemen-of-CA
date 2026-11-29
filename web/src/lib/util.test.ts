import {describe, expect, it} from "vitest";
import {norm, sameLabel, scopeIds} from "./util";

const SVG = '<svg><defs><clipPath id="c"><rect/></clipPath></defs><g id="a" clip-path="url(#c)"><use href="#a"/></g></svg>';

describe("scopeIds", () => {
  it("prefixes ids and the local references to them", () => {
    const s = `<svg><defs><linearGradient id="g1"/><clipPath id="c"/></defs><rect fill="url(#g1)" clip-path="url('#c')"/><use href="#g1"/><use xlink:href="#c"/></svg>`;
    const out = scopeIds(s, "z3_");
    expect(out).toContain(`id="z3_g1"`);
    expect(out).toContain(`id="z3_c"`);
    expect(out).toContain(`fill="url(#z3_g1)"`);
    expect(out).toContain(`clip-path="url(#z3_c)"`);
    expect(out).toContain(`<use href="#z3_g1"/>`);
    expect(out).toContain(`xlink:href="#z3_c"`);
  });
  it("leaves references to unknown ids and data-id attributes alone", () => {
    const s = `<svg><g id="a" data-id="b"/><rect fill="url(#other)"/><use href="#nope"/></svg>`;
    const out = scopeIds(s, "p_");
    expect(out).toContain(`data-id="b"`);
    expect(out).toContain(`url(#other)`);
    expect(out).toContain(`href="#nope"`);
  });
  it("returns the string unchanged when there are no ids", () => {
    const s = `<svg><rect fill="url(#x)"/></svg>`;
    expect(scopeIds(s, "p_")).toBe(s);
  });
  it("prefixes ids and their references (nested defs)", () => {
    const out = scopeIds(SVG, "zn1_");
    expect(out).toContain('id="zn1_a"');
    expect(out).toContain('id="zn1_c"');
    expect(out).toContain("url(#zn1_c)");
    expect(out).toContain('href="#zn1_a"');
  });
  it("never splices markup from the prefix into attributes", () => {
    const evil = 'z"><img src=x onerror=1>_';
    const out = scopeIds(SVG, evil);
    expect(out).not.toContain('"><img src=x onerror=1>');
    expect(out).not.toContain("<img");
    expect(out).not.toMatch(/id="[^"]*[<>\s=][^"]*"/);
    expect(out).toMatch(/id="[A-Za-z0-9_-]+a"/);
  });
});

describe("label matching", () => {
  it("norm lowercases and collapses punctuation", () => {
    expect(norm("  Optic–Nerve (CN II) ")).toBe("optic nerve cn ii");
    expect(norm(null)).toBe("");
  });
  it("sameLabel matches equal or contained names of 3+ characters", () => {
    expect(sameLabel("Optic nerve", "optic-nerve")).toBe(true);
    expect(sameLabel("left ventricle", "ventricle")).toBe(true);
    expect(sameLabel("ab", "abc")).toBe(false);
    expect(sameLabel("", "x")).toBe(false);
  });
});
