/* ---------- narrator: voice + subtitles + player ----------
   One position (characters into the narration) drives everything: subtitles, the seek bar and the time.
   Gradium audio can seek anywhere; the browser voice restarts from the sentence you seek to; without voice we just read.
   The seek bar shows a smoothed position, so it glides between the voice's coarse updates. */
import {api} from "../lib/api";
import {useStore} from "../store/store";
import {clearSpoken, spokenAt} from "./spoken";

const CPS = 15.5;                        // characters per second at 1x, used when we have to estimate
export const RATES = [0.75, 1, 1.25, 1.5, 2];
type Mode = "wait" | "audio" | "tts" | "read";

const N = {
  text: "", parts: [] as string[], starts: [] as number[], total: 1, mode: "wait" as Mode,
  playing: false, ended: false, pos: 0, vis: 0, last: -1, lastT: 0,
  seg: 0, segT0: 0, segPos: 0, gotB: false, bPos: 0, bT: 0, aCT: 0, aT: 0,
  rate: 1, scrubbing: false,
};
let audio: HTMLAudioElement | null = null, speakId = 0, raf = 0;
try { N.rate = parseFloat(localStorage.getItem("dz-rate") || "") || 1; } catch { /* private mode */ }

/* per-frame listeners (the player updates its seek bar directly, outside React) */
export interface Frame { frac: number; elapsed: number; duration: number; }
const frameListeners = new Set<(f: Frame) => void>();
export function onFrame(cb: (f: Frame) => void) { frameListeners.add(cb); return () => { frameListeners.delete(cb); }; }

const set = useStore.setState;
let subN = 0;
function showSub(text: string | null) {
  const cur = useStore.getState().sub;
  if (!text) { if (cur) set({sub: null}); return; }
  if (cur?.text !== text) set({sub: {text, n: ++subN}});
}
function playerState(p: Partial<{visible: boolean; playing: boolean; ended: boolean; rate: number; ticks: number[]}>) {
  set(s => ({player: {...s.player, ...p}}));
}

export function chunks(text: string): string[] {
  const out: string[] = [];
  text.replace(/\s+/g, " ").trim().split(/(?<=[.!?])\s+/).forEach(sent => {
    const w = sent.split(" ");
    if (w.length <= 14) { out.push(sent); return; }
    const parts = sent.split(/(?<=[,;:—])\s+/); let cur = "";
    parts.forEach(p => { if ((cur + " " + p).trim().split(" ").length > 14 && cur) { out.push(cur.trim()); cur = p; } else cur = (cur + " " + p).trim(); });
    if (cur) out.push(cur.trim());
  });
  return out.flatMap(c => { const w = c.split(" "), r: string[] = []; for (let i = 0; i < w.length; i += 16) r.push(w.slice(i, i + 16).join(" ")); return r; });
}
function idxAt(pos: number): number { let i = 0; while (i + 1 < N.starts.length && N.starts[i + 1] <= pos) i++; return i; }

export function stopSpeak() {
  speakId++; cancelAnimationFrame(raf); showSub(null);
  if (audio) { audio.pause(); audio = null; }
  N.seg++; try { speechSynthesis.cancel(); } catch { /* none */ }
  N.playing = false; N.text = ""; clearSpoken();
  playerState({visible: false, playing: false});
}

/** Start fetching the voice early (while Espresso draws); pass the promise to narrate() later. */
export function prepareVoice(text: string | undefined): Promise<Blob | null> | null {
  const s = useStore.getState();
  if (!s.voice || !s.gradium || !text) return null;
  return api.tts(text);
}

