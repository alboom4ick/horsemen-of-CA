import {beforeEach, describe, expect, it, vi} from "vitest";
import type {LevelNode} from "../lib/types";

// heavy modules (DOM, audio, LIVE engine, IndexedDB) are mocked; the store and the guard are real
const m = vi.hoisted(() => ({
  api: {level: vi.fn(), options: vi.fn(), draw: vi.fn(), verify: vi.fn(), tts: vi.fn(), intent: vi.fn(async () => ({kind: "explore", idea: ""}))},
  live: {on: false, plan: false},
}));
vi.mock("../lib/api", () => ({api: m.api}));
vi.mock("../lib/util", () => ({sameLabel: (a: string, b: string) => a === b, toPng: vi.fn(async () => "png")}));
vi.mock("../engine/narrator", () => ({narrate: vi.fn(), prepareVoice: vi.fn(() => null), stopSpeak: vi.fn()}));
vi.mock("../engine/stage", () => ({
  stageHooks: {}, clearLayers: vi.fn(), holdZoom: vi.fn(), holdZoomOut: vi.fn(), releaseZoom: vi.fn(), reveal: vi.fn(), revealOut: vi.fn(), swapPicture: vi.fn(),
}));
vi.mock("../live/liveController", () => ({
  askExperiments: vi.fn(), bringToLife: vi.fn(), goExperiment: vi.fn(), isLiveOn: vi.fn(() => m.live.on), stopLive: vi.fn(), whatIf: vi.fn(),
  hasPendingPlan: vi.fn(() => m.live.plan), buildPendingPlan: vi.fn(),
}));
vi.mock("./sessions", async () => {
  const {newEpoch} = await import("./guard"), {useStore} = await import("../store/store");
  const leaveChat = vi.fn(() => { newEpoch(); useStore.setState(s => ({busy: false, status: null, live: {...s.live, loading: false}})); });
  return {leaveChat, flushSave: vi.fn(async () => {}), beginSession: vi.fn(async () => { leaveChat(); useStore.setState({sessionId: "s-new"}); })};
});

import {clickPart, go, restart, send, startTopic, verify} from "./controller";
import {useStore} from "../store/store";
import {narrate, stopSpeak} from "../engine/narrator";
import {reveal, swapPicture} from "../engine/stage";
import {askExperiments, bringToLife, buildPendingPlan, goExperiment, stopLive, whatIf} from "../live/liveController";
import {beginSession, flushSave, leaveChat} from "./sessions";

const lvl = {title: "Lava", narration: "Hot rock.", picture_kind: "diagram", picture_prompt: "lava", zoom_targets: [], directions: [], wider: [], contains_label: ""};
const level = (p: Partial<LevelNode> = {}): LevelNode => ({id: "n1", parent: null, children: {}, via: "start", title: "Volcano", state: "done", svg: "<svg/>", ...p});
const flush = () => new Promise(r => setTimeout(r, 0));
function deferred<T>() { let ok!: (v: T) => void; const p = new Promise<T>(r => (ok = r)); return {p, ok}; }

function onTopic(nodes: LevelNode[] = [level({directions: [{title: "Magma", teaser: "below"}]})]) {
  useStore.setState({topic: "a volcano", sessionId: "s1", nodes: Object.fromEntries(nodes.map(n => [n.id, n])), order: nodes.map(n => n.id),
                     cur: nodes[nodes.length - 1].id, seq: nodes.length});
}

beforeEach(() => {
  vi.clearAllMocks(); m.live.on = false; m.live.plan = false;
  for (const f of Object.values(m.api)) f.mockReset();
  vi.mocked(reveal).mockReset();
  useStore.setState({topic: null, sessionId: null, nodes: {}, order: [], cur: null, messages: [], busy: false, toast: null, seq: 0,
                     live: {on: false, loading: false, playing: true, speed: 1, ui: null}});
});

