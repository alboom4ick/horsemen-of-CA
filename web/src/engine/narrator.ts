/* ---------- narrator: voice + subtitles + player ----------
   One position (characters into the narration) drives everything: subtitles, the seek bar and the time.
   Gradium audio can seek anywhere; the browser voice speaks one subtitle chunk per utterance and restarts from the chunk
   you seek to; without voice we just read. If a voice fails or goes quiet we fall back (audio -> browser voice -> read).
   A voice blocked for lack of a tap (autoplay rules, iOS speech) is not a failure: a Play click tries it again.
   The seek bar shows a smoothed position, so it glides between the voice's coarse updates. */
import {api} from "../lib/api";
import {useStore} from "../store/store";
import {clearSpoken, spokenAt} from "./spoken";

const CPS = 15.5;                        // characters per second at 1x, used when we have to estimate
export const RATES = [0.75, 1, 1.25, 1.5, 2];
type Mode = "wait" | "audio" | "tts" | "read";

const N = {
  text: "", joined: "", parts: [] as string[], starts: [] as number[], total: 1, mode: "wait" as Mode,
  playing: false, ended: false, pos: 0, vis: 0, last: -1, lastT: 0,
  seg: 0, segT0: 0, segPos: 0, segEnd: 0, gotB: false, bPos: 0, bT: 0, aCT: 0, aT: 0, ttsSeen: 0,
  rate: 1, scrubbing: false, voiceFailed: false,   // voiceFailed: the browser voice gave up and we read silently
};
// `utter` keeps the utterance being spoken reachable, so its onend cannot be garbage-collected away
let audio: HTMLAudioElement | null = null, audioUrl = "", utter: SpeechSynthesisUtterance | null = null, speakId = 0, raf = 0;
try { N.rate = parseFloat(localStorage.getItem("dz-rate") || "") || 1; } catch { /* private mode */ }
if (typeof window !== "undefined") window.addEventListener("pagehide", () => { try { speechSynthesis.cancel(); } catch { /* none */ } });

/* per-frame listeners (the player updates its seek bar directly, outside React) */
export interface Frame { frac: number; elapsed: number; duration: number; chunk: string; local: number; }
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
/** Positions are characters into parts.join(" "): chunk k starts at starts[k]; total counts one space after the last chunk. */
export function layout(text: string): {parts: string[]; starts: number[]; total: number} {
  const parts = chunks(text), starts: number[] = []; let acc = 0;
  parts.forEach(p => { starts.push(acc); acc += p.length + 1; });
  return {parts, starts, total: Math.max(1, acc)};
}
export function indexAt(starts: number[], pos: number): number { let i = 0; while (i + 1 < starts.length && starts[i + 1] <= pos) i++; return i; }
function idxAt(pos: number): number { return indexAt(N.starts, pos); }

/** Let go of the Gradium audio element and its blob URL (1-3 MB of WAV each). */
function dropAudio() {
  if (audio) {
    const a = audio; audio = null;
    a.onended = a.onerror = a.onloadedmetadata = null; a.pause(); a.removeAttribute("src");
    try { a.load(); } catch { /* none */ }
  }
  if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl = ""; }
}

export function stopSpeak() {
  speakId++; cancelAnimationFrame(raf); raf = 0; showSub(null);
  dropAudio();
  N.seg++; utter = null; try { speechSynthesis.cancel(); } catch { /* none */ }
  N.playing = false; N.text = ""; clearSpoken();
  playerState({visible: false, playing: false});
}

/** The last few narrations' audio, so going back to a level or Replay does not fetch (and pay for) the same speech again. */
const voiceCache = new Map<string, Blob>();
function rememberVoice(text: string, b: Blob) {
  voiceCache.delete(text); voiceCache.set(text, b);
  for (const k of voiceCache.keys()) { if (voiceCache.size <= 4) break; voiceCache.delete(k); }
}

/** Start fetching the voice early (while Espresso draws); pass the promise to narrate() later. */
export function prepareVoice(text: string | undefined): Promise<Blob | null> | null {
  const s = useStore.getState();
  if (!s.voice || !s.gradium || !text) return null;
  const hit = voiceCache.get(text); if (hit) return Promise.resolve(hit);
  return api.tts(text).then(b => { if (b && b.size) rememberVoice(text, b); return b; });
}

