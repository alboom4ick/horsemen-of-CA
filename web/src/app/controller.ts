/* ---------- the controller: everything that moves the journey ----------
   go() makes a new level (Gemini plans it, Espresso draws it), navigate() revisits one, zoomOut()/goWider() climb above
   the first level, verify() lets Gemini fact-check each picture. UI components only call these functions. */
import {api} from "../lib/api";
import type {Action, Direction, LevelNode} from "../lib/types";
import {sameLabel, toPng} from "../lib/util";
import {
  addMsg, addNode, blockedReadOnly, chain, isAncestor, msgErr, msgNote, msgTyping, msgUser, nextId, node, patchNode, removeMsg, removeNode,
  replaceMsg, setChild, status, titles, toast, useStore,
} from "../store/store";
import {narrate, prepareVoice, stopSpeak} from "../engine/narrator";
import {clearLayers, holdZoom, holdZoomOut, releaseZoom, reveal, revealOut, stageHooks, swapPicture} from "../engine/stage";
import {askExperiments, bringToLife, goExperiment, isLiveOn, stopLive, whatIf} from "../live/liveController";
import {beginSession, flushSave} from "./sessions";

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
  stopLive();
  const parent = node(get().cur);
  const ckey = action.type + ":" + action.value.toLowerCase();
  const known = parent?.children[ckey];
  if (known && node(known)) { holdZoom(rect); setTimeout(() => navigate(known), 700); return; }
  if (action.type === "part" && parent?.childId && node(parent.childId) && sameLabel(action.value, parent.childLabel)) {
    const back = parent.childId; holdZoom(rect); setTimeout(() => navigate(back), 700); return;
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
    const lvl = await api.level({topic: get().topic ?? "", path: titles(parent), action, depth: get().depth});
    patchNode(id, {...lvl, state: "drawing"});
    replaceMsg(typing, {t: "level", nodeId: id});
    const voice = prepareVoice(lvl.narration);   // fetched in the background, played together with the picture
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    reveal(node(id)!, "in");
    status(null);
    setTimeout(() => narrate(lvl.narration, voice), 450);
    verify(id);
  } catch (e) {
    removeMsg(typing); msgErr("Something went wrong: " + (e as Error).message); releaseZoom(); stopSpeak();
    removeNode(id); if (parent) setChild(parent.id, ckey, null);
  } finally { set({busy: false}); status(null); }
}

export function clickPart(label: string, rect?: DOMRect | null) {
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
    const typing = msgTyping();
    try { dirs = (await api.options({topic: get().topic ?? "", path: titles(n)})).options; patchNode(n.id, {directions: dirs}); }
    catch (e) { removeMsg(typing); msgErr("Could not get directions: " + (e as Error).message); return; }
    removeMsg(typing);
  }
  addMsg({t: "options", nodeId: n.id, items: dirs});
}
export function optionValue(o: Direction) { return o.title + (o.teaser ? " — " + o.teaser : ""); }
export function pickOption(nodeId: string, o: Direction) {
  if (get().cur !== nodeId) return toast("These directions belong to " + (node(nodeId)?.title ?? "another level"));
  if (!get().shared) msgUser("→ " + o.title);
  go({type: "option", value: optionValue(o)});
}

