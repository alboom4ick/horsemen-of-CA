/* ---------- the controller: everything that moves the journey ----------
   go() makes a new level (Gemini plans it, Espresso draws it), navigate() revisits one, zoomOut()/goWider() climb above
   the first level, verify() lets Gemini fact-check each picture. UI components only call these functions. */
import {api} from "../lib/api";
import type {Action, Direction, LevelNode} from "../lib/types";
import {sameLabel, toPng} from "../lib/util";
import {
  addMsg, addNode, blockedReadOnly, chain, isAncestor, msgErr, msgNote, msgTyping, msgUser, nextId, node, patchNode, removeMsg, removeNode,
  readOnly, replaceMsg, setChild, status, titles, lensOf, toast, useStore,
} from "../store/store";
import {narrate, prepareVoice, stopSpeak} from "../engine/narrator";
import {clearLayers, holdZoom, holdZoomOut, releaseZoom, reveal, revealOut, stageHooks, swapPicture} from "../engine/stage";
import {askExperiments, bringToLife, buildPendingPlan, goExperiment, hasPendingPlan, isLiveOn, stopLive, whatIf} from "../live/liveController";
import {alive} from "./guard";
import {beginSession, flushSave, leaveChat} from "./sessions";

const get = useStore.getState, set = useStore.setState;

stageHooks.clickPart = (label, rect) => clickPart(label, rect);
stageHooks.isLive = () => isLiveOn();
stageHooks.stopLive = () => stopLive();
stageHooks.onShown = n => set({cur: n.id, started: true});

/** Jump to any level we already have: zooms out if it is above us, in otherwise. */
export function navigate(id: string) {
  if (get().busy) return toast("Still drawing…");
  const n = node(id); if (!n?.svg) return;
  const dir = isAncestor(id, get().cur) ? "out" : "in";
  msgNote((dir === "out" ? "Zoomed out to " : "Back to ") + n.title);
  reveal(n, dir); narrate(n.narration);
}

/** Make one new level below the current one. */
export async function go(action: Action, rect?: DOMRect | null) {
  if (get().busy) return toast("Still drawing the last picture…");
  const ok = alive();   // after every await (and in timers): stop if the learner left this chat meanwhile
  stopLive();
  const parent = node(get().cur);
  const ckey = action.type + ":" + action.value.toLowerCase();
  const known = parent?.children[ckey];
  if (known && node(known)) { holdZoom(rect); setTimeout(() => ok() && navigate(known), 700); return; }
  if (action.type === "part" && parent?.childId && node(parent.childId) && sameLabel(action.value, parent.childLabel)) {
    const back = parent.childId; holdZoom(rect); setTimeout(() => ok() && navigate(back), 700); return;
  }
  if (blockedReadOnly()) return;           // shared view: only the levels that were published
  set({busy: true}); stopSpeak();
  if (parent) holdZoom(rect);
  // the node appears in the journey map at once and is tracked: planning -> drawing -> done
  const id = nextId();
  addNode({id, parent: parent?.id ?? null, children: {}, via: action.type === "wider" ? "out" : action.type, viaText: action.value,
           title: action.value.split(" — ")[0].slice(0, 40), state: "planning"});
  if (parent) setChild(parent.id, ckey, id);
  status(get().tavily ? "Checking sources and planning…" : action.type === "question" ? "Thinking about your question…" : "Planning the next level…");
  const typing = msgTyping();
  try {
    const context = parent ? {title: parent.title, subject: parent.subject, kind: parent.picture_kind, narration: parent.narration,
                               experiment: parent.via === "experiment" || !!parent.sim_brief} : undefined;
    const lvl = await api.level({topic: get().topic ?? "", path: titles(parent), action, depth: get().depth, context, lens: lensOf(parent)});
    if (!ok()) return;
    patchNode(id, {...lvl, state: "drawing"});
    replaceMsg(typing, {t: "level", nodeId: id});
    const voice = prepareVoice(lvl.narration);   // fetched in the background, played together with the picture
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    if (!ok()) return;
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    const n = node(id); if (!n) return;
    reveal(n, "in");
    status(null);
    setTimeout(() => { if (ok() && get().cur === id) narrate(lvl.narration, voice); }, 450);   // not if the learner moved on
    verify(id);
  } catch (e) {
    if (!ok()) return;
    removeMsg(typing); msgErr("Something went wrong: " + (e as Error).message); releaseZoom(); stopSpeak();
    removeNode(id); if (parent) setChild(parent.id, ckey, null);
  } finally { if (ok()) { set({busy: false}); status(null); } }   // leaveChat() already released them otherwise
}

