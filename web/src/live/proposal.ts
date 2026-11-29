/* ---------- editing a proposed explainer skeleton before it is built (pure, immutable) ---------- */
import type {Depth, ExplainerSkeleton, LevelNode, SkeletonItem, WhatIfResponse} from "../lib/types";

export type SkeletonList = "objects" | "processes" | "controls";

/** The skeleton without the item `id` in `list`. */
export function removeItem(sk: ExplainerSkeleton, list: SkeletonList, id: string): ExplainerSkeleton {
  return {...sk, [list]: sk[list].filter(x => x.id !== id)};
}

/** Remove an object and keep it out of the explainer: its label joins scope.excludes (once). */
export function leaveOut(sk: ExplainerSkeleton, objectId: string): ExplainerSkeleton {
  const obj = sk.objects.find(o => o.id === objectId);
  if (!obj) return sk;
  const excludes = sk.scope.excludes.some(x => x.toLowerCase() === obj.label.toLowerCase()) ? sk.scope.excludes : [...sk.scope.excludes, obj.label];
  return {...removeItem(sk, "objects", objectId), scope: {...sk.scope, excludes}};
}

/** An explainer needs at least one object and one process. */
export function canBuild(sk: ExplainerSkeleton): boolean {
  return sk.objects.length > 0 && sk.processes.length > 0;
}

const DEPTH_KEYS: Depth[] = ["basic", "moderate", "deep"];
const obj = (x: unknown): Record<string, unknown> => (x && typeof x === "object" && !Array.isArray(x) ? x as Record<string, unknown> : {});
const str = (x: unknown): string => (typeof x === "string" ? x : typeof x === "number" ? String(x) : "");
const strs = (x: unknown): string[] => (Array.isArray(x) ? x.filter(v => typeof v === "string" || typeof v === "number").map(String) : []);
function items(x: unknown): SkeletonItem[] {
  if (!Array.isArray(x)) return [];
  return x.filter(i => obj(i).id && typeof obj(i).id === "string").map(i => {
    const o = obj(i), it: SkeletonItem = {id: o.id as string, label: str(o.label) || (o.id as string)};
    for (const k of ["kind", "type", "widget"] as const) if (typeof o[k] === "string") it[k] = o[k] as string;
    return it;
  });
}

/** Any stored or received skeleton, made safe to render and edit: every list is a list of strings/items, every label a string.
 *  The server validates skeletons too, but sessions saved before that (or a future shape change) must not blank the app. */
export function normalizeSkeleton(raw: unknown): ExplainerSkeleton {
  const r = obj(raw), m = obj(r.meta), sc = obj(r.scope);
  const meta: ExplainerSkeleton["meta"] = {topic: str(m.topic), title: str(m.title), domain: str(m.domain), level: str(m.level)};
  if (typeof m.language === "string") meta.language = m.language;
  if (DEPTH_KEYS.includes(m.depth as Depth)) meta.depth = m.depth as Depth;
  return {
    meta, learning_goals: strs(r.learning_goals),
    scope: {includes: strs(sc.includes), excludes: strs(sc.excludes), simplifications: strs(sc.simplifications)},
    objects: items(r.objects), processes: items(r.processes), controls: items(r.controls),
  };
}

/* ---------- LIVE request guards (pure, so they can be tested without the DOM) ---------- */
/** The label of the LIVE panel button that asks for a new plan. */
export const REBUILD_LABEL = "Rebuild model";

/** Only a plain /api/simulate model binds to separate vector parts; an explainer runs on any picture
 *  (its particles fall back to the whole viewBox). */
export function needsVectorParts(n: Pick<LevelNode, "sim" | "explainer">): boolean {
  return !!n.sim && !n.explainer;
}

/** A what-if reply that sends the learner to “Rebuild model”: the question becomes the wish the next plan must include.
 *  New parts come back as needs_approval; new events on a locked model only as the server's Rebuild sentence in `say`. */
export function sendsToRebuild(r: Pick<WhatIfResponse, "say" | "needs_approval">, locked: boolean): boolean {
  return !!r.needs_approval?.length || (locked && typeof r.say === "string" && r.say.includes(REBUILD_LABEL));
}

type CompileNode = Pick<LevelNode, "title" | "narration" | "sim_brief" | "sim" | "drawn" | "picture_prompt">;
/** The /api/explainer/compile body: the experiment brief goes along, and rebuilding a level that already has a model
 *  bypasses the server cache (the learner asked for a new one). */
export function compileRequest(n: CompileNode, skeleton: ExplainerSkeleton,
                               x: {topic: string | null; parts: unknown; viewBox: string | null; png: string}) {
  return {topic: x.topic, title: n.title, narration: n.narration, brief: n.sim_brief || "", skeleton, parts: x.parts,
          viewBox: x.viewBox, png: x.png, key: n.drawn || n.picture_prompt, fresh: !!n.sim};
}

/** What a locked "what if…" says when it would need parts of the model the learner has not approved. The server appends
 *  this sentence to the what-if reply itself (deepzoom.api_whatif), so the client does not post it again; it stays here so
 *  the test can pin the button label both sides name. */
export function lockedNote(ids: string[]): string {
  return `This needs new parts of the model (${ids.join(", ")}). Choose “${REBUILD_LABEL}” and add them when you approve the new plan.`;
}
