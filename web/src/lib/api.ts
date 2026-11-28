// Typed client for the Python API (deepzoom.py). Every call is a JSON POST; errors carry the server's message.
import type {
  Action, Direction, DrawResponse, ExperimentOption, LevelResponse, SimSpec, Verify, WhatIfResponse,
} from "./types";

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({error: r.statusText}));
  if (!r.ok) throw new Error((d && d.error) || "HTTP " + r.status);
  return d as T;
}

export const api = {
  config: () => fetch("/api/config").then(r => r.json() as Promise<{gradium: boolean; model: string}>),
  level: (b: {topic: string; path: string[]; action: Action; current?: string}) => post<LevelResponse>("/api/level", b),
  options: (b: {topic: string; path: string[]; mode?: "wider"}) => post<{options: Direction[]}>("/api/options", b),
  draw: (b: {prompt: string; title?: string; subject?: string; kind?: string}) => post<DrawResponse>("/api/draw", b),
  verify: (b: {png: string; topic: string; title: string; prompt: string; narration?: string; replacement?: boolean}) =>
    post<Verify>("/api/verify", b),
  simulate: (b: Record<string, unknown>) => post<SimSpec>("/api/simulate", b),
  whatif: (b: Record<string, unknown>) => post<WhatIfResponse>("/api/whatif", b),
  experiment: (b: {topic: string; path: string[]; idea: string}) => post<LevelResponse>("/api/experiment", b),
  experiments: (b: {topic: string; path: string[]}) => post<{options: ExperimentOption[]}>("/api/experiments", b),
  tts: (text: string) =>
    fetch("/api/tts", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text})})
      .then(r => (r.ok ? r.blob() : null)).catch(() => null),
};
