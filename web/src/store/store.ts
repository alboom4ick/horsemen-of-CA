// Global app state (zustand). React components read it with useStore(selector);
// the controller and engines read/write it with useStore.getState() / setState().
import {create} from "zustand";
import type {Author, Depth, Direction, ExperimentOption, ExplainerSkeleton, ForkRef, LevelNode, PublishedFlow} from "../lib/types";
import type {SessionMeta} from "../app/sessions";
import type {Educator} from "../lib/educator";

export type Msg =
  | {id: number; t: "user" | "note" | "err" | "whatif"; text: string}
  | {id: number; t: "typing"}
  | {id: number; t: "level"; nodeId: string}
  | {id: number; t: "options"; nodeId: string; items: Direction[]; wider?: boolean}
  | {id: number; t: "experiments"; items: ExperimentOption[]}
  | {id: number; t: "proposal"; nodeId: string; skeleton: ExplainerSkeleton; built?: boolean; superseded?: boolean; want?: string};
type NewMsg = Msg extends infer M ? (M extends {id: number} ? Omit<M, "id"> : never) : never;

export interface LiveParamUi { id: string; label: string; unit?: string; min: number; max: number; value: number; widget?: "slider" | "toggle" | "select" | "stepper"; options?: string[]; }
export interface LiveUi {
  title: string;
  explain: string;
  params: LiveParamUi[];
  readouts: {id: string; label: string}[];
  challenge: {goal: string; solved: boolean; solvedIn: number} | null;
  whatIf: string[];
  plots: number;
  tip: string;
  presets: {label: string; set: Record<string, number>}[];
  particles: {label: string; color: string}[];   // legend: one row per swarm, its live count is written by the engine
}

/** A published wonderflow opened at /w/<id>: shown exactly like the author's, but read-only until it is forked. */
export interface SharedView {
  id: string;
  state: "loading" | "ready" | "missing" | "error";
  title: string;
  author: Author;
  forkedFrom?: ForkRef;
  updated?: number;             // seconds since epoch (server time)
  flow?: PublishedFlow;
}

export interface AppState {
  topic: string | null;
  nodes: Record<string, LevelNode>;
  order: string[];
  cur: string | null;
  busy: boolean;
  seq: number;
  started: boolean;             // the start screen is gone
  voice: boolean;
  gradium: boolean;
  tavily: boolean;
  stt: boolean;
  model: string;
  depth: Depth;                 // how much detail new levels and explainers get (saved with the chat)
  educator: Educator | null;    // this browser's educator verification, as the server reports it
  verifyOpen: boolean;          // the "Verify as educator" dialog
  journeyOpen: boolean;
  messages: Msg[];
  status: {text: string; t0: number; owner?: string} | null;   // owner: a level whose background work it describes
  toast: {text: string; n: number} | null;
  hint: string | null;          // hover hint over the picture ("Zoom into …")
  sub: {text: string; n: number} | null;   // current subtitle
  player: {visible: boolean; playing: boolean; ended: boolean; rate: number; ticks: number[]};
  live: {on: boolean; loading: boolean; playing: boolean; speed: number; ui: LiveUi | null};
  sessionId: string | null;     // the chat on screen (null until a topic or experiment starts)
  sessions: SessionMeta[];      // chat history, newest first
  historyOpen: boolean;
  shared: SharedView | null;    // read-only mode: a published wonderflow is on screen
  forkedFrom: ForkRef | null;   // the chat on screen is a fork of this published wonderflow
  publishOpen: boolean;         // the Publish dialog
  introOpen: boolean;           // the first-visit story window (what, who, how)
}

let msgSeq = 0;

export const useStore = create<AppState>(() => ({
  topic: null, nodes: {}, order: [], cur: null, busy: false, seq: 0, started: false,
  voice: true, gradium: false, tavily: false, stt: false, model: "", depth: "moderate", journeyOpen: false,
  educator: null, verifyOpen: false,
  messages: [], status: null, toast: null, hint: null, sub: null,
  player: {visible: false, playing: false, ended: false, rate: 1, ticks: []},
  live: {on: false, loading: false, playing: true, speed: 1, ui: null},
  sessionId: null, sessions: [], historyOpen: false, introOpen: false,
  shared: null, forkedFrom: null, publishOpen: false,
}));