export function clickPart(label: string, rect?: DOMRect | null) {
  if (get().busy) return toast("Still drawing the last picture…");   // before the bubble, so nothing looks sent and is dropped
  if (!get().shared) msgUser("🔍 " + label);
  go({type: "part", value: label}, rect);
}

/** "zoom in": every level has exactly 3 fixed directions, made once together with the level. */
export async function askOptions() {
  const n = node(get().cur);
  if (!n) return toast("Pick a topic first");
  if (get().busy) return toast("Still drawing…");
  if (blockedReadOnly()) return;
  let dirs = n.directions;
  if (!dirs?.length) {   // older answer without directions: ask once, then keep them
    const ok = alive(), typing = msgTyping();
    try { dirs = (await api.options({topic: get().topic ?? "", path: titles(n), lens: lensOf(n)})).options; }
    catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not get directions: " + (e as Error).message); } return; }
    if (!ok()) return;
    patchNode(n.id, {directions: dirs}); removeMsg(typing);
  }
  addMsg({t: "options", nodeId: n.id, items: dirs});
}
export function optionValue(o: Direction) { return o.title + (o.teaser ? " — " + o.teaser : ""); }
export function pickOption(nodeId: string, o: Direction) {
  if (get().cur !== nodeId) return toast("These directions belong to " + (node(nodeId)?.title ?? "another level"));
  if (get().busy) return toast("Still drawing the last picture…");
  if (!get().shared) msgUser("→ " + o.title);
  go({type: "option", value: optionValue(o)});
}

/* ---------- Gemini fact-checks every picture ---------- */
async function checkPicture(id: string, ok: () => boolean, shown?: string, replacement?: boolean) {
  const n = node(id); if (!n) return;
  patchNode(id, {verify: "pending"});
  try {
    const png = await toPng(n.svg ?? "");
    if (!ok()) return;
    const v = await api.verify({png, topic: get().topic ?? "", title: n.title, prompt: shown || n.picture_prompt || "", narration: n.narration, replacement: !!replacement, lens: lensOf(n)});
    if (ok()) patchNode(id, {verify: v});
  } catch { if (ok()) patchNode(id, {verify: null}); }
}
/** When Espresso invented something useless, try simpler requests for the same subject and keep the best-scoring picture. */
export async function verify(id: string) {
  if (readOnly()) return;   // the shared view shows the published pictures as they are: no checks, no redraws
  const ok = alive();   // the check runs in the background: the learner may switch chats meanwhile
  await checkPicture(id, ok);
  if (!ok()) return;
  type V = LevelNode["verify"];
  const useless = (v: V) => !!v && v !== "pending" && v.severity === "major";
  const points = (v: V) => (!v || v === "pending" ? 5 : v.ok ? 10 : v.score ?? 0);
  // once the learner started LIVE, planning or building on this picture, it stays: a model belongs to the picture it was made for
  const inUse = () => { const x = node(id); return !x || !!x.skeleton || !!x.sim || get().live.loading || (isLiveOn() && get().cur === id); };
  let n = node(id); if (!n || !useless(n.verify) || n.retried || inUse()) return;
  patchNode(id, {retried: true});
  const snap = (x: LevelNode) => ({svg: x.svg, verify: x.verify, drawn: x.drawn, engine: x.engine});
  let best = snap(n); const first = n.svg, tried = new Set([String(n.drawn || n.picture_prompt).toLowerCase()]);
  for (let round = 0; round < 2 && useless(node(id)?.verify) && !inUse(); round++) {
    n = node(id)!;
    const bv = best.verify && best.verify !== "pending" ? best.verify : null, nv = n.verify && n.verify !== "pending" ? n.verify : null;
    const next = [n.alt_prompt, nv?.better_prompt, bv?.better_prompt].find(q => q && !tried.has(q.toLowerCase()));
    if (!next) break;
    tried.add(next.toLowerCase());
    if (!get().busy) status("That picture came out wrong — drawing a simpler one…", id);
    try {
      const d = await api.draw({prompt: next, title: n.title});
      if (!ok()) return;
      if (inUse()) break;   // the learner pressed ⚡ while this was drawing
      patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, sim: null});
      if (get().cur === id) swapPicture(node(id)!);
      await checkPicture(id, ok, next, true);
      if (!ok()) return;
    } catch { if (!ok()) return; break; }
    const x = node(id); if (!x) return;
    if (points(x.verify) > points(best.verify)) best = snap(x);
  }
  if (get().status?.owner === id) status(null);   // only our own pill: never one that newer work put up
  if (!node(id)) return;
  if (node(id)!.svg !== best.svg && !inUse()) { patchNode(id, {...best, sim: null}); if (get().cur === id) swapPicture(node(id)!); }
  const now = node(id)!;
  if (now.svg !== first && !useless(now.verify)) msgNote("Espresso’s first picture was wrong, so I replaced it with a simpler one.");
}

