import {describe, expect, it} from "vitest";
import type {LabelRef} from "./parts";
import {active, findMentions} from "./spoken";

const ref = (label: string): LabelRef => ({t: {} as SVGTextElement, label});

describe("spoken highlight mentions", () => {
  const labels = [ref("Optic nerve"), ref("Retina"), ref("Lens"), ref("Ciliary body")];
  const found = (text: string) => findMentions(text, labels).map(m => [text.slice(m.start, m.end), m.ref.label]);

  it("finds full names, case-insensitively", () => {
    expect(found("The lens bends light onto the Retina.")).toEqual([["lens", "Lens"], ["Retina", "Retina"]]);
  });
  it("matches singular and plural forms", () => {
    expect(found("Both retinas and lenses age.")).toEqual([["retinas", "Retina"], ["lenses", "Lens"]]);
  });
  it("uses a unique head noun ('nerve' for 'optic nerve')", () => {
    expect(found("The nerve carries signals.")).toEqual([["nerve", "Optic nerve"]]);
  });
  it("does not use a head noun shared by two labels or a stop word", () => {
    const two = [ref("optic nerve"), ref("auditory nerve"), ref("upper part")];
    expect(findMentions("the nerve in this part", two)).toEqual([]);
  });
  it("the longer full-name match wins over an overlapping head-noun match", () => {
    expect(found("The optic nerve leaves the eye.")).toEqual([["optic nerve", "Optic nerve"]]);
  });
  it("does not match inside other words", () => {
    expect(found("Lensing and retinal")).toEqual([]);
  });
});

describe("spoken highlight timing", () => {
  const text = "First the lens, much later the retina.";
  const ms = findMentions(text, [ref("lens"), ref("retina")]);
  it("lights a mention as it starts and keeps it a while", () => {
    expect(active(ms, 0)).toBeNull();
    expect(active(ms, ms[0].start)?.ref.label).toBe("lens");
    expect(active(ms, ms[1].start + 1)?.ref.label).toBe("retina");
    expect(active(ms, ms[1].end + 1000)).toBeNull();
  });
});
