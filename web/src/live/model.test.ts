import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import type {SimSpec} from "../lib/types";
import {mapPt} from "./geom";
import type {Part, PartIndex} from "./indexParts";
import {advanceFlow, compileSpec, derive, flowDot, partMatrix, stepSim} from "./model";

const load = (name: string): SimSpec =>
  JSON.parse(readFileSync(new URL(`../../../tests/fixtures/${name}.simspec.json`, import.meta.url), "utf8")) as SimSpec;
const idx = () => ({list: [], byKey: new Map()}) as unknown as PartIndex;

function start(sim: SimSpec, over: Record<string, number> = {}) {
  const C = compileSpec(sim, idx());
  const env: Record<string, number> = {t: 0};
  for (const p of sim.params) env[p.id] = p.value;
  for (const s of sim.state) env[s.id] = s.init;
  Object.assign(env, over);
  derive(C, env);
  return {C, env};
}
function run(sim: SimSpec, over: Record<string, number>, seconds: number) {
  const {C, env} = start(sim, over), h = 0.02;
  let ok = true;   // a step that blew up and was rolled back must fail the test, not hide in the result
  for (let i = 0; i < Math.round(seconds / h); i++) ok = stepSim(C, env, h, () => {}) && ok;
  expect(ok).toBe(true);
  return env;
}

/* ---------- plain parts, no DOM: the bindings work on bbox / center only ---------- */
const part = (key: string, bbox: [number, number, number, number]): Part => ({
  key, name: key, label: key, els: [], shapes: [], followers: [], geo: [], pts: [], bbox, center: [bbox[0] + bbox[2] / 2, bbox[1] + bbox[3] / 2],
  tf: [], styles: [], M: null, dash: 0, moves: false, parent: null, pin: false,
});
const index = (...ps: Part[]) => ({list: ps, byKey: new Map(ps.map(P => [P.key, P])), summary: []}) as PartIndex;
const pendulum = (expr: string, dir: string): SimSpec => ({
  params: [{id: "L", label: "length", value: 1, min: 0.5, max: 2}, {id: "g", label: "g", value: 9.81, min: 1, max: 20}],
  state: [{id: "theta", init: 0}, {id: "omega", init: 0}],
  equations: {theta: "omega", omega: "-g/L*sin(theta)"},
  bindings: [{part: "bob", attr: "rotate", expr, origin: [0, 0], increase_moves: dir}],   // the pivot (0,0) is above the bob
});
/** Where the bob's centre is drawn when theta = 0.2 rad (it hangs straight down at theta = 0, the drawn pose). */
function bobAt(expr: string, dir: string): number[] {
  const bob = part("bob", [-10, 90, 20, 20]), sim = pendulum(expr, dir), C = compileSpec(sim, index(bob));
  const env: Record<string, number> = {t: 0, L: 1, g: 9.81, theta: 0.2, omega: 0}; derive(C, env);
  return mapPt(partMatrix(bob, env), bob.center);
}

