/* ---------- chat history ----------
   Every journey (a topic or an experiment) is one chat: its levels with pictures, the journey map and the messages.
   The chat on screen is saved automatically; switching chats keeps everything. Stored in IndexedDB (lib/db.ts). */
import {abortAll, api} from "../lib/api";
import {db} from "../lib/db";
import type {Depth, ForkRef, LevelNode, Subject} from "../lib/types";
import {stopSpeak} from "../engine/narrator";
import {clearLayers, reveal} from "../engine/stage";
import {stopLive} from "../live/liveController";
import {msgNote, syncMsgSeq, toast, useStore, type Msg} from "../store/store";
import type {PublishedFlow} from "../lib/types";
import {forkRef, forkSession} from "./publish";
import {newEpoch} from "./guard";

export type SessionKind = "explore" | "experiment";
/** A chat this browser published: its wonderflow id, relative link and the publisher key (to update or unpublish it). */
export interface Published { id: string; url: string; key: string; title?: string; subject?: Subject; }
export interface SessionMeta {
  id: string; title: string; kind: SessionKind; createdAt: number; updatedAt: number; levels: number;
  published?: Published;
  forkedFrom?: ForkRef;
}
export interface SessionData {
  id: string; topic: string; nodes: Record<string, LevelNode>; order: string[]; cur: string | null; seq: number; messages: Msg[];
  depth?: Depth;                // missing in chats saved before depth existed: "moderate"
  forkedFrom?: ForkRef;         // this chat is a fork of a published wonderflow
}

const get = useStore.getState, set = useStore.setState;
let saveTimer = 0, createdAt = 0;
let dirty = false;    // the chat on screen changed since it was last saved (opening or leaving a chat is not a change)
let warned = false;   // "could not be saved" is said once per page load

/** The learner leaves the chat on screen: its requests are dropped and late answers ignored (guard.ts), and what they held
    (busy, the status pill, LIVE loading) is released, so New topic / switching / deleting always works. */
export function leaveChat() {
  newEpoch(); abortAll();
  set(s => ({busy: false, status: null, live: {...s.live, loading: false}}));
}

/** Called when a new topic or experiment starts: the old chat is already saved, this one gets a fresh id. */
export async function beginSession() {
  leaveChat();
  await flushSave();
  leaveChat();   // again: an action started during that write took the old chat's guard and would otherwise keep `busy` forever
  createdAt = Date.now();
  set({sessionId: newSessionId(), forkedFrom: null});
}
function newSessionId() { return "s" + createdAt.toString(36) + Math.random().toString(36).slice(2, 6); }

function kindOf(s: ReturnType<typeof get>): SessionKind {
  // a chat that ever ran a simulation is an experiment, whichever way it started
  return s.order.some(id => s.nodes[id]?.via === "experiment" || !!s.nodes[id]?.sim) ? "experiment" : "explore";
}

/** Only finished levels are stored; a level still being drawn is dropped (it can be asked for again). */
export function snapshot(): {data: SessionData; meta: SessionMeta} | null {
  const s = get();
  if (!s.sessionId || !s.topic) return null;
  const done = s.order.filter(id => s.nodes[id]?.state === "done");
  if (!done.length) return null;
  const keep = new Set(done), nodes: Record<string, LevelNode> = {};
  for (const id of done) {
    const n = s.nodes[id];
    const children = Object.fromEntries(Object.entries(n.children).filter(([, c]) => keep.has(c)));
    nodes[id] = {...n, children, parent: n.parent && keep.has(n.parent) ? n.parent : null, verify: n.verify === "pending" ? null : n.verify};
  }
  const messages = s.messages.filter(m => m.t !== "typing" && (!("nodeId" in m) || keep.has(m.nodeId)));
  const data: SessionData = {id: s.sessionId, topic: s.topic, nodes, order: done, cur: s.cur && keep.has(s.cur) ? s.cur : done[done.length - 1], seq: s.seq, messages, depth: s.depth};
  const meta: SessionMeta = {id: s.sessionId, title: s.topic, kind: kindOf(s), createdAt: createdAt || Date.now(), updatedAt: Date.now(), levels: done.length};
  const old = s.sessions.find(x => x.id === s.sessionId);
  if (old) { meta.createdAt = old.createdAt; if (old.published) meta.published = old.published; }
  if (s.forkedFrom) { data.forkedFrom = s.forkedFrom; meta.forkedFrom = s.forkedFrom; }
  return {data, meta};
}

export async function flushSave() {
  clearTimeout(saveTimer); saveTimer = 0;
  if (!dirty) return;   // unchanged: re-saving would only bump updatedAt and reorder History
  const snap = snapshot(); if (!snap) return;
  dirty = false;
  try {
    await db.put(snap.data, snap.meta);
    set(s => ({sessions: [snap.meta, ...s.sessions.filter(x => x.id !== snap.meta.id)]}));
  } catch {   // storage full, private mode or the connection lost: say so once, try again on the next change
    if (get().sessionId === snap.meta.id) dirty = true;
    if (!warned) { warned = true; toast("Chat history could not be saved in this browser"); }
  }
}

/** Autosave: a short while after the journey or the chat changes. */
export function startAutosave() {
  return useStore.subscribe((s, p) => {
    if (!s.sessionId || !s.topic) return;
    if (s.nodes === p.nodes && s.messages === p.messages && s.cur === p.cur && s.depth === p.depth) return;
    dirty = true;
    clearTimeout(saveTimer); saveTimer = window.setTimeout(flushSave, 900);
  });
}