export async function narrate(text: string | undefined, prepared?: Promise<Blob | null> | null, from = 0) {
  stopSpeak(); if (!text) return;
  const my = speakId;
  N.text = text; N.parts = chunks(text); N.starts = []; let acc = 0;
  N.parts.forEach(p => { N.starts.push(acc); acc += p.length + 1; });
  N.total = Math.max(1, acc); N.pos = N.vis = Math.min(from, N.total - 1); N.ended = false; N.last = -1; N.mode = "wait";
  N.playing = true; N.lastT = performance.now();
  playerState({visible: true, playing: true, ended: false, rate: N.rate, ticks: N.starts.slice(1).map(s => s / N.total)});
  showSub(N.parts[idxAt(N.pos)]);
  const loop = () => { if (my !== speakId) return; tick(); raf = requestAnimationFrame(loop); };
  raf = requestAnimationFrame(loop);
  const s = useStore.getState();
  if (s.voice && s.gradium) {
    try {
      const blob = await (prepared || prepareVoice(text));
      if (my !== speakId) return;
      if (blob) {
        const a = audio = new Audio(URL.createObjectURL(blob));
        a.playbackRate = N.rate; a.preservesPitch = true;
        a.onended = () => { if (my === speakId) endN(); };
        await new Promise<void>(r => { if (a.readyState >= 1) r(); else { a.onloadedmetadata = () => r(); setTimeout(r, 1500); } });
        if (my !== speakId) return;
        N.mode = "audio";
        if (isFinite(a.duration) && N.pos > 0) a.currentTime = N.pos / N.total * a.duration;
        if (N.playing) a.play().catch(() => {});
        return;
      }
    } catch { /* fall back to the browser voice */ }
    if (my !== speakId) return;
  }
  if (s.voice && "speechSynthesis" in window) { N.mode = "tts"; if (N.playing) speakFrom(N.pos); return; }
  N.mode = "read";
}

/** The browser voice cannot seek inside an utterance, so we speak from the start of the sentence at `pos`. */
function speakFrom(pos: number) {
  try { speechSynthesis.cancel(); } catch { /* none */ }
  const seg = ++N.seg, k = idxAt(pos), base = N.starts[k];
  N.pos = N.vis = N.bPos = base; N.segPos = base; N.segT0 = N.bT = performance.now(); N.gotB = false;
  const u = new SpeechSynthesisUtterance(N.parts.slice(k).join(" "));
  u.lang = "en-US"; u.rate = Math.min(2, 1.02 * N.rate);
  const fallback = () => { N.mode = "read"; N.pos = base; N.lastT = performance.now(); };  // no usable voice: keep reading
  u.onboundary = e => { if (seg !== N.seg) return; N.gotB = true; N.pos = N.bPos = base + e.charIndex; N.bT = performance.now(); };
  u.onend = () => { if (seg !== N.seg) return; if (performance.now() - N.segT0 < 400 && u.text.length > 20) fallback(); else endN(); };
  u.onerror = e => { if (seg === N.seg && e.error !== "interrupted" && e.error !== "canceled") fallback(); };
  try { speechSynthesis.speak(u); } catch { fallback(); }
}

function tick() {
  const now = performance.now(), dt = Math.min(0.1, (now - N.lastT) / 1000); N.lastT = now;
  const speed = CPS * N.rate;
  let target = N.pos;
  if (N.playing) {
    if (N.mode === "audio" && audio && isFinite(audio.duration) && audio.duration > 0) {
      // the browser reports audio time in steps: carry it forward between reports
      const ct = audio.currentTime; if (ct !== N.aCT) { N.aCT = ct; N.aT = now; }
      const t = audio.paused ? ct : Math.min(audio.duration, N.aCT + (now - N.aT) / 1000 * N.rate);
      N.pos = ct / audio.duration * N.total; target = t / audio.duration * N.total;
    } else if (N.mode === "read") { N.pos += speed * dt; target = N.pos; if (N.pos >= N.total) endN(); }
    else if (N.mode === "tts") {
      if (!N.gotB) { N.pos = Math.min(N.total - 1, N.segPos + speed * (now - N.segT0) / 1000); target = N.pos; }
      else target = Math.min(N.bPos + speed * (now - N.bT) / 1000, N.bPos + 30, N.total);  // glide between words
    }
  }
  // ease the visible position toward the target; far jumps (seek) snap
  if (Math.abs(target - N.vis) > N.total * 0.2) N.vis = target;
  else N.vis += (target - N.vis) * (1 - Math.exp(-dt / 0.12));
  if (N.scrubbing || N.ended) return;
  const i = idxAt(N.pos); if (i !== N.last) { N.last = i; showSub(N.parts[i]); }
  emit(N.vis); spokenAt(N.parts.join(" "), N.vis);
}
function durationS(): number { return N.mode === "audio" && audio && isFinite(audio.duration) ? audio.duration : N.total / CPS; }
function emit(pos: number) {
  const frac = Math.max(0, Math.min(1, pos / N.total)), duration = durationS();
  frameListeners.forEach(cb => cb({frac, elapsed: frac * duration, duration}));
}
function endN() {
  N.playing = false; N.ended = true; N.pos = N.vis = N.total;
  playerState({playing: false, ended: true}); emit(N.total);
  setTimeout(() => { if (N.ended) { showSub(null); clearSpoken(); } }, 1800);
}

