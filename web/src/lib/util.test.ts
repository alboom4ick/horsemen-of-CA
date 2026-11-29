import {describe, expect, it} from "vitest";
import {scopeIds} from "./util";

const SVG = '<svg><defs><clipPath id="c"><rect/></clipPath></defs><g id="a" clip-path="url(#c)"><use href="#a"/></g></svg>';

describe("scopeIds", () => {
  it("prefixes ids and their references", () => {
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
