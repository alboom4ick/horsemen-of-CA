/* ---------- chat history ----------
   Every journey (a topic or an experiment) is one chat: its levels with pictures, the journey map and the messages.
   The chat on screen is saved automatically; switching chats keeps everything. Stored in IndexedDB (lib/db.ts). */
import {db} from "../lib/db";
import type {Depth, LevelNode} from "../lib/types";
import {stopSpeak} from "../engine/narrator";
import {clearLayers, reveal} from "../engine/stage";
import {stopLive} from "../live/liveController";
import {msgNote, syncMsgSeq, toast, useStore, type Msg} from "../store/store";

export type SessionKind = "explore" | "experiment";
export interface SessionMeta { id: string; title: string; kind: SessionKind; createdAt: number; updatedAt: number; levels: number; }
export interface SessionData {
  id: string; topic: string; nodes: Record<string, LevelNode>; order: string[]; cur: string | null; seq: number; messages: Msg[];
  depth?: Depth;                // missing in chats saved before depth existed: "moderate"
}

const get = useStore.getState, set = useStore.setState;
let saveTimer = 0, createdAt = 0;

/** Called when a new topic or experiment starts: the old chat is already saved, this one gets a fresh id. */
export async function beginSession() {
  await flushSave();
  createdAt = Date.now();
  set({sessionId: "s" + createdAt.toString(36) + Math.random().toString(36).slice(2, 6)});
}

function kindOf(s: ReturnType<typeof get>): SessionKind {
  const first = s.order.map(id => s.nodes[id]).find(n => n && !n.parent && n.via !== "out") ?? s.nodes[s.order[0]];
  return first?.via === "experiment" ? "experiment" : "explore";
}

/** Only finished levels are stored; a level still being drawn is dropped (it can be asked for again). */
function snapshot(): {data: SessionData; meta: SessionMeta} | null {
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
  const old = s.sessions.find(x => x.id === s.sessionId); if (old) meta.createdAt = old.createdAt;
  return {data, meta};
}

export async function flushSave() {
  clearTimeout(saveTimer); saveTimer = 0;
  const snap = snapshot(); if (!snap) return;
  try {
    await db.put(snap.data, snap.meta);
    set(s => ({sessions: [snap.meta, ...s.sessions.filter(x => x.id !== snap.meta.id)]}));
  } catch { /* storage full or private mode: history is best effort */ }
}

/** Autosave: a short while after the journey or the chat changes. */
export function startAutosave() {
  return useStore.subscribe((s, p) => {
    if (!s.sessionId || !s.topic) return;
    if (s.nodes === p.nodes && s.messages === p.messages && s.cur === p.cur && s.depth === p.depth) return;
    clearTimeout(saveTimer); saveTimer = window.setTimeout(flushSave, 900);
  });
}

export async function loadHistory() {
  try { set({sessions: await db.listMeta()}); } catch { /* no IndexedDB */ }
}

/** Open a saved chat: the journey, the map and the messages come back, the picture flies in. */
export async function openSession(id: string) {
  const s = get();
  if (s.sessionId === id) { set({historyOpen: false}); return; }
  if (s.busy || s.live.loading) return toast("Still drawing — wait a moment, then switch");
  await flushSave();
  let data: SessionData | undefined;
  try { data = await db.get(id); } catch { /* ignore */ }
  if (!data) { toast("This chat could not be opened"); return; }
  stopLive(); stopSpeak(); clearLayers();
  const meta = get().sessions.find(x => x.id === id);
  createdAt = meta?.createdAt ?? Date.now();
  syncMsgSeq(data.messages);
  set({sessionId: id, topic: data.topic, nodes: data.nodes, order: data.order, cur: null, seq: data.seq, messages: data.messages, depth: data.depth ?? "moderate", historyOpen: false, status: null});
  const n = data.cur ? data.nodes[data.cur] : null;
  if (n?.svg) reveal(n, "in");
  else set({started: false});
}

export async function deleteSession(id: string) {
  try { await db.remove(id); } catch { /* ignore */ }
  set(s => ({sessions: s.sessions.filter(x => x.id !== id)}));
  if (get().sessionId === id) {   // deleted the chat on screen: back to the start screen
    stopLive(); stopSpeak(); clearLayers();
    set({sessionId: null, topic: null, nodes: {}, order: [], cur: null, messages: [], started: false});
    msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next.");
  }
}