describe("flows walk a path drawn inside a scaled <g transform>", () => {
  // a straight path from (0,0) to (300,0) in its own coordinates, drawn under matrix(0.33 0 0 0.33 10 20) like the volcano SVGs
  const line = {getTotalLength: () => 300, getPointAtLength: (s: number) => ({x: s, y: 0})} as unknown as SVGGeometryElement;
  const spec = (): SimSpec => ({params: [], state: [{id: "x", init: 0}], equations: {x: "0"}, flows: [{along: "lava", speed: "33", count: 3, color: "#f00"}]});
  it("dots land in root space, move with the part, and the speed is in root units", () => {
    const lava = {...part("lava", [10, 20, 99, 1]), shapes: [line as unknown as SVGGraphicsElement], shapeM: new Map([[line as Element, [0.33, 0, 0, 0.33, 10, 20]]])};
    const C = compileSpec(spec(), index(lava)), fl = C.flows[0];
    expect(fl.k).toBeCloseTo(0.33, 9);
    expect(flowDot(fl, 0)).toEqual([10, 20]);
    const q = flowDot(fl, 1);   // a third of the way along: 100 path units = 33 root units
    expect(q[0]).toBeCloseTo(43, 9); expect(q[1]).toBeCloseTo(20, 9);
    advanceFlow(fl, 33, 1);   // 33 root units in one second = 100 path units
    expect(fl.phase).toBeCloseTo(100, 9);
    expect(flowDot(fl, 0)[0]).toBeCloseTo(43, 9);
    lava.M = [1, 0, 0, 1, 5, -5];   // the part moved: the dots go with it
    expect(flowDot(fl, 0)[0]).toBeCloseTo(48, 9); expect(flowDot(fl, 0)[1]).toBeCloseTo(15, 9);
  });
  it("a path drawn in root coordinates is unchanged", () => {
    const lava = {...part("lava", [0, 0, 300, 1]), shapes: [line as unknown as SVGGraphicsElement]};
    const fl = compileSpec(spec(), index(lava)).flows[0];
    expect(fl.m).toBeNull(); expect(fl.k).toBe(1);
    advanceFlow(fl, 30, 1); expect(flowDot(fl, 0)).toEqual([30, 0]);
  });
});

describe("signFor: the engine fixes the screen direction Gemini states", () => {
  it("rotate deg(theta) with increase_moves right about a pivot above the bob swings the bob right", () => {
    // SVG rotate is clockwise on screen, which swings a bob below its pivot to the LEFT: the sign must flip
    expect(bobAt("deg(theta)", "right")[0]).toBeGreaterThan(0);
    expect(bobAt("-deg(theta)", "right")[0]).toBeGreaterThan(0);   // a minus already written in is trusted as is
    expect(bobAt("deg(theta)", "left")[0]).toBeLessThan(0);
    const bob = part("bob", [-10, 90, 20, 20]); compileSpec(pendulum("deg(theta)", "right"), index(bob));
    expect(bob.tf[0].sign).toBe(-1);
  });
  it("translateY with increase_moves up moves the part up the screen (SVG y points down)", () => {
    const at = (expr: string, dir: string) => {
      const box = part("box", [0, 0, 10, 10]);
      const C = compileSpec({params: [], state: [{id: "y", init: 0}], equations: {y: "0"}, bindings: [{part: "box", attr: "translateY", expr, increase_moves: dir}]}, index(box));
      const env: Record<string, number> = {t: 0, y: 3}; derive(C, env);
      return mapPt(partMatrix(box, env), box.center)[1];
    };
    expect(at("y", "up")).toBeCloseTo(2, 9);
    expect(at("-y", "up")).toBeCloseTo(2, 9);
    expect(at("y", "down")).toBeCloseTo(8, 9);
  });
  it("a pinned rider stays upright and touching its rotating carrier; a rigid one turns with it", () => {
    const sim = (mode: "pin" | "rigid"): SimSpec => ({params: [], state: [{id: "a", init: 0}], equations: {a: "0"},
      bindings: [{part: "beam", attr: "rotate", expr: "deg(a)", origin: [0, 0]}], attach: [{part: "w", to: "beam", mode}]});
    for (const mode of ["pin", "rigid"] as const) {
      const beam = part("beam", [-100, -5, 200, 10]), w = part("w", [40, -25, 20, 20]), C = compileSpec(sim(mode), index(beam, w));
      const env: Record<string, number> = {t: 0, a: 0.5}; derive(C, env);
      const Mb = partMatrix(beam, env), Mw = partMatrix(w, env);
      if (mode === "rigid") { Mw.forEach((v, i) => expect(v).toBeCloseTo(Mb[i], 9)); continue; }
      expect(w.pinAt).toEqual([50, -5]);   // the side that touches the beam
      [1, 0, 0, 1].forEach((v, i) => expect(Mw[i]).toBeCloseTo(v, 9));   // upright: translation only
      const a = mapPt(Mw, w.pinAt!), b = mapPt(Mb, w.pinAt!);
      expect(a[0]).toBeCloseTo(b[0], 9); expect(a[1]).toBeCloseTo(b[1], 9);
    }
  });
});