/* ---------- zoom out ---------- */
/** Inside the tree, zoom out goes back up. At the top it offers 2 fixed bigger pictures that contain the current subject. */
export function zoomOut() {
  const n = node(get().cur); if (!n) return toast("Pick a topic first");
  if (n.parent) return navigate(n.parent);
  askWider(n.id);
}
async function askWider(id: string) {
  if (get().busy) return toast("Still drawing…");
  if (blockedReadOnly()) return;
  let n = node(id); if (!n) return;
  if (!n.wider?.length) {
    const ok = alive(), typing = msgTyping();
    let wider: Direction[];
    try { wider = (await api.options({topic: get().topic ?? "", path: titles(n), mode: "wider"})).options; }
    catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not get bigger pictures: " + (e as Error).message); } return; }
    if (!ok()) return;
    patchNode(id, {wider}); removeMsg(typing);
    n = node(id); if (!n) return;
  }
  msgNote(`See the bigger picture around ${n.title}:`);
  addMsg({t: "options", nodeId: id, items: n.wider ?? [], wider: true});
}
export function pickWider(rootId: string, o: Direction) {
  const root = node(rootId); if (!root) return;
  if (get().cur !== rootId || root.parent) { if (root.parent) navigate(root.parent); else toast("These belong to " + root.title); return; }
  if (get().busy) return toast("Still drawing the last picture…");
  if (blockedReadOnly()) return;
  msgUser("↖ " + o.title); goWider(rootId, optionValue(o));
}
async function goWider(rootId: string, value: string) {
  if (get().busy) return toast("Still drawing the last picture…");
  if (blockedReadOnly()) return;
  set({busy: true}); stopSpeak(); holdZoomOut();
  const root = node(rootId)!, ok = alive();
  // the bigger picture becomes the new root of the journey; the old root hangs under it
  const id = nextId();
  addNode({id, parent: null, children: {}, via: "out", viaText: value, title: value.split(" — ")[0].slice(0, 40), state: "planning"});
  patchNode(rootId, {parent: id, edgeVia: "out"});
  status("Zooming out to the bigger picture…");
  const typing = msgTyping();
  try {
    const lvl = await api.level({topic: get().topic ?? "", path: [], current: root.title, action: {type: "wider", value}, depth: get().depth});
    if (!ok()) return;
    const childLabel = lvl.contains_label || root.title;
    patchNode(id, {...lvl, state: "drawing", childLabel, childId: rootId, children: {["part:" + childLabel.toLowerCase()]: rootId}});
    replaceMsg(typing, {t: "level", nodeId: id});
    const voice = prepareVoice(lvl.narration);
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    if (!ok()) return;
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    const n = node(id); if (!n) return;
    revealOut(n, childLabel);
    status(null);
    setTimeout(() => { if (ok() && get().cur === id) narrate(lvl.narration, voice); }, 600);   // not if the learner moved on
    verify(id);
  } catch (e) {
    if (!ok()) return;
    removeMsg(typing); msgErr("Something went wrong: " + (e as Error).message); releaseZoom(); stopSpeak();
    removeNode(id); patchNode(rootId, {parent: null, edgeVia: undefined});
  } finally { if (ok()) { set({busy: false}); status(null); } }
}

/* ---------- topics, input routing, restart ---------- */
/** A new topic is a new chat; the one on screen stays in the history. */
let reading = false;
/** A new chat from the learner's own words. Gemini first decides whether they want to explore a topic or run an
    experiment; experiments go the same way as the 🧪 buttons. `known` skips that for the ready-made examples. */
