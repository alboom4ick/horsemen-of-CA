/* ---------- LIVE: start / stop, "what if…", experiments designed by Gemini ---------- */
import {api} from "../lib/api";
import {toPng} from "../lib/util";
import {
  addMsg, addNode, msgErr, msgNote, msgTyping, msgUser, nextId, node, patchNode, removeMsg, removeNode, replaceMsg, setChild, status, titles, lensOf, toast, useStore,
  blockedReadOnly,
} from "../store/store";
import {narrate, stopSpeak} from "../engine/narrator";
import {currentSvg, hidePart, holdZoom, releaseZoom, reveal} from "../engine/stage";
import {navigate, verify} from "../app/controller";
import {beginSession} from "../app/sessions";
import {alive} from "../app/guard";
import {indexParts, type PartIndex} from "./indexParts";
import {canBuild, compileRequest, needsVectorParts, normalizeSkeleton, sendsToRebuild} from "./proposal";
import type {ExplainerSkeleton, LevelNode, SimSpec} from "../lib/types";
import type {Msg} from "../store/store";
import {applyPreset, clearVisuals, dragEnd, dragMove, dragStart, frame, LIVE, liveDom, loadSpec, setPlaying} from "./engine";

const get = useStore.getState, set = useStore.setState;
function setLive(p: Partial<ReturnType<typeof get>["live"]>) { set(s => ({live: {...s.live, ...p}})); }

LIVE.say = text => narrate(text);
export const LABS = ["a simple pendulum", "a mass bouncing on a spring", "a block sliding down an incline", "a cannonball fired from a cliff", "a ball bouncing on the floor", "a see-saw with two weights"];
export function isLiveOn() { return LIVE.on; }
let liveNodeId: string | null = null;

type PlanMsg = Extract<Msg, {t: "proposal"}>;
/** The newest plan card for a level that can still be built (not built, not replaced by a newer plan). */
function pendingPlan(nodeId: string | null): PlanMsg | undefined {
  return [...get().messages].reverse().find((m): m is PlanMsg => m.t === "proposal" && m.nodeId === nodeId && !m.built && !m.superseded);
}
/** What each plan card currently shows (the learner may have trimmed it), so "build it" typed in the chat builds that. */
export const planDrafts = new Map<number, {of: ExplainerSkeleton; sk: ExplainerSkeleton}>();
export function hasPendingPlan(): boolean { return !!pendingPlan(get().cur); }
/** "build it" / "yes" typed in the chat: build the plan waiting for the level on screen, as its card shows it. */
export function buildPendingPlan() {
  const id = get().cur, card = pendingPlan(id); if (!id || !card) return;
  const d = planDrafts.get(card.id);
  approveProposal(id, d && d.of === card.skeleton ? d.sk : normalizeSkeleton(card.skeleton), card.id);
}

/** ⚡: a level that already has a model starts at once; otherwise (or on rebuild) Gemini first proposes an explainer to approve. */
export async function bringToLife(fresh = false) {
  const n = node(get().cur);
  if (!n?.svg) return toast("Pick a topic first");
  if (LIVE.on && !fresh) return stopLive();
  if (get().busy || get().live.loading) return toast("Still working…");
  if (!n.sim && !fresh && pendingPlan(n.id)) return toast("Your plan is in the chat — remove what you don’t want, then press “Build it”");
  if (!n.sim || fresh) return proposeExplainer();
  const svg = currentSvg(); if (!svg) return;
  const idx = indexParts(svg);
  if (!idx.list.length && needsVectorParts(n)) { msgErr("This picture has no separate vector parts to animate. Try a diagram."); return; }
  startLive(n, svg, idx, n.sim);
}

/** Gemini proposes what the explainer will contain (at the current depth); the learner edits and approves it in the chat. */
export async function proposeExplainer() {
  const n = node(get().cur);
  if (!n?.svg) return toast("Pick a topic first");
  if (get().busy || get().live.loading) return toast("Still working…");
  if (blockedReadOnly()) return;
  if (LIVE.on) stopLive();   // first: a running picture carries the engine's transforms, which must not be indexed as the drawn pose
  const svg = currentSvg(); if (!svg) return;
  const idx = indexParts(svg), want = n.want ? n.want.slice(0, 300) : undefined;
  const ok = alive();   // a late answer must not land in another chat (node ids repeat across chats)
  setLive({loading: true}); status("Gemini is planning the explainer…"); const typing = msgTyping();
  try {
    const {skeleton} = await api.explainerPropose({topic: get().topic, title: n.title, narration: n.narration, brief: n.sim_brief || "",
                                                   parts: idx.summary, depth: get().depth, want});
    if (!ok()) return;
    patchNode(n.id, {skeleton});
    for (const m of get().messages)   // an older plan for this level is replaced, so "Build it" cannot compile a stale one
      if (m.t === "proposal" && m.nodeId === n.id && !m.built && !m.superseded) replaceMsg(m.id, {t: "proposal", nodeId: m.nodeId, skeleton: m.skeleton, want: m.want, superseded: true});
    replaceMsg(typing, {t: "proposal", nodeId: n.id, skeleton, want});
    toast("The plan is in the chat — remove what you don’t want, then press “Build it”");
  } catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not plan the explainer: " + (e as Error).message); } }
  finally { if (ok()) { setLive({loading: false}); status(null); } }   // leaving the chat already released them
}

