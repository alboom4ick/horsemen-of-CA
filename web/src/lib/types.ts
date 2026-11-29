// Shared types for Deep Zoom. The server (deepzoom.py) is the source of truth for API shapes.

export type PictureKind = "drawing" | "diagram" | "chart" | "map";
export type Via = "start" | "part" | "option" | "question" | "out" | "experiment" | "wider";

export interface Direction {
  title: string;
  teaser?: string;
  kind?: PictureKind;
}

export interface Verify {
  ok: boolean;
  issues: string[];
  severity?: "minor" | "major" | string;
  score?: number;
  better_prompt?: string;
}
export type VerifyState = Verify | "pending" | null | undefined;

/** One level of the journey: a picture plus its story. */
export interface LevelNode {
  id: string;
  parent: string | null;
  children: Record<string, string>; // action key -> child id
  via: Via;
  viaText?: string;
  edgeVia?: Via;
  title: string;
  state: "planning" | "drawing" | "done";
  // from /api/level
  narration?: string;
  picture_kind?: PictureKind;
  picture_prompt?: string;
  zoom_targets?: string[];
  directions?: Direction[];
  wider?: Direction[];
  contains_label?: string;
  subject?: string;
  lens?: string;   // the field and point of view of the whole journey, set by its first level
  sim_brief?: string;
  sources?: Source[];
  // from /api/draw
  svg?: string;
  drawn?: string;
  engine?: string;
  alt_prompt?: string;
  // checks and simulation
  verify?: VerifyState;
  retried?: boolean;
  sim?: SimSpec | null;
  // explainer pipeline
  skeleton?: ExplainerSkeleton | null;
  explainer?: ExplainerSpec | null;
  want?: string;                 // a locked "what if…" that needs new parts: sent with the next proposal, cleared after a build
  // zoom-out bookkeeping: the label of the child we came from
  childLabel?: string;
  childId?: string;
}

export interface Action {
  type: "start" | "part" | "option" | "question" | "wider";
  value: string;
}

export interface LevelResponse {
  title: string;
  narration: string;
  picture_kind: PictureKind;
  picture_prompt: string;
  zoom_targets: string[];
  directions: Direction[];
  wider: Direction[];
  contains_label: string;
  subject?: string;
  lens?: string;   // the field and point of view of the whole journey, set by its first level
  sim_brief?: string;
  sources?: Source[];
}

/** A web page (found by Tavily) that the level's narration is based on. */
export interface Source { title: string; url: string; }

export interface DrawResponse {
  svg: string;
  cached?: boolean;
  seconds?: number;
  prompt_used?: string;
  engine?: string;
  alt_prompt?: string;
}

export interface ExperimentOption {
  title: string;
  teaser: string;
  idea: string;
}

/* ---------- LIVE: the simulation spec Gemini returns (validated on the server) ---------- */
export type Widget = "slider" | "toggle" | "select" | "stepper";
export interface SimParam { id: string; label: string; unit?: string; value: number; min: number; max: number; widget?: Widget; options?: string[]; }
export interface SimParticles { part: string | null; count_from: string; color: string; motion: "random_walk" | "drift" | "still"; max: number; label?: string; }
export interface SimState { id: string; label?: string; unit?: string; init: number; }
export interface SimDerived { id: string; label?: string; unit?: string; expr: string; }
export interface SimBinding {
  part: string;
  attr: string;
  expr: string;
  origin?: string | [number, number];
  increase_moves?: string;
  range?: [number, number];
  colors?: string[];
}
export interface SimSpec {
  title?: string;
  explain?: string;
  time_scale?: number;
  params: SimParam[];
  state: SimState[];
  derived?: SimDerived[];
  equations: Record<string, string>;
  events?: { when: string; set?: Record<string, string>; say?: string }[];
  bindings?: SimBinding[];
  attach?: { part: string; to: string; mode?: "rigid" | "pin" }[];
  vectors?: { label: string; at: string | [number, number]; dx: string; dy: string; color: string }[];
  trails?: { part: string; color: string }[];
  flows?: { along: string; speed: string; count: number; color: string }[];
  plots?: { title: string; x?: string; y?: string; series?: string[] }[];
  readouts?: string[];
  challenge?: { goal: string; check: string } | null;
  what_if?: string[];
  drawn?: Record<string, number>;
  presets?: {label: string; set: Record<string, number>}[];
  particles?: SimParticles[];
}

export interface WhatIfResponse {
  say: string;
  spec: SimSpec;
  restart?: boolean;
  state?: Record<string, number>;
  needs_approval?: string[];    // locked what-if: ids the approved explainer does not have
  applied?: boolean;            // false: Gemini's change was rejected, and `say` says so honestly
}

export type Depth = "basic" | "moderate" | "deep";
export interface SkeletonItem { id: string; label: string; kind?: string; type?: string; widget?: string; }
export interface ExplainerSkeleton {
  meta: {topic: string; title: string; domain: string; level: string; language?: string; depth?: Depth};
  learning_goals: string[];
  scope: {includes: string[]; excludes: string[]; simplifications: string[]};
  objects: SkeletonItem[]; processes: SkeletonItem[]; controls: SkeletonItem[];
}
export type ExplainerSpec = ExplainerSkeleton & Record<string, unknown>;

/* ---------- published wonderflows (flows.py) ---------- */
export const SUBJECTS = ["biology", "chemistry", "physics", "earth", "maths", "other"] as const;
export type Subject = typeof SUBJECTS[number];
/** Where a forked chat came from. `institution` only when the source's author was a verified educator. */
export interface ForkRef { id: string; title: string; institution?: string; }
export interface Author { verified: boolean; institution: string | null; }
export interface PublishedMeta { title: string; subject: Subject; depth: Depth; levels: number; kind: "original" | "fork"; }
/** GET /api/flows/<id>. `flow` is the author's SessionData (pictures inline). Times are seconds since epoch. */
export interface PublishedFlow {
  id: string;
  meta: PublishedMeta;
  flow: import("../app/sessions").SessionData;
  author: Author;
  forked_from?: ForkRef;
  created: number;
  updated: number;
}
export interface PublishRequest {
  flow: import("../app/sessions").SessionData;
  meta: {title: string; subject: Subject};
  id?: string;
  publisher_key?: string;
  educator_token?: string;
  forked_from?: {id: string};
}
export interface PublishResponse {
  id: string; url: string; publisher_key?: string; updated?: boolean;
  author?: {verified: boolean; institution: string | null};   // what the server stored (it alone decides the badge)
}
export interface GalleryCard {
  id: string; title: string; subject: Subject; depth: Depth; institution: string | null; levels: number;
  cover: string | null; published: number;   // seconds since epoch
}
export interface GalleryPage { items: GalleryCard[]; next: string | null; }
