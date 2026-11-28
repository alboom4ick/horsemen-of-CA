/* ---------- LIVE: start / stop, "what if…", experiments designed by Gemini ---------- */
import {api} from "../lib/api";
import {toPng} from "../lib/util";
import {
  addMsg, addNode, msgErr, msgNote, msgTyping, nextId, node, patchNode, removeMsg, replaceMsg, setChild, status, titles, toast, useStore,
} from "../store/store";
import {narrate, stopSpeak} from "../engine/narrator";
import {currentSvg, hidePart, holdZoom, releaseZoom, reveal} from "../engine/stage";
import {navigate, verify} from "../app/controller";
import {beginSession} from "../app/sessions";
import {indexParts} from "./indexParts";
import {clearVisuals, dragEnd, dragMove, dragStart, frame, LIVE, liveDom, loadSpec, setPlaying} from "./engine";

const get = useStore.getState, set = useStore.setState;
function setLive(p: Partial<ReturnType<typeof get>["live"]>) { set(s => ({live: {...s.live, ...p}})); }

LIVE.say = text => narrate(text);
export const LABS = ["a simple pendulum", "a mass bouncing on a spring", "a block sliding down an incline", "a cannonball fired from a cliff", "a ball bouncing on the floor", "a see-saw with two weights"];
export function isLiveOn() { return LIVE.on; }
let liveNodeId: string | null = null;

export async function bringToLife(fresh = false) {
  const n = node(get().cur);
  if (!n?.svg) return toast("Pick a topic first");
  if (LIVE.on && !fresh) return stopLive();
  if (get().busy || get().live.loading) return toast("Still working…");
  const svg = currentSvg(); if (!svg) return;
  if (LIVE.on) stopLive();
  const idx = indexParts(svg);
  if (!idx.list.length) { msgErr("This picture has no separate vector parts to animate. Try a diagram."); return; }
  let sim = n.sim;
  if (!sim || fresh) {
    setLive({loading: true}); status("Gemini is working out how it moves…");
    try {
      const png = await toPng(n.svg).catch(() => "");
      sim = await api.simulate({topic: get().topic, title: n.title, narration: n.narration, brief: n.sim_brief || "", key: n.drawn || n.picture_prompt,
                                viewBox: svg.getAttribute("viewBox"), parts: idx.summary, png, fresh: !!fresh});
      patchNode(n.id, {sim});
    } catch (e) { msgErr("Could not bring it to life: " + (e as Error).message); return; }
    finally { setLive({loading: false}); status(null); }
  }
  if (get().cur !== n.id || currentSvg() !== svg) return;   // the learner moved on meanwhile
  const vb0 = (svg.getAttribute("viewBox") || "0 0 640 480").split(/[\s,]+/).map(Number);
  Object.assign(LIVE, {on: true, svg, idx, playing: true, drag: null, vb0, vb: vb0.slice()});
  liveNodeId = n.id;
  hidePart(svg);
  setLive({on: true, playing: true});
  try { loadSpec(sim!); } catch (e) { stopLive(); patchNode(n.id, {sim: null}); msgErr("The model could not be loaded: " + (e as Error).message); return; }
  svg.addEventListener("pointerdown", dragStart); svg.addEventListener("pointermove", dragMove);
  svg.addEventListener("pointerup", dragEnd); svg.addEventListener("pointercancel", dragEnd);
  msgNote("⚡ “" + (sim!.title || n.title) + "” is live — drag the highlighted parts, move the sliders, or ask “what if…”");
  LIVE.last = performance.now(); cancelAnimationFrame(LIVE.raf); LIVE.raf = requestAnimationFrame(frame);
}

export function stopLive() {
  if (!LIVE.on) return;
  cancelAnimationFrame(LIVE.raf); clearVisuals();
  const svg = LIVE.svg!;
  svg.setAttribute("viewBox", LIVE.vb0.join(" "));
  svg.removeEventListener("pointerdown", dragStart); svg.removeEventListener("pointermove", dragMove);
  svg.removeEventListener("pointerup", dragEnd); svg.removeEventListener("pointercancel", dragEnd); svg.classList.remove("lv-dragging");
  Object.assign(LIVE, {on: false, svg: null, idx: null, c: null, env: null, drag: null});
  liveNodeId = null; liveDom.params.clear(); liveDom.readouts = []; liveDom.time = null;
  setLive({on: false, ui: null});
}