describe("send() routing", () => {
  it("'stop' with LIVE off silences the narration and never starts LIVE", () => {
    onTopic();
    for (const t of ["stop", "Stop.", "stop!", "exit live"]) expect(send(t)).toBe(true);
    expect(stopSpeak).toHaveBeenCalledTimes(4);
    expect(bringToLife).not.toHaveBeenCalled();
    expect(stopLive).not.toHaveBeenCalled();
  });
  it("'stop' with LIVE on leaves LIVE", () => {
    onTopic(); m.live.on = true;
    send("stop");
    expect(stopLive).toHaveBeenCalledTimes(1);
    expect(bringToLife).not.toHaveBeenCalled();
    expect(whatIf).not.toHaveBeenCalled();
  });
  it("bring-to-life phrases go to bringToLife", () => {
    onTopic();
    for (const t of ["bring it to life", "simulate it", "animate this", "go live"]) send(t);
    expect(bringToLife).toHaveBeenCalledTimes(4);
    expect(goExperiment).not.toHaveBeenCalled();
  });
  it("'zoom in' shows the level's fixed directions without a request", () => {
    onTopic();
    send("zoom in");
    const last = useStore.getState().messages.at(-1)!;
    expect(last.t).toBe("options");
    expect(m.api.options).not.toHaveBeenCalled();
  });
  it("'zoom out' at the top asks for bigger pictures; inside the tree it goes back up", async () => {
    onTopic([level({wider: []})]);
    m.api.options.mockResolvedValue({options: [{title: "Earth", teaser: ""}]});
    send("zoom out"); await flush();
    expect(m.api.options).toHaveBeenCalledWith(expect.objectContaining({mode: "wider"}));
    expect(useStore.getState().messages.at(-1)).toMatchObject({t: "options", wider: true});
    vi.clearAllMocks();
    onTopic([level(), level({id: "n2", parent: "n1", title: "Magma"})]);
    send("back");
    expect(reveal).toHaveBeenCalledWith(expect.objectContaining({id: "n1"}), "out");
    expect(m.api.options).not.toHaveBeenCalled();
  });
  it("commands before a topic do not create a chat named after them", () => {
    for (const t of ["zoom in", "zoom out", "bring it to life", "Why is this important?", "back", "more"]) expect(send(t)).toBe(false);   // refused: the text stays
    expect(beginSession).not.toHaveBeenCalled();
    expect(useStore.getState().topic).toBeNull();
    expect(useStore.getState().messages).toEqual([]);
    expect(useStore.getState().toast?.text).toBe("Pick a topic first");
  });
  it("anything else before a topic starts one", async () => {
    m.api.level.mockReturnValue(new Promise(() => {}));
    send("the human eye"); await flush();
    expect(beginSession).toHaveBeenCalled();
    expect(useStore.getState().topic).toBe("the human eye");
    expect(m.api.level).toHaveBeenCalledWith(expect.objectContaining({topic: "the human eye", action: {type: "start", value: "the human eye"}}));
  });
  it("words Gemini reads as an experiment start the experiment, with the learner's own words", async () => {
    m.api.intent.mockResolvedValueOnce({kind: "experiment", idea: "a car moving through air"});
    send("how does air resistance slow a car"); await flush();
    expect(goExperiment).toHaveBeenCalledWith("a car moving through air", "how does air resistance slow a car");
    expect(m.api.level).not.toHaveBeenCalled();
  });
  it("if Gemini cannot sort the words, they are explored as before", async () => {
    m.api.intent.mockRejectedValueOnce(new Error("offline"));
    m.api.level.mockReturnValue(new Promise(() => {}));
    send("the human eye"); await flush();
    expect(m.api.level).toHaveBeenCalledWith(expect.objectContaining({action: {type: "start", value: "the human eye"}}));
  });
  it("the experiment prefix designs an experiment, even before a topic", () => {
    send("experiment: a pendulum");
    send("Lab — a ball rolling down a ramp");
    expect(goExperiment).toHaveBeenNthCalledWith(1, "a pendulum");
    expect(goExperiment).toHaveBeenNthCalledWith(2, "a ball rolling down a ramp");
    send("experiments");
    expect(askExperiments).toHaveBeenCalledTimes(1);
    expect(beginSession).not.toHaveBeenCalled();
  });
  it("while LIVE runs, a question changes the experiment", () => {
    onTopic(); m.live.on = true;
    send("what if gravity were weaker?");
    expect(whatIf).toHaveBeenCalledWith("what if gravity were weaker?");
    expect(m.api.level).not.toHaveBeenCalled();
  });
  it("a question makes a new level", () => {
    onTopic(); m.api.level.mockReturnValue(new Promise(() => {}));
    send("why does lava glow?");
    expect(m.api.level).toHaveBeenCalledWith(expect.objectContaining({action: {type: "question", value: "why does lava glow?"}}));
  });
  it("while a picture is drawing, a message is refused before it is shown (the composer keeps it)", () => {
    onTopic(); useStore.setState({busy: true});
    expect(send("why does lava glow?")).toBe(false);
    expect(send("zoom in")).toBe(false);
    expect(useStore.getState().messages).toEqual([]);
    expect(m.api.level).not.toHaveBeenCalled();
    expect(send("stop")).toBe(true);   // stop still works
  });
  it("while LIVE is loading, LIVE commands and experiments are refused before they are shown", () => {
    onTopic(); useStore.setState(s => ({live: {...s.live, loading: true}}));
    expect(send("bring it to life")).toBe(false);
    expect(send("experiment: a pendulum")).toBe(false);
    expect(useStore.getState().messages).toEqual([]);
    expect(bringToLife).not.toHaveBeenCalled();
  });
  it("'build it' / 'yes' builds the plan waiting for this level instead of making a level or a what-if", () => {
    onTopic(); m.live.plan = true;
    for (const t of ["build it", "Yes.", "go ahead"]) expect(send(t)).toBe(true);
    m.live.on = true; expect(send("ok")).toBe(true);
    expect(buildPendingPlan).toHaveBeenCalledTimes(4);
    expect(m.api.level).not.toHaveBeenCalled();
    expect(whatIf).not.toHaveBeenCalled();
  });
  it("without a waiting plan, 'yes' is an ordinary question", () => {
    onTopic(); m.api.level.mockReturnValue(new Promise(() => {}));
    send("yes");
    expect(buildPendingPlan).not.toHaveBeenCalled();
    expect(m.api.level).toHaveBeenCalledWith(expect.objectContaining({action: {type: "question", value: "yes"}}));
  });
  it("'build it' while LIVE is loading is refused before it is shown", () => {
    onTopic(); m.live.plan = true; useStore.setState(s => ({live: {...s.live, loading: true}}));
    expect(send("build it")).toBe(false);
    expect(buildPendingPlan).not.toHaveBeenCalled();
    expect(useStore.getState().messages).toEqual([]);
  });
});

