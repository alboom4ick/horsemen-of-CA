/* ---------- editing a proposed explainer skeleton before it is built (pure, immutable) ---------- */
import type {ExplainerSkeleton} from "../lib/types";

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
