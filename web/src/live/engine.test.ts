import {describe, expect, it} from "vitest";
import {makeSayer} from "./engine";

describe("spoken event lines (makeSayer)", () => {
  it("distinct lines are all said, one after another; the same line repeats at most once per 6 s", () => {
    const said: string[] = [], s = makeSayer(t => said.push(t));
    s.say("Stage 1: glycolysis splits glucose.", 0);
    s.say("Stage 2: the Krebs cycle.", 10);           // arrives while stage 1 is still being spoken: waits, is not dropped
    s.say("Stage 1: glycolysis splits glucose.", 20);  // the same line again: dropped
    expect(said).toEqual(["Stage 1: glycolysis splits glucose."]);
    s.flush(500);
    expect(said).toHaveLength(1);                      // no cutting off the first line
    s.flush(5000);
    expect(said).toEqual(["Stage 1: glycolysis splits glucose.", "Stage 2: the Krebs cycle."]);
    s.say("Stage 1: glycolysis splits glucose.", 5500);
    s.flush(12000);
    expect(said).toHaveLength(2);                      // within 6 s of the first time
    s.say("Stage 1: glycolysis splits glucose.", 12000);
    expect(said).toHaveLength(3);
  });
  it("keeps at most 3 lines waiting and forgets everything on clear", () => {
    const said: string[] = [], s = makeSayer(t => said.push(t));
    ["a", "b", "c", "d", "e"].forEach((t, i) => s.say(t, i));
    for (let now = 0; now < 60000; now += 100) s.flush(now);
    expect(said).toEqual(["a", "c", "d", "e"]);
    s.clear(); s.say("a", 60000);
    expect(said).toEqual(["a", "c", "d", "e", "a"]);
  });
});