describe("shared (read-only) view", () => {
  const sharedOn = () => useStore.setState({shared: {id: "w1", state: "ready", title: "Volcano", author: {verified: false, institution: null}}});
  it("nothing typed is sent and nothing is generated", async () => {
    onTopic(); sharedOn();
    try {
      for (const t of ["why is lava hot?", "experiment: melt rock", "experiments", "bring it to life", "build it", "zoom out", "stop"]) expect(send(t)).toBe(false);
      clickPart("Magma"); await flush();
      expect(m.api.level).not.toHaveBeenCalled();
      expect(m.api.options).not.toHaveBeenCalled();
      expect(goExperiment).not.toHaveBeenCalled();
      expect(askExperiments).not.toHaveBeenCalled();
      expect(bringToLife).not.toHaveBeenCalled();
      expect(buildPendingPlan).not.toHaveBeenCalled();
      expect(whatIf).not.toHaveBeenCalled();
      expect(useStore.getState().messages).toHaveLength(0);
    } finally { useStore.setState({shared: null}); }
  });
  it("a published child level is still reachable; the picture check never runs", async () => {
    vi.useFakeTimers();
    try {
      onTopic([level({children: {"part:magma": "n2"}}), level({id: "n2", parent: "n1", title: "Magma"})]);
      useStore.setState({cur: "n1"}); sharedOn();
      clickPart("Magma"); vi.advanceTimersByTime(800);
      expect(vi.mocked(reveal).mock.calls.map(c => c[0].id)).toEqual(["n2"]);
      await verify("n2");
      expect(m.api.verify).not.toHaveBeenCalled();
      expect(m.api.draw).not.toHaveBeenCalled();
    } finally { vi.useRealTimers(); useStore.setState({shared: null}); }
  });
});