export function playN() {
  if (!N.text) return;
  if (N.ended) { N.ended = false; N.pos = N.vis = 0; N.last = -1; }
  N.playing = true; N.lastT = performance.now();
  if (N.mode === "audio" && audio) { if (isFinite(audio.duration)) audio.currentTime = N.pos / N.total * audio.duration; audio.play().catch(() => {}); }
  else if (N.mode === "tts") speakFrom(N.pos);
  showSub(N.parts[idxAt(N.pos)]); playerState({playing: true, ended: false});
}
export function pauseN() {
  N.playing = false;
  if (N.mode === "audio" && audio) audio.pause();
  else if (N.mode === "tts") { N.seg++; try { speechSynthesis.cancel(); } catch { /* none */ } }
  playerState({playing: false});
}
export function toggleN() { if (N.playing) pauseN(); else playN(); }
export function seekN(pos: number) {
  if (!N.text) return;
  pos = Math.max(0, Math.min(N.total - 1, pos)); N.ended = false; N.pos = N.vis = pos; N.last = -1;
  if (N.mode === "audio" && audio && isFinite(audio.duration)) audio.currentTime = pos / N.total * audio.duration;
  else if (N.mode === "tts" && N.playing) speakFrom(pos);
  N.aCT = -1; showSub(N.parts[idxAt(N.pos)]); playerState({ended: false}); emit(N.vis);
}
export function seekFrac(f: number) { seekN(f * N.total); if (!N.playing) playN(); }
/** While dragging the seek bar: show the subtitle you would land on, without moving the voice. */
export function scrub(f: number | null) {
  if (f === null) { N.scrubbing = false; return; }
  N.scrubbing = true; const pos = f * N.total;
  showSub(N.parts[idxAt(Math.min(pos, N.total - 1))]);
  const duration = durationS(); frameListeners.forEach(cb => cb({frac: f, elapsed: f * duration, duration}));
}
/** Previous / next sentence; "previous" first goes back to the start of the current one. */
export function stepN(dir: -1 | 1) {
  if (!N.text) return;
  let i = idxAt(Math.min(N.pos, N.total - 1));
  if (dir < 0) { if (N.pos - N.starts[i] < CPS * N.rate * 1.2 && i > 0) i--; }
  else { if (i + 1 >= N.starts.length) return; i++; }
  seekN(N.starts[i]); if (!N.playing) playN();
}
export function setRate(r: number) {
  N.rate = r; try { localStorage.setItem("dz-rate", String(r)); } catch { /* private mode */ }
  if (audio) audio.playbackRate = r;
  if (N.mode === "tts" && N.playing) speakFrom(N.pos);
  playerState({rate: r});
}
export function nextRate() { setRate(RATES[(RATES.indexOf(N.rate) + 1) % RATES.length] || 1); }
export function hasNarration() { return !!N.text; }
/** Voice switched on/off: continue from the same place in the new mode. */
export function voiceChanged() {
  if (!N.text) return;
  const t = N.text, p = N.pos, playing = N.playing && !N.ended;
  narrate(t, null, p); if (!playing) pauseN();
}
export function initialRate() { return N.rate; }
