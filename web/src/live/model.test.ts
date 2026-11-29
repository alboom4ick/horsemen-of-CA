import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import type {SimSpec} from "../lib/types";
import type {PartIndex} from "./indexParts";
import {compileSpec, derive, stepSim} from "./model";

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
  for (let i = 0; i < Math.round(seconds / h); i++) stepSim(C, env, h, () => {});
  return env;
}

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