export async function narrate(text: string | undefined, prepared?: Promise<Blob | null> | null, from = 0) {
  stopSpeak(); if (!text) return;
  const my = speakId, L = layout(text);
  N.text = text; N.parts = L.parts; N.starts = L.starts; N.total = L.total; N.joined = L.parts.join(" ");
  N.pos = N.vis = Math.min(from, N.total - 1); N.ended = false; N.last = -1; N.mode = "wait"; N.voiceFailed = false;
  N.playing = true; N.lastT = performance.now();
  playerState({visible: true, playing: true, ended: false, rate: N.rate, ticks: N.starts.slice(1).map(s => s / N.total)});
  showSub(N.parts[idxAt(N.pos)]);
  ensureLoop();
  const s = useStore.getState();
  if (s.voice && s.gradium) {
    try {
      const blob = await (prepared || prepareVoice(text));
      if (my !== speakId) return;
      if (blob) {
        const url = URL.createObjectURL(blob), a = new Audio(url);
        audio = a; audioUrl = url;
        a.playbackRate = N.rate; a.preservesPitch = true;
        a.onended = () => { if (my === speakId && audio === a) endN(); };
        a.onerror = () => audioFailed(my, a, true);   // not audio we can decode: now or later
        await new Promise<void>(r => { if (a.readyState >= 1) r(); else { a.onloadedmetadata = () => r(); setTimeout(r, 1500); } });
        if (my !== speakId || audio !== a) return;    // moved on, or already fell back
        N.mode = "audio";
        if (isFinite(a.duration) && N.pos > 0) a.currentTime = N.pos / N.total * a.duration;
        if (N.playing) playAudio(a);
        return;
      }
    } catch { /* fall back to the browser voice */ }
    if (my !== speakId) return;
  }
  startVoice();
}

/** The browser voice if we may speak, else silent reading, from N.pos. */
function startVoice() {
  if (useStore.getState().voice && typeof speechSynthesis !== "undefined") { N.mode = "tts"; if (N.playing) speakFrom(N.pos); return; }
  N.mode = "read"; N.lastT = performance.now();
}
function playAudio(a: HTMLAudioElement) {
  const my = speakId;
  a.play().catch((e: unknown) => {
    const n = (e as DOMException)?.name;
    if (n === "AbortError") return;   // paused meanwhile
    // autoplay refused (Safari: narration starts after awaits, outside the tap): keep the paid-for audio and show Play,
    // whose click calls play() inside a gesture
    if (n === "NotAllowedError") { if (my === speakId && audio === a) { N.playing = false; playerState({playing: false}); } return; }
    audioFailed(my, a, false);
  });
}
/** Gradium audio cannot be decoded (`bad`) or cannot be played: go on from the same place with the browser voice. */
function audioFailed(my: number, a: HTMLAudioElement, bad: boolean) {
  if (my !== speakId || audio !== a) return;
  if (bad) voiceCache.delete(N.text);
  dropAudio(); startVoice();
}

/** The browser voice cannot seek inside an utterance, so we speak from the start of the chunk at `pos`. */
function speakFrom(pos: number) {
  try { speechSynthesis.cancel(); } catch { /* none */ }
  speakChunk(idxAt(pos));
}
/** One utterance per subtitle chunk (5-16 words): long utterances get cut off by some voices without an onend, and each
    onend moves the subtitles exactly. tick() watches for a voice that goes quiet anyway. */
function speakChunk(k: number) {
  const seg = ++N.seg, base = N.starts[k], text = N.parts[k];
  N.pos = N.vis = N.bPos = N.segPos = base; N.segEnd = base + text.length; N.segT0 = N.bT = N.ttsSeen = performance.now(); N.gotB = false;
  const u = utter = new SpeechSynthesisUtterance(text);
  u.lang = "en-US"; u.rate = Math.min(2, 1.02 * N.rate);
  u.onboundary = e => { if (seg !== N.seg) return; N.gotB = true; N.pos = N.bPos = base + e.charIndex; N.bT = performance.now(); };
  u.onend = () => {
    if (seg !== N.seg || utter !== u) return;
    if (performance.now() - N.segT0 < 400 && text.length > 20) toRead(base);   // ended at once: no usable voice
    else if (k + 1 < N.parts.length) speakChunk(k + 1);
    else endN();
  };
  u.onerror = e => { if (seg === N.seg && e.error !== "interrupted" && e.error !== "canceled") toRead(base); };
  try { speechSynthesis.speak(u); } catch { toRead(base); }
}
/** No usable voice: keep reading silently from `pos`. The next Play click tries the voice again (see playN). */
function toRead(pos: number) {
  N.seg++; utter = null; try { speechSynthesis.cancel(); } catch { /* none */ }
  N.mode = "read"; N.pos = pos; N.lastT = performance.now(); N.voiceFailed = true;
}