/* ---------- Gemini fact-checks every picture ---------- */
async function checkPicture(id: string, shown?: string, replacement?: boolean) {
  patchNode(id, {verify: "pending"});
  const n = node(id)!;
  try {
    const png = await toPng(n.svg ?? "");
    const v = await api.verify({png, topic: get().topic ?? "", title: n.title, prompt: shown || n.picture_prompt || "", narration: n.narration, replacement: !!replacement});
    patchNode(id, {verify: v});
  } catch { patchNode(id, {verify: null}); }
}
/** When Espresso invented something useless, try simpler requests for the same subject and keep the best-scoring picture. */
export async function verify(id: string) {
  await checkPicture(id);
  type V = LevelNode["verify"];
  const useless = (v: V) => !!v && v !== "pending" && v.severity === "major";
  const points = (v: V) => (!v || v === "pending" ? 5 : v.ok ? 10 : v.score ?? 0);
  let n = node(id); if (!n || !useless(n.verify) || n.retried) return;
  patchNode(id, {retried: true});
  const snap = () => { const x = node(id)!; return {svg: x.svg, verify: x.verify, drawn: x.drawn, engine: x.engine}; };
  let best = snap(); const first = n.svg, tried = new Set([String(n.drawn || n.picture_prompt).toLowerCase()]);
  for (let round = 0; round < 2 && useless(node(id)?.verify); round++) {
    n = node(id)!;
    const bv = best.verify && best.verify !== "pending" ? best.verify : null, nv = n.verify && n.verify !== "pending" ? n.verify : null;
    const next = [n.alt_prompt, nv?.better_prompt, bv?.better_prompt].find(q => q && !tried.has(q.toLowerCase()));
    if (!next) break;
    tried.add(next.toLowerCase());
    if (get().cur === id && !get().busy) status("That picture came out wrong — drawing a simpler one…");
    try {
      const d = await api.draw({prompt: next, title: n.title});
      patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, sim: null});
      if (get().cur === id) swapPicture(node(id)!);
      await checkPicture(id, next, true);
    } catch { break; }
    if (points(node(id)!.verify) > points(best.verify)) best = snap();
  }
  if (get().cur === id && !get().busy && !get().live.loading) status(null);
  const replaced = best.svg !== first;
  if (node(id)!.svg !== best.svg) { patchNode(id, {...best, sim: null}); if (get().cur === id) swapPicture(node(id)!); }
  if (replaced && !useless(node(id)!.verify)) msgNote("Espresso’s first picture was wrong, so I replaced it with a simpler one.");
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
  let n = node(id)!;
  if (!n.wider?.length) {
    const typing = msgTyping();
    try { patchNode(id, {wider: (await api.options({topic: get().topic ?? "", path: titles(n), mode: "wider"})).options}); }
    catch (e) { removeMsg(typing); msgErr("Could not get bigger pictures: " + (e as Error).message); return; }
    removeMsg(typing);
    n = node(id)!;
  }
  msgNote(`See the bigger picture around ${n.title}:`);
  addMsg({t: "options", nodeId: id, items: n.wider ?? [], wider: true});
}
export function pickWider(rootId: string, o: Direction) {
  const root = node(rootId); if (!root) return;
  if (get().cur !== rootId || root.parent) { if (root.parent) navigate(root.parent); else toast("These belong to " + root.title); return; }
  if (blockedReadOnly()) return;
  msgUser("↖ " + o.title); goWider(rootId, optionValue(o));
}
async function goWider(rootId: string, value: string) {
  if (get().busy) return toast("Still drawing the last picture…");
  if (blockedReadOnly()) return;
  set({busy: true}); stopSpeak(); holdZoomOut();
  const root = node(rootId)!;
  // the bigger picture becomes the new root of the journey; the old root hangs under it
  const id = nextId();
  addNode({id, parent: null, children: {}, via: "out", viaText: value, title: value.split(" — ")[0].slice(0, 40), state: "planning"});
  patchNode(rootId, {parent: id, edgeVia: "out"});
  status("Zooming out to the bigger picture…");
  const typing = msgTyping();
  try {
    const lvl = await api.level({topic: get().topic ?? "", path: [], current: root.title, action: {type: "wider", value}, depth: get().depth});
    const childLabel = lvl.contains_label || root.title;
    patchNode(id, {...lvl, state: "drawing", childLabel, childId: rootId, children: {["part:" + childLabel.toLowerCase()]: rootId}});
    replaceMsg(typing, {t: "level", nodeId: id});
    const voice = prepareVoice(lvl.narration);
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    revealOut(node(id)!, childLabel);
    status(null);
    setTimeout(() => narrate(lvl.narration, voice), 600);
    verify(id);
  } catch (e) {
    removeMsg(typing); msgErr("Something went wrong: " + (e as Error).message); releaseZoom(); stopSpeak();
    removeNode(id); patchNode(rootId, {parent: null, edgeVia: undefined});
  } finally { set({busy: false}); status(null); }
}

/* ---------- topics, input routing, restart ---------- */
/** A new topic is a new chat; the one on screen stays in the history. */
export async function startTopic(topic: string) {
  topic = topic.trim(); if (!topic) return;
  if (get().busy) return toast("Still drawing…");
  if (blockedReadOnly()) return;
  stopLive();
  await beginSession();
  set({topic, nodes: {}, order: [], cur: null, messages: [], historyOpen: false});
  msgNote("Topic: " + topic); msgUser(topic);
  go({type: "start", value: topic});
}

/** Everything typed or spoken in the chat goes through here. */
export function send(text: string) {
  text = text.trim(); if (!text) return;
  if (blockedReadOnly()) return;
  const ex = text.match(/^\s*(?:experiment|simulate|simulation|lab)\s*[:\-—]?\s+(.{3,})$/i);
  if (ex && !/^(it|this)\b/i.test(ex[1])) { msgUser(text); return void goExperiment(ex[1]); }
  if (/^\s*(experiments?|suggest (an )?experiments?|lab)\s*[.!?]?\s*$/i.test(text)) { msgUser(text); return void askExperiments(); }
  if (!get().topic) return void startTopic(text);
  if (/^\s*(zoom( in)?|zoom deeper|go deeper|deeper|dive( in)?|more|options|where next\??)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return void askOptions(); }
  if (/^\s*(zoom out|back|go back|up)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return zoomOut(); }
  if (/^\s*(bring (it|this) to life|make (it|this) (move|live|alive)|animate( it| this)?|simulate (it|this)|go live|live|stop|exit live)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return void bringToLife(); }
  if (isLiveOn()) { msgUser(text); return void whatIf(text); }   // while a simulation runs, everything you say changes the experiment
  msgUser(text); go({type: "question", value: text});
}

/** "New topic": the current chat is kept in the history, the start screen comes back. */
export async function restart() {
  if (get().shared) { location.assign("/"); return; }   // leave the shared view (a fresh load keeps the history)
  if (get().busy) return toast("Still drawing…");
  await flushSave();
  stopLive(); stopSpeak(); clearLayers();
  set({sessionId: null, topic: null, cur: null, nodes: {}, order: [], messages: [], started: false, historyOpen: false, forkedFrom: null});
  welcome();
}
export function welcome() { msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next."); }
export function replay() { const n = node(get().cur); if (n) narrate(n.narration); }
export function levelNumber(n: LevelNode) { return chain(n).length; }
