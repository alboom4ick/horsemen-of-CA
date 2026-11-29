import {describe, expect, it} from "vitest";
import {badgeText, forgetToken, readToken, saveToken} from "./educator";

function memory(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; }, clear: () => m.clear(), key: i => [...m.keys()][i] ?? null,
    getItem: k => m.get(k) ?? null, setItem: (k, v) => void m.set(k, String(v)), removeItem: k => void m.delete(k),
  };
}

describe("badgeText", () => {
  it("shows the institution only, never a name", () => {
    expect(badgeText({status: "verified", institution: "Humboldt Universität Berlin"})).toBe("✔ Verified · Humboldt Universität Berlin");
  });
  it("pending review", () => {
    expect(badgeText({status: "pending", institution: "charite.de"})).toBe("Verification pending review");
  });
  it("nothing for rejected or unknown", () => {
    expect(badgeText({status: "rejected", institution: "x"})).toBe("");
    expect(badgeText(null)).toBe("");
  });
});

describe("token storage", () => {
  it("round-trips and forgets", () => {
    const s = memory();
    expect(readToken(s)).toBeNull();
    saveToken("abc", s);
    expect(readToken(s)).toBe("abc");
    forgetToken(s);
    expect(readToken(s)).toBeNull();
  });
  it("survives a storage that throws (private mode)", () => {
    const broken = {getItem: () => { throw new Error("no"); }, setItem: () => { throw new Error("no"); }, removeItem: () => { throw new Error("no"); }} as unknown as Storage;
    expect(readToken(broken)).toBeNull();
    expect(() => saveToken("x", broken)).not.toThrow();
    expect(() => forgetToken(broken)).not.toThrow();
  });
});
