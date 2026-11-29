import {useCallback, useEffect, useRef, useState} from "react";
import {useStore} from "../store/store";
import {Mark} from "./Brand";
import what from "../assets/intro-what.webp";
import fields from "../assets/intro-fields.webp";
import howto from "../assets/how-to.mp4";
import poster from "../assets/how-to-poster.jpg";

/* First-visit intro: the app blurs and a story window explains what wonderflow is (what, who it is for), then shows a
   one-minute video of how to use it. Three dots switch slides; picture slides advance on their own like stories,
   holding the picture pauses, the video slide plays to its end. Reopened from the start screen. */
const SEEN = "wf.intro.seen";
const IMAGE_MS = 7000;

type Slide = {kind: "image"; src: string; alt: string; eyebrow: string; title: string; body: string}
  | {kind: "video"; eyebrow: string; title: string; body: string};
const SLIDES: Slide[] = [
  {kind: "image", src: what, alt: "A teacher shows a wonderflow simulation of a cannonball on the classroom screen",
   eyebrow: "What is wonderflow", title: "Every textbook picture is frozen. We unfroze them.",
   body: "Explore any topic one labelled picture at a time: click a label to zoom deeper, ask anything, and bring any picture to life as a running simulation you can grab."},
  {kind: "image", src: fields, alt: "wonderflow in education, on a classroom screen, and in research, in a library",
   eyebrow: "Who it is for", title: "For classrooms and for curious minds.",
   body: "Teachers show a law in motion on the big screen. Students and researchers zoom from the whole into the details, ask “what if…”, and see the answer move."},
  {kind: "video", eyebrow: "How it works · 1 minute", title: "Type a topic. Click to zoom. Press ⚡ to bring it to life.",
   body: "Gemini plans every level and fact-checks every picture, Espresso draws it, and the picture becomes a simulation you can drag, tune and question."},
];

export function openIntro() { useStore.setState({introOpen: true}); }

export function Intro() {
  const open = useStore(s => s.introOpen), started = useStore(s => s.started);
  const [i, setI] = useState(0), [paused, setPaused] = useState(false), [progress, setProgress] = useState(0);
  const video = useRef<HTMLVideoElement>(null), card = useRef<HTMLDivElement>(null), opener = useRef<Element | null>(null);
  const held = useRef(0);   // when the picture was pressed: a tap goes on, a hold only pauses
  const reduce = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // the first visit opens it once; later it is opened from the start screen
  useEffect(() => {
    let seen = true; try { seen = !!localStorage.getItem(SEEN); } catch { /* private mode: show it */ seen = false; }
    if (!seen && !started) useStore.setState({introOpen: true});
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const close = useCallback(() => {
    try { localStorage.setItem(SEEN, "1"); } catch { /* ignore */ }
    video.current?.pause();
    useStore.setState({introOpen: false});
    (opener.current as HTMLElement | null)?.focus?.();
  }, []);
  const go = useCallback((n: number) => { setI(Math.max(0, Math.min(SLIDES.length - 1, n))); setProgress(0); setPaused(false); }, []);

  useEffect(() => {
    if (!open) return;
    opener.current = document.activeElement; setI(0); setProgress(0); setPaused(false);
    requestAnimationFrame(() => card.current?.focus());
  }, [open]);

  // picture slides advance on their own (not with reduced motion), the video reports its own progress
  const slide = SLIDES[i];
  useEffect(() => {
    if (!open || slide.kind !== "image" || paused || reduce) return;
    const t0 = performance.now() - progress * IMAGE_MS;
    let raf = 0;
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / IMAGE_MS); setProgress(p);
      if (p >= 1) go(i + 1); else raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [open, i, paused, reduce]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const v = video.current; if (!v) return;
    if (open && slide.kind === "video") { v.currentTime = 0; v.play().catch(() => setPaused(true)); } else v.pause();
  }, [open, i]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === "ArrowRight") { e.preventDefault(); go(i + 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); }
      else if (e.key === "Tab") {   // keep focus inside the window
        const f = [...(card.current?.querySelectorAll<HTMLElement>("button, video[controls]") ?? [])];
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, i, close, go]);

  if (!open) return null;
  const last = i === SLIDES.length - 1;
  return (
    <div className="intro-back" onPointerDown={e => { if (e.target === e.currentTarget) close(); }}>
      <div className="intro" role="dialog" aria-modal="true" aria-labelledby="intro-title" ref={card} tabIndex={-1}>
        <div className="intro-media">
          <div className="intro-bars" aria-hidden="true">
            {SLIDES.map((_, k) => <span key={k}><i style={{transform: `scaleX(${k < i ? 1 : k === i ? progress : 0})`}} /></span>)}
          </div>
          <button className="intro-x" type="button" aria-label="Close the introduction" onClick={close}>×</button>
          {SLIDES.map((s, k) => s.kind === "image"
            ? <img key={k} className={"intro-pic" + (k === i ? " on" : "")} src={s.src} alt={k === i ? s.alt : ""} aria-hidden={k !== i}
                draggable={false} />
            : <video key={k} ref={video} className={"intro-pic" + (k === i ? " on" : "")} src={howto} poster={poster} muted playsInline
                controls={k === i} preload="metadata" aria-label="How to use wonderflow, a one-minute screen recording"
                onTimeUpdate={e => { const v = e.currentTarget; if (k === i && v.duration) setProgress(v.currentTime / v.duration); }}
                onEnded={() => setProgress(1)} />)}
          {slide.kind === "image" && <>
            <button className="intro-tap prev" type="button" tabIndex={-1} aria-hidden="true" onClick={() => go(i - 1)} />
            <button className="intro-tap next" type="button" tabIndex={-1} aria-hidden="true"
              onClick={() => { if (performance.now() - held.current < 350) go(i + 1); }}
              onPointerDown={() => { held.current = performance.now(); setPaused(true); }}
              onPointerUp={() => setPaused(false)} onPointerLeave={() => setPaused(false)} />
          </>}
        </div>
        <div className="intro-text">
          <div className="intro-eyebrow"><span className="intro-mark"><Mark /></span>{slide.eyebrow}</div>
          <h2 id="intro-title">{slide.title}</h2>
          <p>{slide.body}</p>
        </div>
        <div className="intro-foot">
          <button className="intro-skip" type="button" onClick={close}>{last ? "" : "Skip"}</button>
          <div className="intro-dots" role="tablist" aria-label="Introduction slides">
            {SLIDES.map((s, k) => (
              <button key={k} type="button" role="tab" aria-selected={k === i} aria-label={s.eyebrow} className={k === i ? "on" : ""}
                onClick={() => go(k)} />
            ))}
          </div>
          {last
            ? <button className="intro-go" type="button" onClick={close}>Start exploring →</button>
            : <button className="intro-next" type="button" onClick={() => go(i + 1)}>Next →</button>}
        </div>
      </div>
    </div>
  );
}