describe("leaving a chat while its requests run", () => {
  it("a level that arrives after the chat was left writes nothing into the next chat", async () => {
    onTopic([level()]);
    const L = deferred<typeof lvl>(); m.api.level.mockReturnValue(L.p);
    go({type: "question", value: "why?"});
    expect(useStore.getState().busy).toBe(true);
    (leaveChat as () => void)();   // e.g. another chat opened: it already has its own n1/n2
    useStore.setState({sessionId: "s2", nodes: {n1: level({title: "Eye"})}, order: ["n1"], cur: "n1", messages: [], seq: 1});
    expect(useStore.getState().busy).toBe(false);
    L.ok(lvl); await flush();
    expect(useStore.getState().messages).toEqual([]);
    expect(Object.keys(useStore.getState().nodes)).toEqual(["n1"]);
    expect(m.api.draw).not.toHaveBeenCalled();
    expect(useStore.getState().busy).toBe(false);
  });
  it("a picture check that comes back after the switch does not touch the other chat's level", async () => {
    onTopic([level()]);
    const V = deferred<unknown>(); m.api.verify.mockReturnValue(V.p);
    verify("n1"); await flush();
    (leaveChat as () => void)();
    useStore.setState({sessionId: "s2", nodes: {n1: level({title: "Eye"})}, messages: []});
    V.ok({ok: false, severity: "major", score: 1, issues: ["wrong"], better_prompt: "simpler"}); await flush();
    expect(useStore.getState().nodes.n1.verify).toBeUndefined();
    expect(m.api.draw).not.toHaveBeenCalled();
    expect(swapPicture).not.toHaveBeenCalled();
  });
  it("an action started while restart() writes the old chat does not keep busy for good", async () => {
    onTopic([level()]);
    const F = deferred<void>(); vi.mocked(flushSave).mockReturnValueOnce(F.p);
    m.api.level.mockReturnValue(new Promise(() => {}));
    const r = restart();
    clickPart("Magma");   // a label click during the IndexedDB write: go() takes the old chat's guard
    expect(useStore.getState().busy).toBe(true);
    F.ok(); await r;
    expect(useStore.getState().busy).toBe(false);
    expect(useStore.getState().topic).toBeNull();
    await startTopic("the eye");
    expect(useStore.getState().topic).toBe("the eye");
    expect(useStore.getState().toast).toBeNull();   // not "Still drawing…"
  });
  it("the narration timer plays only if the learner is still on that level", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(reveal).mockImplementation(n => useStore.setState({cur: n.id}));   // what stageHooks.onShown does
      m.api.level.mockResolvedValue(lvl); m.api.draw.mockResolvedValue({svg: "<svg/>"}); m.api.verify.mockReturnValue(new Promise(() => {}));
      onTopic([level()]);
      go({type: "question", value: "why?"});
      await vi.advanceTimersByTimeAsync(10);
      expect(useStore.getState().cur).toBe("n2");
      await vi.advanceTimersByTimeAsync(500);
      expect(narrate).toHaveBeenCalledTimes(1);   // stayed: it plays
      go({type: "question", value: "and why?"});
      await vi.advanceTimersByTimeAsync(10);
      expect(useStore.getState().cur).toBe("n3");
      useStore.setState({cur: "n2"});   // Esc right after the picture appeared
      await vi.advanceTimersByTimeAsync(500);
      expect(narrate).toHaveBeenCalledTimes(1);   // the child's story does not play over the parent
    } finally { vi.useRealTimers(); }
  });
});

