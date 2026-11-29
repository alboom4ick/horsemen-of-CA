import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {useStore} from "../store/store";
import {chunks, indexAt, layout, narrate, pauseN, playN, stopSpeak} from "./narrator";

const words = (s: string) => s.split(" ").length;

describe("narrator chunks", () => {
  it("splits at sentence ends", () => {
    expect(chunks("The heart pumps blood.  It has four chambers! Why?")).toEqual(["The heart pumps blood.", "It has four chambers!", "Why?"]);
  });
  it("splits a long sentence at commas, keeping pieces up to 14 words", () => {
    const s = "Blood leaves the left ventricle through the aorta, branches into smaller arteries, reaches every capillary bed, and returns through the veins.";
    const c = chunks(s);
    expect(c.length).toBeGreaterThan(1);
    expect(c.join(" ")).toBe(s);
    c.forEach(x => expect(words(x)).toBeLessThanOrEqual(14));
  });
  it("cuts a long run without punctuation into pieces of at most 16 words", () => {
    const s = Array.from({length: 40}, (_, i) => "w" + i).join(" ") + ".";
    const c = chunks(s);
    expect(c.join(" ")).toBe(s);
    c.forEach(x => expect(words(x)).toBeLessThanOrEqual(16));
  });
});

describe("narrator layout", () => {
  const text = "Light enters through the cornea. The lens focuses it, bending the rays so that they meet on the retina at the back of the eye. Then the optic nerve carries the signal.";
  it("starts are offsets into parts.join(' ') (what the subtitles and the spoken highlight use)", () => {
    const {parts, starts, total} = layout(text), joined = parts.join(" ");
    parts.forEach((p, k) => expect(joined.slice(starts[k], starts[k] + p.length)).toBe(p));
    expect(total).toBe(joined.length + 1);
  });
  it("indexAt finds the chunk under a position", () => {
    const {parts, starts, total} = layout(text);
    expect(indexAt(starts, 0)).toBe(0);
    starts.forEach((s, k) => { expect(indexAt(starts, s)).toBe(k); if (s > 0) expect(indexAt(starts, s - 1)).toBe(k - 1); });
    expect(indexAt(starts, total + 50)).toBe(parts.length - 1);
  });
  it("an empty narration still has a usable total", () => {
    expect(layout("").total).toBeGreaterThanOrEqual(1);
  });
});

/* A voice blocked for lack of a tap (Safari autoplay, iOS speech) must come back on the next Play click. */
describe("narrator voice recovery", () => {
  class FakeUtterance {
    text: string; lang = ""; rate = 1;
    onboundary: ((e: unknown) => void) | null = null; onend: (() => void) | null = null; onerror: ((e: {error: string}) => void) | null = null;
    constructor(t: string) { this.text = t; }
  }
  let spoken: FakeUtterance[] = [], plays = 0, refuse = true, last: FakeAudio | null = null;
  class FakeAudio {
    readyState = 1; duration = 10; currentTime = 0; paused = true; playbackRate = 1; preservesPitch = true;
    onended: (() => void) | null = null; onerror: (() => void) | null = null; onloadedmetadata: (() => void) | null = null;
    constructor() { last = this; }
    play() { plays++; if (refuse) return Promise.reject(Object.assign(new Error("blocked"), {name: "NotAllowedError"})); this.paused = false; return Promise.resolve(); }
    pause() { this.paused = true; }
    removeAttribute() { /* none */ }
    load() { /* none */ }
  }
  const settle = () => new Promise(r => setTimeout(r, 0));
  beforeEach(() => {
    spoken = []; plays = 0; refuse = true; last = null;
    vi.stubGlobal("requestAnimationFrame", () => 1);
    vi.stubGlobal("cancelAnimationFrame", () => { /* none */ });
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    vi.stubGlobal("speechSynthesis", {speak: (u: FakeUtterance) => { spoken.push(u); }, cancel: () => { /* none */ }, speaking: false, pending: false});
    vi.stubGlobal("Audio", FakeAudio);
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:voice");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => { /* none */ });
  });
  afterEach(() => { stopSpeak(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("a browser voice refused without a tap reads silently, and Play tries the voice again inside the click", async () => {
    useStore.setState({voice: true, gradium: false});
    await narrate("The heart pumps blood. It has four chambers.");
    expect(spoken.map(u => u.text)).toEqual(["The heart pumps blood."]);
    spoken[0].onerror!({error: "not-allowed"});
    expect(useStore.getState().player.playing).toBe(true);   // the subtitles go on without sound
    pauseN(); playN();
    expect(spoken.map(u => u.text)).toEqual(["The heart pumps blood.", "The heart pumps blood."]);
  });

  it("Gradium audio refused by autoplay rules pauses and keeps the audio; Play plays that same audio", async () => {
    useStore.setState({voice: true, gradium: true});
    await narrate("The heart pumps blood.", Promise.resolve(new Blob(["wav"])));
    await settle();
    expect(plays).toBe(1);
    expect(useStore.getState().player.playing).toBe(false);
    expect(spoken).toEqual([]);   // not thrown away for the browser voice
    const a = last; refuse = false; playN();
    expect(plays).toBe(2);
    expect(last).toBe(a);
    expect(useStore.getState().player.playing).toBe(true);
  });

  it("Gradium audio that cannot be decoded still falls back to the browser voice", async () => {
    useStore.setState({voice: true, gradium: true});
    refuse = false;
    await narrate("The heart pumps blood.", Promise.resolve(new Blob(["not audio"])));
    last!.onerror!();
    expect(spoken.map(u => u.text)).toEqual(["The heart pumps blood."]);
  });
});