const set = useStore.setState, get = useStore.getState;

/* ---------- chat ---------- */
export function addMsg(m: NewMsg): number {
  const id = ++msgSeq;
  set(s => ({messages: [...s.messages, {...m, id} as Msg]}));
  return id;
}
export function replaceMsg(id: number, m: NewMsg) {
  set(s => ({messages: s.messages.map(x => (x.id === id ? ({...m, id} as Msg) : x))}));
}
/** After loading a saved chat, new message ids must not collide with the loaded ones. */
export function syncMsgSeq(messages: Msg[]) { msgSeq = Math.max(msgSeq, ...messages.map(m => m.id), 0); }
export function removeMsg(id: number) { set(s => ({messages: s.messages.filter(x => x.id !== id)})); }
export const msgUser = (text: string) => addMsg({t: "user", text});
export const msgNote = (text: string) => addMsg({t: "note", text});
export const msgErr = (text: string) => addMsg({t: "err", text});
export const msgTyping = () => addMsg({t: "typing"});

/* ---------- nodes ---------- */
export function node(id: string | null | undefined): LevelNode | null { return id ? get().nodes[id] ?? null : null; }
export function patchNode(id: string, patch: Partial<LevelNode>) {
  set(s => (s.nodes[id] ? {nodes: {...s.nodes, [id]: {...s.nodes[id], ...patch}}} : {}));
}
export function addNode(n: LevelNode) { set(s => ({nodes: {...s.nodes, [n.id]: n}, order: [...s.order, n.id]})); }
export function removeNode(id: string) {
  set(s => { const nodes = {...s.nodes}; delete nodes[id]; return {nodes, order: s.order.filter(x => x !== id)}; });
}
export function setChild(parentId: string, key: string, childId: string | null) {
  const p = node(parentId); if (!p) return;
  const children = {...p.children};
  if (childId) children[key] = childId; else delete children[key];
  patchNode(parentId, {children});
}
export function nextId(): string { const seq = get().seq + 1; set({seq}); return "n" + seq; }

export function chain(n: LevelNode | null): LevelNode[] {
  const nodes = get().nodes, c: LevelNode[] = [];
  let x = n; let guard = 0;
  while (x && guard++ < 200) { c.unshift(x); x = x.parent ? nodes[x.parent] ?? null : null; }
  return c;
}
export function titles(n: LevelNode | null): string[] { return chain(n).map(x => x.title); }
/** The journey's lens (the field and point of view its first level set): every request carries it, so a label like "String"
    on a pendulum means the pendulum's string, never a rope, a cable or yarn. */
export function lensOf(n: LevelNode | null): string | undefined {
  const root = chain(n)[0]; if (!root) return undefined;
  return root.lens || [root.subject || root.title, get().topic].filter(Boolean).join(" — ") || undefined;
}
export function isAncestor(a: string, b: string | null): boolean {
  const nodes = get().nodes; let n = b ? nodes[b] : null; let guard = 0;
  while (n && guard++ < 200) { if (n.id === a) return true; n = n.parent ? nodes[n.parent] : null; }
  return false;
}

/** The next level and the next proposal use this depth; nothing already built changes. */
export function setDepth(depth: Depth) { set({depth}); }

/* ---------- read-only (shared) view ---------- */
export const READ_ONLY = "This is a shared wonderflow — fork it to keep exploring";
export function readOnly(): boolean { return !!get().shared; }
/** True (and a toast) when nothing new may be generated because a shared wonderflow is on screen. */
export function blockedReadOnly(): boolean { if (!get().shared) return false; toast(READ_ONLY); return true; }

/* ---------- small UI bits ---------- */
let toastN = 0;
export function toast(text: string) { set({toast: {text, n: ++toastN}}); }
/** The status pill. With `owner`, it is about that level's background work (a picture being redrawn) and shows only while
    that level is on screen. */
export function status(text: string | null, owner?: string) { set({status: text ? {text, t0: Date.now(), owner} : null}); }
export function hint(text: string | null) { if (get().hint !== text) set({hint: text}); }
