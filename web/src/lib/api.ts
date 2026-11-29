// Typed client for the Python API (deepzoom.py). Every call is a JSON POST; errors carry the server's message.
import type {
  Action, Depth, Direction, DrawResponse, ExperimentOption, ExplainerSkeleton, ExplainerSpec, LevelResponse, SimSpec, Verify,
  WhatIfResponse,
} from "./types";
import type {Educator} from "./educator";

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({error: r.statusText}));
  if (!r.ok) throw new Error((d && d.error) || "HTTP " + r.status);
  return d as T;
}

export const api = {
  config: () => fetch("/api/config").then(r => r.json() as Promise<{gradium: boolean; stt?: boolean; tavily?: boolean; model: string}>),
  level: (b: {topic: string; path: string[]; action: Action; current?: string; depth?: Depth}) => post<LevelResponse>("/api/level", b),
  options: (b: {topic: string; path: string[]; mode?: "wider"}) => post<{options: Direction[]}>("/api/options", b),
  draw: (b: {prompt: string; title?: string; subject?: string; kind?: string}) => post<DrawResponse>("/api/draw", b),
  verify: (b: {png: string; topic: string; title: string; prompt: string; narration?: string; replacement?: boolean}) =>
    post<Verify>("/api/verify", b),
  simulate: (b: Record<string, unknown>) => post<SimSpec>("/api/simulate", b),
  whatif: (b: Record<string, unknown>) => post<WhatIfResponse>("/api/whatif", b),
  experiment: (b: {topic: string; path: string[]; idea: string; depth?: Depth}) => post<LevelResponse>("/api/experiment", b),
  experiments: (b: {topic: string; path: string[]}) => post<{options: ExperimentOption[]}>("/api/experiments", b),
  explainerPropose: (b: Record<string, unknown>) => post<{skeleton: ExplainerSkeleton}>("/api/explainer/propose", b),
  explainerCompile: (b: Record<string, unknown>) => post<{explainer: ExplainerSpec; sim: SimSpec}>("/api/explainer/compile", b),
  educatorStart: (email: string) =>
    post<{request: string; kind: "academic" | "review"; institution: string | null}>("/api/educator/start", {email}),
  educatorCheck: (request: string, code: string) =>
    post<Educator & {token: string}>("/api/educator/check", {request, code}),
  /** null when the server does not know this token (forget it); throws when the server can't be asked (keep it). */
  educatorMe: async (token: string): Promise<Educator | null> => {
    const r = await fetch("/api/educator/me", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token})});
    if (r.status === 404) return null;
    if (!r.ok) throw new Error("HTTP " + r.status);
    return (await r.json()) as Educator;
  },
  /** Gradium speech recognition: a WAV of one spoken question -> text. `words` are boosted (the picture's labels). */
  stt: async (audio: Blob, words: string[]) => {
    const r = await fetch("/api/stt?kw=" + encodeURIComponent(words.join(",")), {method: "POST", headers: {"Content-Type": "audio/wav"}, body: audio});
    const d = await r.json().catch(() => ({error: r.statusText}));
    if (!r.ok) throw new Error((d && d.error) || "HTTP " + r.status);
    return (d as {text: string}).text;
  },
  tts: (text: string) =>
    fetch("/api/tts", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text})})
      .then(r => (r.ok ? r.blob() : null)).catch(() => null),
};