describe("verify() and LIVE", () => {
  const major = {ok: false, severity: "major", score: 1, issues: ["wrong"], better_prompt: "a simpler volcano"};
  it("a wrong picture is redrawn when nobody is using it", async () => {
    onTopic([level({alt_prompt: "volcano cross-section"})]);
    m.api.verify.mockResolvedValueOnce(major).mockResolvedValueOnce({ok: true, severity: "none", score: 9, issues: []});
    m.api.draw.mockResolvedValue({svg: "<svg id='new'/>"});
    await verify("n1");
    expect(useStore.getState().nodes.n1.svg).toBe("<svg id='new'/>");
    expect(swapPicture).toHaveBeenCalled();
  });
  it("once the learner pressed ⚡ during the redraw, the picture is kept", async () => {
    onTopic([level({alt_prompt: "volcano cross-section"})]);
    m.api.verify.mockResolvedValue(major);
    const D = deferred<{svg: string}>(); m.api.draw.mockReturnValue(D.p);
    const run = verify("n1"); await flush();
    expect(m.api.draw).toHaveBeenCalledTimes(1);
    useStore.setState(s => ({live: {...s.live, loading: true}}));   // proposing / building the explainer
    D.ok({svg: "<svg id='new'/>"}); await run;
    expect(useStore.getState().nodes.n1.svg).toBe("<svg/>");
    expect(swapPicture).not.toHaveBeenCalled();
  });
  it("a picture that already has a model or a plan is never replaced", async () => {
    onTopic([level({alt_prompt: "volcano cross-section", sim: {} as LevelNode["sim"]})]);
    m.api.verify.mockResolvedValue(major);
    await verify("n1");
    expect(m.api.draw).not.toHaveBeenCalled();
    expect(useStore.getState().nodes.n1.svg).toBe("<svg/>");
  });
});

describe("api timeouts and leaving", () => {
  const hang = () => vi.fn((_u: string, o: {signal: AbortSignal}) => new Promise((_ok, bad) => {
    o.signal.addEventListener("abort", () => bad(Object.assign(new Error("aborted"), {name: "AbortError"})));
  }));
  it("a request that hangs fails after its timeout with a clear message (160 s for draw, 130 s for one Gemini call)", async () => {
    const real = await vi.importActual<typeof import("../lib/api")>("../lib/api");
    vi.useFakeTimers(); vi.stubGlobal("fetch", hang());
    try {
      const lv = real.api.level({topic: "t", path: [], action: {type: "start", value: "t"}}).catch((e: Error) => e.message);
      const dr = real.api.draw({prompt: "p"}).catch((e: Error) => e.message);
      let drawDone = false; dr.then(() => (drawDone = true));
      await vi.advanceTimersByTimeAsync(130_001);
      expect(await lv).toBe(real.TOO_LONG);
      expect(drawDone).toBe(false);
      await vi.advanceTimersByTimeAsync(30_000);
      expect(await dr).toBe(real.TOO_LONG);
    } finally { vi.useRealTimers(); vi.unstubAllGlobals(); }
  });
  it("abortAll() drops running requests without an error reaching the caller", async () => {
    const real = await vi.importActual<typeof import("../lib/api")>("../lib/api");
    const f = hang(); vi.stubGlobal("fetch", f);
    try {
      let settled = false;
      real.api.options({topic: "t", path: []}).then(() => (settled = true), () => (settled = true));
      real.abortAll(); await flush(); await flush();
      expect(settled).toBe(false);
      expect((f.mock.calls[0][1] as {signal: AbortSignal}).signal.aborted).toBe(true);
      f.mockResolvedValueOnce(new Response(JSON.stringify({options: []}), {status: 200}) as never);
      expect(await real.api.options({topic: "t", path: []})).toEqual({options: []});   // later requests are not affected
    } finally { vi.unstubAllGlobals(); }
  });
});
