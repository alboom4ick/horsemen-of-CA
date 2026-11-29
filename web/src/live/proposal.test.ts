import {describe, expect, it} from "vitest";
import type {ExplainerSkeleton, LevelNode} from "../lib/types";
import {readFileSync} from "node:fs";
import {canBuild, compileRequest, leaveOut, lockedNote, needsVectorParts, normalizeSkeleton, REBUILD_LABEL, removeItem} from "./proposal";

const sk = (): ExplainerSkeleton => ({
  meta: {topic: "cellular respiration", title: "Cellular respiration", domain: "biology", level: "intro", depth: "moderate"},
  learning_goals: ["Glucose and oxygen make ATP"],
  scope: {includes: ["glycolysis"], excludes: ["photosynthesis"], simplifications: ["about 30 ATP per glucose"]},
  objects: [{id: "glucose", label: "Glucose", kind: "molecule"}, {id: "atp", label: "ATP", kind: "molecule"}],
  processes: [{id: "glycolysis", label: "Glycolysis", type: "reaction"}],
  controls: [{id: "oxygen", label: "Oxygen", widget: "toggle"}],
});

describe("proposal editing", () => {
  it("removeItem drops the item from the given list only", () => {
    const a = sk(), b = removeItem(a, "objects", "atp");
    expect(b.objects.map(o => o.id)).toEqual(["glucose"]);
    expect(b.processes).toEqual(a.processes);
    expect(b.controls).toEqual(a.controls);
  });
  it("removing the last process makes canBuild false", () => {
    const a = sk();
    expect(canBuild(a)).toBe(true);
    expect(canBuild(removeItem(a, "processes", "glycolysis"))).toBe(false);
  });
  it("no objects makes canBuild false", () => {
    let a = sk();
    a = removeItem(removeItem(a, "objects", "atp"), "objects", "glucose");
    expect(canBuild(a)).toBe(false);
  });
  it("leaveOut removes the object and adds its label to excludes once", () => {
    const a = leaveOut(sk(), "atp");
    expect(a.objects.map(o => o.id)).toEqual(["glucose"]);
    expect(a.scope.excludes).toEqual(["photosynthesis", "ATP"]);
    const twice = leaveOut({...a, objects: [...a.objects, {id: "atp", label: "ATP"}]}, "atp");
    expect(twice.scope.excludes).toEqual(["photosynthesis", "ATP"]);
    expect(twice.objects.map(o => o.id)).toEqual(["glucose"]);
  });
  it("leaveOut of an unknown id changes nothing", () => {
    const a = sk();
    expect(leaveOut(a, "nope")).toEqual(a);
  });
  it("does not mutate its input", () => {
    const a = sk(), copy = JSON.parse(JSON.stringify(a));
    removeItem(a, "objects", "atp"); removeItem(a, "processes", "glycolysis"); removeItem(a, "controls", "oxygen"); leaveOut(a, "glucose");
    expect(a).toEqual(copy);
  });
});

describe("normalizeSkeleton (a malformed skeleton never crashes the proposal card)", () => {
  it("fills missing scope, goals and meta with empty values", () => {
    const n = normalizeSkeleton({meta: {depth: "deep"}, objects: [{id: "a", label: "A"}], processes: [{id: "p", label: "P", type: "law"}]});
    expect(n.learning_goals).toEqual([]);
    expect(n.scope).toEqual({includes: [], excludes: [], simplifications: []});
    expect(n.meta.title).toBe("");
    expect(n.meta.depth).toBe("deep");
    expect(n.controls).toEqual([]);
    expect(canBuild(n)).toBe(true);
  });
  it("turns non-string labels and list entries into strings and drops non-objects", () => {
    const n = normalizeSkeleton({meta: {title: 5}, learning_goals: "goal", scope: {excludes: ["x", 3, null], simplifications: "s"},
                                 objects: [{id: "a", label: 7}, null, "b", {label: "no id"}], processes: {}, controls: [{id: "c"}]});
    expect(n.meta.title).toBe("5");
    expect(n.learning_goals).toEqual([]);
    expect(n.scope.excludes).toEqual(["x", "3"]);
    expect(n.scope.simplifications).toEqual([]);
    expect(n.objects).toEqual([{id: "a", label: "7"}]);
    expect(n.processes).toEqual([]);
    expect(n.controls).toEqual([{id: "c", label: "c"}]);
  });
  it("survives null, arrays and strings", () => {
    for (const bad of [null, undefined, [], "x", 3]) {
      const n = normalizeSkeleton(bad);
      expect(n.objects).toEqual([]); expect(n.scope.excludes).toEqual([]); expect(canBuild(n)).toBe(false);
    }
  });
  it("leaveOut works on a normalized skeleton whose label was not a string", () => {
    const n = normalizeSkeleton({meta: {}, objects: [{id: "a", label: 42}], processes: [], scope: {}});
    expect(leaveOut(n, "a").scope.excludes).toEqual(["42"]);
  });
  it("keeps a well-formed skeleton unchanged", () => {
    expect(normalizeSkeleton(sk())).toEqual(sk());
  });
});

describe("LIVE request guards", () => {
  const node = (x: Partial<LevelNode> = {}) =>
    ({id: "n1", parent: null, children: {}, title: "Cell", state: "done", narration: "n", drawn: "d", picture_prompt: "p", ...x}) as LevelNode;
  it("only a plain sim needs separate vector parts; explainers do not", () => {
    expect(needsVectorParts(node({sim: {} as never}))).toBe(true);
    expect(needsVectorParts(node({sim: {} as never, explainer: {} as never}))).toBe(false);
    expect(needsVectorParts(node())).toBe(false);
  });
  it("the compile request carries the experiment brief and bypasses the cache on rebuild", () => {
    const first = compileRequest(node({sim_brief: "Compare with and without oxygen"}), sk(), {topic: "t", parts: [], viewBox: null, png: ""});
    expect(first.brief).toBe("Compare with and without oxygen");
    expect(first.fresh).toBe(false);
    expect(first.key).toBe("d");
    const again = compileRequest(node({sim: {} as never}), sk(), {topic: "t", parts: [], viewBox: null, png: ""});
    expect(again.fresh).toBe(true);
    expect(again.brief).toBe("");
  });
  it("the locked what-if note names the real Rebuild button", () => {
    const text = lockedNote(["n_lactate"]);
    expect(text).toContain("n_lactate");
    expect(text).toContain(REBUILD_LABEL);
    const panel = readFileSync(new URL("../components/LivePanel.tsx", import.meta.url), "utf8");
    expect(panel).toContain("{REBUILD_LABEL}");
  });
});
