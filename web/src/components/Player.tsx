import {useEffect, useRef} from "react";
import {nextRate, onFrame, scrub, seekFrac, stepN, toggleN} from "../engine/narrator";
import {useStore} from "../store/store";

function fmtT(sec: number) { sec = Math.max(0, Math.round(sec)); return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2, "0"); }

/** Subtitles of the narrator: a new sentence softly rises in, and the word being spoken lights up (karaoke).
    Words are lit straight from the narrator's frames, so there is no React re-render per word. */
export function Subtitles() {
  const sub = useStore(s => s.sub);
  const line = useRef<HTMLSpanElement>(null);
  const words = sub ? sub.text.split(" ") : [];
  useEffect(() => onFrame(f => {
    const el = line.current; if (!el || !sub || f.chunk !== sub.text) return;
    let acc = 0;
    el.querySelectorAll<HTMLElement>("i").forEach((w, k) => {
      const start = acc; acc += words[k].length + 1;
      w.className = f.local >= acc ? "said" : f.local >= start ? "now" : "";
    });
  }), [sub]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div id="subs" className={sub ? "" : "off"}>
      <span key={sub?.n} ref={line} className={sub ? "in" : ""}>{words.map((w, k) => <i key={k}>{w + (k < words.length - 1 ? " " : "")}</i>)}</span>
    </div>
  );
}

/** Narrator player: play/pause, previous/next sentence, seek bar with sentence marks, time, speed.
    The seek bar is moved every frame by the narrator directly (no React re-render per frame). */
export function Player() {
  const p = useStore(s => s.player);
  const seek = useRef<HTMLInputElement>(null), time = useRef<HTMLSpanElement>(null), dragging = useRef(false);
  useEffect(() => onFrame(f => {
    const s = seek.current; if (!s) return;
    if (!dragging.current) s.value = String(Math.round(f.frac * 10000));
    s.style.setProperty("--f", f.frac * 100 + "%");
    if (time.current) time.current.textContent = fmtT(f.elapsed) + " / " + fmtT(f.duration);
  }), []);
  return (
    <div id="player" className={p.visible ? "" : "off"}>
      <button className="pb" title="Previous sentence (←)" onClick={() => stepN(-1)}>
        <svg viewBox="0 0 24 24"><path d="M6 5v14" /><path d="M19 5 9 12l10 7z" /></svg>
      </button>
      <button className="pb main pop" key={p.playing ? "pause" : "play"} title={(p.playing ? "Pause" : "Play") + " (Space)"} onClick={toggleN}>
        {p.playing
          ? <svg viewBox="0 0 24 24"><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
          : <svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z" /></svg>}
      </button>
      <button className="pb" title="Next sentence (→)" onClick={() => stepN(1)}>
        <svg viewBox="0 0 24 24"><path d="M18 5v14" /><path d="m5 5 10 7-10 7z" /></svg>
      </button>
      <div className="ptrack">
        <div className="pticks">{p.ticks.map((t, i) => <i key={i} style={{left: t * 100 + "%"}} />)}</div>
        <input ref={seek} type="range" id="pSeek" min={0} max={10000} defaultValue={0} aria-label="Narration position"
          onInput={e => { dragging.current = true; scrub(+(e.target as HTMLInputElement).value / 10000); }}
          onChange={() => {}}
          onPointerUp={e => { dragging.current = false; scrub(null); seekFrac(+(e.target as HTMLInputElement).value / 10000); }}
          onKeyUp={e => { if (dragging.current) { dragging.current = false; scrub(null); seekFrac(+(e.target as HTMLInputElement).value / 10000); } }} />
      </div>
      <span className="ptime" ref={time}>0:00 / 0:00</span>
      <button className="pb rate" title="Speed" onClick={nextRate}>{(p.rate === 1 ? "1" : String(p.rate)) + "×"}</button>
    </div>
  );
}
