import {describe, expect, it} from "vitest";
import type {ExplainerSkeleton} from "../lib/types";
import {canBuild, leaveOut, removeItem} from "./proposal";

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