export async function startTopic(topic: string, known?: "explore") {
  topic = topic.trim(); if (!topic) return;
  if (get().busy || reading) return toast("Still drawing…");
  if (blockedReadOnly()) return;
  if (!known && !get().topic) {
    reading = true; status("Reading your request…");
    const intent = await Promise.resolve().then(() => api.intent(topic)).catch(() => ({kind: "explore" as const, idea: ""}));
    reading = false; status(null);
    if (intent.kind === "experiment") return goExperiment(intent.idea || topic, topic);
  }
  stopLive();
  await beginSession();
  set({topic, nodes: {}, order: [], cur: null, messages: [], historyOpen: false});
  msgNote("Topic: " + topic); msgUser(topic);
  go({type: "start", value: topic});
}

const ZOOM_IN = /^\s*(zoom( in)?|zoom deeper|go deeper|deeper|dive( in)?|more|options|where next\??)\s*[.!]?\s*$/i;
const ZOOM_OUT = /^\s*(zoom out|back|go back|up)\s*[.!]?\s*$/i;
const LIFE = /^\s*(bring (it|this) to life|make (it|this) (move|live|alive)|animate( it| this)?|simulate (it|this)|go live|live)\s*[.!]?\s*$/i;
const STOP = /^\s*(stop|exit live)\s*[.!]?\s*$/i;
const NEEDS_LEVEL = /^\s*why is this important\??\s*$/i;   // the quick question only makes sense about a picture
const BUILD = /^\s*(build it|build|yes|ok|okay|go ahead)\s*[.!]?\s*$/i;   // only while a plan card waits for the level on screen

/** Everything typed or spoken in the chat goes through here. Returns false when it was not taken (the composer keeps the text). */
export function send(text: string): boolean {
  text = text.trim(); if (!text) return false;
  if (blockedReadOnly()) return false;   // shared view: nothing new is generated until it is forked
  // "stop" silences the narration or leaves LIVE; it never starts anything, and it works while a picture is drawing
  if (STOP.test(text)) { msgUser(text); if (isLiveOn()) stopLive(); else stopSpeak(); return true; }
  // refuse before the bubble: a message shown as sent must get an answer
  if (get().busy) { toast("Still drawing — your message is kept"); return false; }
  const ex = text.match(/^\s*(?:experiment|simulate|simulation|lab)\s*[:\-—]?\s+(.{3,})$/i);
  const experiment = ex && !/^(it|this)\b/i.test(ex[1]) ? ex[1] : null;
  if (get().live.loading && (experiment || LIFE.test(text) || isLiveOn())) { toast("Still working — your message is kept"); return false; }
  if (experiment) { msgUser(text); goExperiment(experiment); return true; }
  if (/^\s*(experiments?|suggest (an )?experiments?|lab)\s*[.!?]?\s*$/i.test(text)) { msgUser(text); askExperiments(); return true; }
  if (!get().topic) {   // commands need a picture; anything else starts a topic
    if (ZOOM_IN.test(text) || ZOOM_OUT.test(text) || LIFE.test(text) || NEEDS_LEVEL.test(text)) { toast("Pick a topic first"); return false; }
    startTopic(text); return true;
  }
  if (ZOOM_IN.test(text)) { msgUser(text); askOptions(); return true; }
  if (ZOOM_OUT.test(text)) { msgUser(text); zoomOut(); return true; }
  if (BUILD.test(text) && hasPendingPlan()) {   // "build it" builds the plan as its card shows it, never a level titled "build it"
    if (get().live.loading) { toast("Still working — your message is kept"); return false; }
    msgUser(text); buildPendingPlan(); return true;
  }
  if (LIFE.test(text)) { msgUser(text); bringToLife(); return true; }
  if (isLiveOn()) { msgUser(text); whatIf(text); return true; }   // while a simulation runs, everything you say changes the experiment
  msgUser(text); go({type: "question", value: text}); return true;
}

/** "New topic": the current chat is kept in the history, the start screen comes back. Works even while a picture is drawing. */
export async function restart() {
  if (get().shared) { location.assign("/"); return; }   // leave the shared view (a fresh load keeps the history)
  leaveChat();
  await flushSave();
  leaveChat();   // again: an action started during that write took the old chat's guard and would otherwise keep `busy` forever
  stopLive(); stopSpeak(); clearLayers();
  set({sessionId: null, topic: null, cur: null, nodes: {}, order: [], messages: [], started: false, historyOpen: false, forkedFrom: null});
  welcome();
}
export function welcome() { msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next."); }
export function replay() { const n = node(get().cur); if (n) narrate(n.narration); }
export function levelNumber(n: LevelNode) { return chain(n).length; }
