/* ---------- publishing and sharing: the pure parts ----------
   A published wonderflow is the chat's SessionData, stored by the server (flows.py) under a 10-character id and
   opened by anyone at /w/<id>. The browser that published it keeps the publisher key (on the chat's SessionMeta) to
   update or unpublish it. A fork copies a shared wonderflow into a new local chat. No DOM or store access here. */
import type {Depth, ForkRef, PublishedFlow, PublishRequest, PublishResponse, Subject} from "../lib/types";
import {SUBJECTS} from "../lib/types";
import type {Published, SessionData} from "./sessions";

export const MAX_TITLE = 80;
const NODE_ID = /^[A-Za-z0-9_-]{1,32}$/;      // the server refuses anything else (flows.py NODE_ID)

/** "/w/<id>" (an optional trailing slash) -> id; any other path -> null. Same pattern as the server's SPA fallback. */
export function sharedPath(path: string): string | null {
  const m = /^\/w\/([A-Za-z0-9_-]{1,64})\/?$/.exec(path);
  return m ? m[1] : null;
}

export function shareLink(origin: string, url: string): string { return origin.replace(/\/$/, "") + url; }

/** The server sends times in seconds since epoch. */
export function secondsToMs(t: number | null | undefined): number | null {
  return typeof t === "number" && Number.isFinite(t) ? Math.round(t * 1000) : null;
}

export function cleanTitle(t: string): string { return t.replace(/\s+/g, " ").trim().slice(0, MAX_TITLE); }

/** A level's subject when it is one of the gallery's subjects, else "other". */
export function guessSubject(d: SessionData): Subject {
  for (const id of d.order) {
    const s = String(d.nodes[id]?.subject ?? "").toLowerCase().trim();
    if ((SUBJECTS as readonly string[]).includes(s)) return s as Subject;
    if (s === "math" || s === "mathematics") return "maths";
  }
  return "other";
}

/** Level ids the server would refuse with 400 "Bad level id in the wonderflow." (the app makes "n<seq>", so normally none). */
export function badLevelIds(d: SessionData): string[] {
  const bad = new Set<string>();
  const check = (x: unknown) => { if (typeof x !== "string" || !NODE_ID.test(x)) bad.add(String(x)); };
  for (const [k, n] of Object.entries(d.nodes)) {
    check(k); if (n.id !== k) check(n.id);
    if (n.parent !== null) check(n.parent);
    Object.values(n.children ?? {}).forEach(check);
  }
  d.order.forEach(check);
  if (d.cur !== null) check(d.cur);
  return [...bad];
}

/** Only the chat itself goes to the server; who made it, forks and keys are separate fields the server checks. */
function bareFlow(d: SessionData): SessionData {
  const {forkedFrom: _f, ...rest} = d as SessionData & {published?: unknown};
  delete (rest as {published?: unknown}).published;
  return rest;
}

export function publishPayload(o: {data: SessionData; title: string; subject: Subject; published?: Published | null;
                                   token?: string | null; forkedFrom?: ForkRef | null}): PublishRequest {
  const p: PublishRequest = {flow: bareFlow(o.data), meta: {title: cleanTitle(o.title), subject: o.subject}};
  if (o.published) { p.id = o.published.id; p.publisher_key = o.published.key; }
  if (o.token) p.educator_token = o.token;
  if (o.forkedFrom) p.forked_from = {id: o.forkedFrom.id};
  return p;
}

/** True when the dialog promised the badge (`expected`) but the server stored the wonderflow without it, e.g. the
 *  browser's educator token stopped working or the address was revoked. */
export function badgeDropped(expected: boolean, r: PublishResponse): boolean {
  return expected && !!r.author && !r.author.verified;
}

/** The "Forked from" label of a fork of `src`: the institution only when the source's author was verified. */
export function forkRef(src: PublishedFlow): ForkRef {
  const r: ForkRef = {id: src.id, title: src.meta.title};
  if (src.author?.verified && src.author.institution) r.institution = src.author.institution;
  return r;
}

/** A shared wonderflow as a new local chat: same levels, map and messages; a new id; never `published`. */
export function forkSession(flow: SessionData, newId: string, from: ForkRef, cur?: string | null): SessionData {
  const copy = structuredClone({nodes: flow.nodes, messages: flow.messages, order: flow.order});
  const nums = Object.keys(copy.nodes).map(k => /^n(\d+)$/.exec(k)).filter(Boolean).map(m => Number(m![1]));
  const seq = Math.max(Number(flow.seq) || 0, ...nums, 0);
  const at = cur && copy.nodes[cur] ? cur : flow.cur && copy.nodes[flow.cur] ? flow.cur : copy.order[copy.order.length - 1] ?? null;
  const depth: Depth = flow.depth === "basic" || flow.depth === "deep" ? flow.depth : "moderate";
  return {id: newId, topic: flow.topic, nodes: copy.nodes, order: copy.order, cur: at, seq, messages: copy.messages, depth, forkedFrom: {...from}};
}

/** "/verified" (an optional trailing slash): the gallery of verified wonderflows. */
export function isVerifiedPath(path: string): boolean { return /^\/verified\/?$/.test(path); }

/** Query string for GET /api/flows: empty values are left out, the rest encoded. "" when nothing is set. */
export function galleryQuery(p: {subject?: string; depth?: string; cursor?: string}): string {
  const parts = (["subject", "depth", "cursor"] as const).filter(k => p[k]).map(k => k + "=" + encodeURIComponent(p[k]!));
  return parts.length ? "?" + parts.join("&") : "";
}