/** The learner approved (and maybe trimmed) the skeleton on card `msgId`: Gemini builds the explainer, then LIVE starts. */
export async function approveProposal(nodeId: string, skeleton: ExplainerSkeleton, msgId?: number) {
  const n = node(nodeId); if (!n?.svg) return;
  if (get().busy || get().live.loading) return toast("Still working…");
  if (blockedReadOnly()) return;
  if (get().cur !== nodeId) return toast("Go back to “" + n.title + "” to build it");
  if (!canBuild(skeleton)) return toast("Keep at least one object and one process");
  if (LIVE.on) stopLive();   // before indexing (see proposeExplainer)
  const svg = currentSvg(); if (!svg) return;
  const idx = indexParts(svg);
  const ok = alive();
  setLive({loading: true}); status("Gemini is building the explainer…"); const typing = msgTyping();
  let sim: SimSpec;
  try {
    const png = await toPng(n.svg).catch(() => "");
    if (!ok()) return;
    const r = await api.explainerCompile(compileRequest(n, skeleton, {topic: get().topic, parts: idx.summary,
                                                                       viewBox: svg.getAttribute("viewBox"), png}));
    if (!ok()) return;
    removeMsg(typing);
    // the background fact-check may have replaced the picture meanwhile: this model is bound to the old one's parts
    if (node(nodeId)?.svg !== n.svg) { msgNote("The picture changed while the model was being built. Press “Build it” again to build it for the new picture."); return; }
    sim = r.sim;
    const card = get().messages.find((m): m is PlanMsg => m.id === msgId && m.t === "proposal") ?? pendingPlan(nodeId);
    // the learner's wish is done once a plan that carried it is built (a newer wish than the card's stays for the next plan)
    patchNode(nodeId, {skeleton, explainer: r.explainer, sim, ...(card && card.want !== node(nodeId)?.want ? {} : {want: undefined})});
    if (card) replaceMsg(card.id, {t: "proposal", nodeId, skeleton, want: card.want, built: true});   // the card now shows what was built
  } catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not build the explainer: " + (e as Error).message); } return; }
  finally { if (ok()) { setLive({loading: false}); status(null); } }
  if (!ok()) return;
  const now = node(nodeId)!;
  if (get().cur !== nodeId) { msgNote("The explainer for “" + now.title + "” is ready. Go back to it and press ⚡."); return; }
  const cur = currentSvg(); if (!cur) return;
  if (LIVE.on) stopLive();
  startLive(now, cur, cur === svg ? idx : indexParts(cur), sim);   // the learner left and came back: the layer is new
}

function startLive(n: LevelNode, svg: SVGSVGElement, idx: PartIndex, sim: SimSpec) {
  if (get().cur !== n.id || currentSvg() !== svg) return;   // the learner moved on meanwhile
  const vb0 = (svg.getAttribute("viewBox") || "0 0 640 480").split(/[\s,]+/).map(Number);
  Object.assign(LIVE, {on: true, svg, idx, playing: true, drag: null, vb0, vb: vb0.slice()});
  liveNodeId = n.id;
  hidePart(svg);
  setLive({on: true, playing: true});
  try { loadSpec(sim); } catch (e) { stopLive(); patchNode(n.id, {sim: null}); msgErr("The model could not be loaded: " + (e as Error).message); return; }
  svg.addEventListener("pointerdown", dragStart); svg.addEventListener("pointermove", dragMove);
  svg.addEventListener("pointerup", dragEnd); svg.addEventListener("pointercancel", dragEnd); svg.addEventListener("lostpointercapture", dragEnd);
  msgNote("⚡ “" + (sim.title || n.title) + "” is live — drag the highlighted parts, move the sliders, or ask “what if…”");
  LIVE.last = performance.now(); cancelAnimationFrame(LIVE.raf); LIVE.raf = requestAnimationFrame(frame);
}

export function stopLive() {
  if (!LIVE.on) return;
  cancelAnimationFrame(LIVE.raf); clearVisuals();
  const svg = LIVE.svg!;
  svg.setAttribute("viewBox", LIVE.vb0.join(" "));
  svg.removeEventListener("pointerdown", dragStart); svg.removeEventListener("pointermove", dragMove);
  svg.removeEventListener("pointerup", dragEnd); svg.removeEventListener("pointercancel", dragEnd); svg.removeEventListener("lostpointercapture", dragEnd);
  svg.classList.remove("lv-dragging");
  Object.assign(LIVE, {on: false, svg: null, idx: null, c: null, env: null, drag: null});
  liveNodeId = null; liveDom.params.clear(); liveDom.readouts = []; liveDom.particles = []; liveDom.time = null;
  setLive({on: false, ui: null});
}