/** The frame loop runs only while something moves: narration playing, or the seek bar still gliding to where it paused. */
function ensureLoop() { if (!raf && N.text) raf = requestAnimationFrame(frame); }
function frame() {
  raf = 0; tick();
  if (N.text && (N.playing || Math.abs(N.vis - N.pos) > 0.5)) raf = requestAnimationFrame(frame);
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
      if (!N.gotB) { N.pos = Math.min(N.segEnd, N.segPos + speed * (now - N.segT0) / 1000); target = N.pos; }
      else target = Math.min(N.bPos + speed * (now - N.bT) / 1000, N.bPos + 30, N.segEnd);  // glide between words
      // watchdog: a voice that goes quiet (or never starts, as iOS does without a tap) and sends no onend/onerror
      let busy = false; try { busy = speechSynthesis.speaking || speechSynthesis.pending; } catch { /* none */ }
      if (busy) N.ttsSeen = now;
      if (now - N.ttsSeen > 1500 || now - N.segT0 > 4000 + 3000 * (N.segEnd - N.segPos) / speed) toRead(N.pos);
    }
  }
  // ease the visible position toward the target; far jumps (seek) snap
  if (Math.abs(target - N.vis) > N.total * 0.2) N.vis = target;
  else N.vis += (target - N.vis) * (1 - Math.exp(-dt / 0.12));
  if (N.scrubbing || N.ended) return;
  const i = idxAt(N.pos); if (i !== N.last) { N.last = i; showSub(N.parts[i]); }
  emit(N.vis); spokenAt(N.joined, N.vis);
}
function durationS(): number { return N.mode === "audio" && audio && isFinite(audio.duration) ? audio.duration : N.total / CPS; }
function emit(pos: number) {
  const frac = Math.max(0, Math.min(1, pos / N.total)), duration = durationS();
  const k = N.parts.length ? idxAt(pos) : 0, chunk = N.parts[k] || "", local = pos - (N.starts[k] || 0);
  frameListeners.forEach(cb => cb({frac, elapsed: frac * duration, duration, chunk, local}));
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
  if (N.mode === "audio" && audio) { if (isFinite(audio.duration)) audio.currentTime = N.pos / N.total * audio.duration; playAudio(audio); }
  else if (N.mode === "tts") speakFrom(N.pos);
  // the voice gave up (iOS ignores speak() outside a tap): try it again, now inside this click
  else if (N.mode === "read" && N.voiceFailed && useStore.getState().voice && typeof speechSynthesis !== "undefined") { N.voiceFailed = false; N.mode = "tts"; speakFrom(N.pos); }
  showSub(N.parts[idxAt(N.pos)]); playerState({playing: true, ended: false}); ensureLoop();
}
export function pauseN() {
  N.playing = false;
  if (N.mode === "audio" && audio) audio.pause();
  else if (N.mode === "tts") { N.seg++; utter = null; try { speechSynthesis.cancel(); } catch { /* none */ } }
  playerState({playing: false});
}
export function toggleN() { if (N.playing) pauseN(); else playN(); }
export function seekN(pos: number) {
  if (!N.text) return;
  pos = Math.max(0, Math.min(N.total - 1, pos)); N.ended = false; N.pos = N.vis = pos; N.last = -1;
  if (N.mode === "audio" && audio && isFinite(audio.duration)) audio.currentTime = pos / N.total * audio.duration;
  else if (N.mode === "tts" && N.playing) speakFrom(pos);
  N.aCT = -1; showSub(N.parts[idxAt(N.pos)]); playerState({ended: false}); emit(N.vis); ensureLoop();
}
export function seekFrac(f: number) { seekN(f * N.total); if (!N.playing) playN(); }
/** While dragging the seek bar: show the subtitle you would land on, without moving the voice. */
export function scrub(f: number | null) {
  if (f === null) { N.scrubbing = false; return; }
  N.scrubbing = true; const pos = f * N.total;
  showSub(N.parts[idxAt(Math.min(pos, N.total - 1))]);
  const duration = durationS(), k = idxAt(Math.min(pos, N.total - 1));
  frameListeners.forEach(cb => cb({frac: f, elapsed: f * duration, duration, chunk: N.parts[k] || "", local: pos - (N.starts[k] || 0)}));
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
