// Typed client for the Python API (deepzoom.py). Every call is a JSON POST; errors carry the server's message.
import type {
  Action, Depth, Direction, DrawResponse, ExperimentOption, ExplainerSkeleton, ExplainerSpec, LevelResponse, SimSpec, Verify,
  WhatIfResponse,
} from "./types";

// A hung upstream call must not hold `busy` (which blocks every other action) for many minutes. Just above the server's
// own worst case: one Gemini call is up to ~120 s, /api/draw has a ~150 s deadline, and propose/compile/what-if/simulate
// may make a second (repair) Gemini call. AbortController + setTimeout, so older Safari works too.
export const TOO_LONG = "This took too long — please try again.";
const REPAIR = ["/api/explainer/propose", "/api/explainer/compile", "/api/whatif", "/api/simulate"];
const timeoutFor = (path: string) => (REPAIR.includes(path) ? 250_000 : path === "/api/draw" ? 160_000 : 130_000);
let leaving = new AbortController();

/** The learner left the chat on screen: drop every request still running. Its caller is abandoned (the promise never
    settles), so nothing it would write lands in the next chat; leaveChat() releases busy/status/live.loading itself. */
export function abortAll() { leaving.abort(); leaving = new AbortController(); }

async function post<T>(path: string, body: unknown): Promise<T> {
  const left = leaving.signal, ac = new AbortController(), drop = () => ac.abort();
  let late = false;
  const timer = setTimeout(() => { late = true; ac.abort(); }, timeoutFor(path));
  left.addEventListener("abort", drop);
  try {
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body), signal: ac.signal});
    const d = await r.json().catch(() => ({error: r.statusText}));
    if (ac.signal.aborted) throw new Error("aborted");   // aborted while reading the body (the json catch above hides it)
    if (!r.ok) throw new Error((d && d.error) || "HTTP " + r.status);
    return d as T;
  } catch (e) {
    if (left.aborted) return new Promise<T>(() => {});
    if (late) throw new Error(TOO_LONG);
    throw e;
  } finally { clearTimeout(timer); left.removeEventListener("abort", drop); }
}

export const api = {
  config: () => fetch("/api/config").then(r => r.json() as Promise<{gradium: boolean; stt?: boolean; tavily?: boolean; model: string}>),
  level: (b: {topic: string; path: string[]; action: Action; current?: string; depth?: Depth; lens?: string;
              context?: {title?: string; subject?: string; kind?: string; narration?: string; experiment?: boolean}}) =>
    post<LevelResponse>("/api/level", b),
  options: (b: {topic: string; path: string[]; mode?: "wider"; lens?: string}) => post<{options: Direction[]}>("/api/options", b),
  draw: (b: {prompt: string; title?: string; subject?: string; kind?: string}) => post<DrawResponse>("/api/draw", b),
  verify: (b: {png: string; topic: string; title: string; prompt: string; narration?: string; replacement?: boolean; lens?: string}) =>
    post<Verify>("/api/verify", b),
  simulate: (b: Record<string, unknown>) => post<SimSpec>("/api/simulate", b),
  whatif: (b: Record<string, unknown>) => post<WhatIfResponse>("/api/whatif", b),
  /** Explore or experiment? Gemini reads the learner's own words. */
  intent: (text: string) => post<{kind: "explore" | "experiment"; idea: string}>("/api/intent", {text}),
  experiment: (b: {topic: string; path: string[]; idea: string; depth?: Depth; lens?: string}) => post<LevelResponse>("/api/experiment", b),
  experiments: (b: {topic: string; path: string[]; lens?: string}) => post<{options: ExperimentOption[]}>("/api/experiments", b),
  explainerPropose: (b: Record<string, unknown>) => post<{skeleton: ExplainerSkeleton}>("/api/explainer/propose", b),
  explainerCompile: (b: Record<string, unknown>) => post<{explainer: ExplainerSpec; sim: SimSpec}>("/api/explainer/compile", b),
  /** Gradium speech recognition: a WAV of one spoken question -> text. `words` are boosted (the picture's labels). */
  stt: async (audio: Blob, words: string[]) => {
    const ac = new AbortController(), timer = setTimeout(() => ac.abort(), timeoutFor("/api/stt"));
    try {
      const r = await fetch("/api/stt?kw=" + encodeURIComponent(words.join(",")), {method: "POST", headers: {"Content-Type": "audio/wav"}, body: audio, signal: ac.signal});
      const d = await r.json().catch(() => ({error: r.statusText}));
      if (!r.ok) throw new Error((d && d.error) || "HTTP " + r.status);
      return (d as {text: string}).text;
    } catch (e) { throw ac.signal.aborted ? new Error(TOO_LONG) : e; }
    finally { clearTimeout(timer); }
  },
  tts: (text: string) => {
    const ac = new AbortController(), timer = setTimeout(() => ac.abort(), timeoutFor("/api/tts"));
    return fetch("/api/tts", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text}), signal: ac.signal})
      .then(r => (r.ok ? r.blob() : null)).catch(() => null).finally(() => clearTimeout(timer));
  },
};