/** "what if…": Gemini changes the running experiment. */
export async function whatIf(question: string) {
  const id = liveNodeId, n = node(id); if (!n || !n.sim || get().live.loading) return toast("Still working…");
  setLive({loading: true}); status("Thinking about “what if”…"); const typing = msgTyping();
  try {
    const env = LIVE.env!, C = LIVE.c!;
    const values: Record<string, number> = {}; C.ids.forEach(k => (values[k] = env[k])); C.spec.params.forEach(p => (values[p.id] = env[p.id]));
    const live = {...n.sim, params: n.sim.params.map(p => ({...p, value: env[p.id]}))};   // keep what the learner set on the sliders
    const r = await api.whatif({topic: get().topic, title: n.title, question, spec: live, parts: LIVE.idx!.list.map(P => P.key), values});
    replaceMsg(typing, {t: "whatif", text: r.say});
    if (LIVE.on && liveNodeId === id) { patchNode(id!, {sim: r.spec}); loadSpec(r.spec, {keep: !r.restart, state: r.state}); setPlaying(true); }
    narrate(r.say);
  } catch (e) { removeMsg(typing); msgErr("Could not change the experiment: " + (e as Error).message); }
  finally { setLive({loading: false}); status(null); }
}

/* ---------- experiments designed by Gemini ---------- */
export async function goExperiment(idea: string) {
  idea = idea.trim(); if (!idea) return;
  if (get().busy || get().live.loading) return toast("Still working…");
  if (LIVE.on) stopLive();
  if (!get().topic) {   // an experiment from the start screen is a chat of its own
    await beginSession();
    set({topic: idea, nodes: {}, order: [], cur: null, messages: [], historyOpen: false}); msgNote("Experiment: " + idea);
  }
  const parent = node(get().cur), ckey = "experiment:" + idea.toLowerCase();
  const known = parent?.children[ckey];
  if (known) { navigate(known); return bringToLife(); }
  set({busy: true}); stopSpeak(); if (parent) holdZoom();
  status("Gemini is designing the experiment…"); const typing = msgTyping(); let id: string | null = null;
  try {
    const lvl = await api.experiment({topic: get().topic ?? "", path: titles(parent), idea});
    id = nextId();
    addNode({id, parent: parent?.id ?? null, children: {}, via: "experiment", viaText: idea, state: "drawing", ...lvl});
    if (parent) setChild(parent.id, ckey, id);
    replaceMsg(typing, {t: "level", nodeId: id}); narrate(lvl.narration);
    status(`Espresso is drawing “${lvl.title}”…`);
    const d = await api.draw({prompt: lvl.picture_prompt, title: lvl.title, subject: lvl.subject, kind: lvl.picture_kind});
    patchNode(id, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, alt_prompt: d.alt_prompt, state: "done"});
    reveal(node(id)!, "in");
  } catch (e) { removeMsg(typing); msgErr("Could not build the experiment: " + (e as Error).message); releaseZoom(); stopSpeak(); id = null; }
  finally { set({busy: false}); status(null); }
  const n = node(id); if (!n?.svg) return;
  if (n.engine === "generated") await verify(n.id); else verify(n.id);   // library diagrams are exact: check them in the background
  setTimeout(() => { if (get().cur === n.id && !LIVE.on) bringToLife(); }, n.engine === "generated" ? 300 : 1300);   // let the zoom-in settle
}

export async function askExperiments() {
  if (get().busy) return toast("Still drawing…");
  const n = node(get().cur), typing = msgTyping();
  let opts;
  try { opts = (await api.experiments({topic: get().topic || "", path: titles(n)})).options; }
  catch (e) { removeMsg(typing); msgErr("Could not get experiments: " + (e as Error).message); return; }
  removeMsg(typing);
  if (!opts.length) { msgNote("No experiment ideas this time. Describe one yourself: “experiment: …”"); return; }
  addMsg({t: "experiments", items: opts});
}