export async function loadHistory() {
  try { set({sessions: await db.listMeta()}); } catch { /* no IndexedDB */ }
}

/** Open a saved chat: the journey, the map and the messages come back, the picture flies in. */
export async function openSession(id: string) {
  if (get().sessionId === id) { set({historyOpen: false}); return; }
  let data: SessionData | undefined;
  try { data = await db.get(id); } catch { /* ignore */ }
  if (!data) { toast("This chat could not be opened"); return; }
  if (get().sessionId === id) { set({historyOpen: false}); return; }
  leaveChat();   // a picture still being drawn here is dropped instead of blocking the switch
  await flushSave();
  leaveChat();   // and anything started during that write (it holds the old chat's guard, so it would never release `busy`)
  stopLive(); stopSpeak(); clearLayers();
  const meta = get().sessions.find(x => x.id === id);
  createdAt = meta?.createdAt ?? Date.now();
  syncMsgSeq(data.messages);
  set({sessionId: id, topic: data.topic, nodes: data.nodes, order: data.order, cur: null, seq: data.seq, messages: data.messages, depth: data.depth ?? "moderate", historyOpen: false, status: null,
       forkedFrom: data.forkedFrom ?? null});
  const n = data.cur ? data.nodes[data.cur] : null;
  if (n?.svg) reveal(n, "in");
  else set({started: false});
  clearTimeout(saveTimer); saveTimer = 0; dirty = false;   // just opening a chat changes nothing in it
}

export async function deleteSession(id: string) {
  if (get().sessionId === id) {   // deleted the chat on screen: back to the start screen (first, so no autosave brings it back)
    leaveChat(); clearTimeout(saveTimer); saveTimer = 0; dirty = false;
    stopLive(); stopSpeak(); clearLayers();
    set({sessionId: null, topic: null, nodes: {}, order: [], cur: null, messages: [], started: false, forkedFrom: null});
    msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next.");
  }
  try { await db.remove(id); } catch { /* ignore */ }
  set(s => ({sessions: s.sessions.filter(x => x.id !== id)}));
}

/* ---------- published wonderflows ---------- */

/** Remember (or forget, with null) that chat `id` is published; saved with its history entry. */
export async function setPublished(id: string, published: Published | null, fallback?: SessionMeta) {
  const meta = get().sessions.find(x => x.id === id) ?? (fallback?.id === id ? fallback : undefined); if (!meta) return;
  const next: SessionMeta = {...meta};
  if (published) next.published = published; else delete next.published;
  set(s => ({sessions: [next, ...s.sessions.filter(x => x.id !== id)].sort((a, b) => b.updatedAt - a.updatedAt)}));
  try { await db.putMeta(next); } catch { /* best effort, like the history */ }
}

/** Open /w/<id> read-only: nothing is saved and nothing new is generated until it is forked. */
export async function openShared(id: string) {
  leaveChat();   // the chat on screen (if any) is saved and its requests dropped; nothing of it carries into the read-only view
  await flushSave();
  leaveChat();
  clearTimeout(saveTimer); saveTimer = 0; dirty = false;
  set({shared: {id, state: "loading", title: "", author: {verified: false, institution: null}}, sessionId: null, messages: [], started: false});
  let f: PublishedFlow | null;
  try { f = await api.flow(id); } catch { set({shared: {id, state: "error", title: "", author: {verified: false, institution: null}}}); return; }
  const fl = f?.flow;
  if (!f || !fl || typeof fl.nodes !== "object" || !fl.nodes || !Array.isArray(fl.order)) {
    set({shared: {id, state: "missing", title: "", author: {verified: false, institution: null}}}); return;
  }
  const messages = Array.isArray(fl.messages) ? fl.messages : [];
  stopLive(); stopSpeak(); clearLayers();
  syncMsgSeq(messages);
  set({shared: {id, state: "ready", title: f.meta?.title || fl.topic, author: f.author ?? {verified: false, institution: null},
                forkedFrom: f.forked_from, updated: f.updated, flow: f},
       sessionId: null, forkedFrom: null, topic: fl.topic || f.meta?.title || "", nodes: fl.nodes, order: fl.order, cur: null,
       seq: Number(fl.seq) || 0, messages, depth: fl.depth ?? "moderate", historyOpen: false, status: null});
  const start = fl.cur && fl.nodes[fl.cur] ? fl.cur : fl.order.find(x => fl.nodes[x]?.svg);
  const n = start ? fl.nodes[start] : null;
  if (n?.svg) reveal(n, "in");
}

/** Fork the shared wonderflow on screen into a new local chat and leave read-only mode. */
export async function forkShared() {
  const s = get(), sh = s.shared;
  if (!sh || sh.state !== "ready" || !sh.flow) return;
  if (s.live.loading) return toast("Still working…");
  stopLive();
  const from = forkRef(sh.flow);
  createdAt = Date.now();
  const id = newSessionId();
  const data = forkSession({...sh.flow.flow, nodes: s.nodes, order: s.order, messages: s.messages, seq: s.seq}, id, from, s.cur);
  set({shared: null, sessionId: id, forkedFrom: from, topic: data.topic, nodes: data.nodes, order: data.order, cur: data.cur,
       seq: data.seq, messages: data.messages, depth: data.depth ?? "moderate"});
  try { history.pushState(null, "", "/"); } catch { /* ignore */ }
  msgNote("Forked “" + from.title + "” — this copy is yours. Click a label or ask anything to keep exploring.");
  dirty = true;   // the fork is a new chat: save it now, even if nothing in it changes afterwards
  await flushSave();
}