/** "what if…": Gemini changes the running experiment. */
export async function whatIf(question: string) {
  if (blockedReadOnly()) return;
  const id = liveNodeId, n = node(id); if (!n || !n.sim || get().live.loading) return toast("Still working…");
  const ok = alive();
  setLive({loading: true}); status("Thinking about “what if”…"); const typing = msgTyping();
  try {
    const env = LIVE.env!, C = LIVE.c!;
    const values: Record<string, number> = {}; C.ids.forEach(k => (values[k] = env[k])); C.spec.params.forEach(p => (values[p.id] = env[p.id]));
    const live = {...n.sim, params: n.sim.params.map(p => ({...p, value: env[p.id]}))};   // keep what the learner set on the sliders
    const r = await api.whatif({topic: get().topic, title: n.title, question, spec: live, parts: LIVE.idx!.list.map(P => P.key), values,
                                locked: !!n.explainer});
    if (!ok()) return;
    replaceMsg(typing, {t: "whatif", text: r.say});   // the server already appends the “Rebuild model” sentence and says when nothing changed
    if (sendsToRebuild(r, !!n.explainer)) patchNode(id!, {want: question.slice(0, 300)});   // the next plan is asked to include it
    if (!LIVE.on || liveNodeId !== id) return;   // stopped or moved on meanwhile: show the reply, do not speak it
    const prev = LIVE.c!.spec, vals: Record<string, number> = {}; prev.params.forEach(p => (vals[p.id] = LIVE.env![p.id]));
    try { loadSpec(r.spec, {keep: !r.restart, state: r.state}); }
    catch (e) {   // the running model was already taken apart: put the old one back, with the learner's slider values
      try { loadSpec(prev, {keep: true}); applyPreset(vals); } catch { stopLive(); }
      msgErr("That change could not be applied: " + (e as Error).message); return;
    }
    patchNode(id!, {sim: r.spec}); setPlaying(true);
    narrate(r.say);
  } catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not change the experiment: " + (e as Error).message); } }
  finally { if (ok()) { setLive({loading: false}); status(null); } }
}

/* ---------- experiments designed by Gemini ---------- */
export async function goExperiment(idea: string, said?: string) {
  idea = idea.trim(); if (!idea) return;
  if (get().busy || get().live.loading) return toast("Still working…");
  if (blockedReadOnly()) return;
  if (LIVE.on) stopLive();
  if (!get().topic) {   // an experiment from the start screen is a chat of its own
    await beginSession();
    set({topic: idea, nodes: {}, order: [], cur: null, messages: [], historyOpen: false}); msgNote("Experiment: " + idea);
    if (said && said.trim().toLowerCase() !== idea.toLowerCase()) msgUser(said);
  }
  const ok = alive();   // taken after beginSession: that started the new chat
  const parent = node(get().cur), ckey = "experiment:" + idea.toLowerCase();
  const known = parent?.children[ckey];
  if (known && node(known)?.svg) { navigate(known); return bringToLife(); }
  set({busy: true}); stopSpeak(); if (parent) holdZoom();
  status("Gemini is designing the experiment…"); const typing = msgTyping(); let id: string | null = null;
  try {
    const lvl = await api.experiment({topic: get().topic ?? "", path: titles(parent), idea, depth: get().depth, lens: lensOf(parent)});
    if (!ok()) return;
    id = nextId();
    addNode({id, parent: parent?.id ?? null, children: {}, via: "experiment", viaText: idea, state: "drawing", ...lvl});
    if (parent) setChild(parent.id, ckey, id);
    replaceMsg(typing, {t: "level", nodeId: id}); narrate(lvl.narration);
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    if (!ok()) return;
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    reveal(node(id)!, "in");
  } catch (e) {
    if (!ok()) return;
    removeMsg(typing); msgErr("Could not build the experiment: " + (e as Error).message); releaseZoom(); stopSpeak();
    if (id) { removeNode(id); if (parent) setChild(parent.id, ckey, null); }   // no half-built node left behind, as in go()
    id = null;
  }
  finally { if (ok()) { set({busy: false}); status(null); } }
  if (!ok()) return;
  const n = node(id); if (!n?.svg) return;
  if (n.engine === "generated") await verify(n.id); else verify(n.id);   // library diagrams are exact: check them in the background
  if (!ok()) return;
  setTimeout(() => { if (ok() && get().cur === n.id && !LIVE.on) bringToLife(); }, n.engine === "generated" ? 300 : 1300);   // let the zoom-in settle
}

export async function askExperiments() {
  if (get().busy) return toast("Still drawing…");
  if (blockedReadOnly()) return;
  const n = node(get().cur), typing = msgTyping(), ok = alive();
  let opts;
  try { opts = (await api.experiments({topic: get().topic || "", path: titles(n), lens: lensOf(n)})).options; }
  catch (e) { if (ok()) { removeMsg(typing); msgErr("Could not get experiments: " + (e as Error).message); } return; }
  if (!ok()) return;
  removeMsg(typing);
  if (!opts.length) { msgNote("No experiment ideas this time. Describe one yourself: “experiment: …”"); return; }
  addMsg({t: "experiments", items: opts});
}