describe("stepSim", () => {
  it("rolls back and returns false on a non-finite step", () => {
    const sim: SimSpec = {params: [], state: [{id: "x", init: 0}], derived: [{id: "x2", expr: "2*x"}], equations: {x: "x > 1 ? 1/0 : 1"}};
    const C = compileSpec(sim, index()), env: Record<string, number> = {t: 0.3, x: 0.5}; derive(C, env);
    expect(stepSim(C, env, 0.01, () => {})).toBe(true);
    expect(env.x).toBeCloseTo(0.51, 12);
    env.x = 1.5; derive(C, env);
    expect(stepSim(C, env, 0.01, () => {})).toBe(false);
    expect(env.x).toBe(1.5);
    expect(env.t).toBeCloseTo(0.31, 12);
    expect(env.x2).toBe(3);   // derived values are recomputed from the restored state
  });
  it("an event's set runs at every step while it is true; its say only on the rising edge", () => {
    const sim: SimSpec = {params: [], state: [{id: "x", init: 0}, {id: "n", init: 0}], equations: {x: "1", n: "0"},
      events: [{when: "x > 0.5", set: {n: "n + 1"}, say: "halfway"}]};
    const C = compileSpec(sim, index()), env: Record<string, number> = {t: 0, x: 0, n: 0}; derive(C, env);
    const said: string[] = []; let on = 0;
    for (let i = 0; i < 100; i++) { stepSim(C, env, 0.01, t => said.push(t)); if (env.x > 0.5) on++; }
    expect(on).toBeGreaterThan(45);
    expect(env.n).toBe(on);
    expect(said).toEqual(["halfway"]);
  });
  it("the documented flag pattern times one pendulum swing to within 2% of 2*pi*sqrt(L/g)", () => {
    const L = 1, g = 9.81;
    const sim: SimSpec = {
      params: [{id: "L", label: "length", value: L, min: 0.5, max: 2}, {id: "g", label: "g", value: g, min: 1, max: 20}],
      state: [{id: "theta", init: 0.1}, {id: "omega", init: 0}, {id: "armed", init: 0}, {id: "period", init: 0}, {id: "t_last", init: 0}],
      equations: {theta: "omega", omega: "-g/L*sin(theta)", armed: "0", period: "0", t_last: "0"},
      events: [{when: "theta < 0 && armed < 0.5", set: {armed: "1"}},
               {when: "theta >= 0 && armed > 0.5", set: {period: "t - t_last", t_last: "t", armed: "0"}}],
    };
    const env = run(sim, {}, 6);   // the first reading starts at t = 0, mid-swing; the later ones are full swings
    const T = 2 * Math.PI * Math.sqrt(L / g);
    expect(Math.abs(env.period - T) / T).toBeLessThan(0.02);
  });
});

describe("compiled goldens run in the RK4 engine", () => {
  it("cellular respiration reaches 30 ATP with oxygen at stage 2", () => {
    const env = run(load("cellular-respiration"), {stage: 2, oxygen_on: 1}, 120);
    console.log("n_atp oxygen on:", env.n_atp);
    expect(env.n_atp).toBeCloseTo(30, 0);
  });
  it("cellular respiration stays at 2 ATP without oxygen", () => {
    const env = run(load("cellular-respiration"), {stage: 2, oxygen_on: 0}, 120);
    console.log("n_atp oxygen off:", env.n_atp);
    expect(env.n_atp).toBeGreaterThan(1.9);
    expect(env.n_atp).toBeLessThan(2.1);
  });
  it("pendulum period matches 2*pi*sqrt(len/g)", () => {
    const {env} = start(load("pendulum"));
    expect(Math.abs(env.period - 2 * Math.PI * Math.sqrt(1 / 9.81))).toBeLessThan(1e-6);
  });
});
