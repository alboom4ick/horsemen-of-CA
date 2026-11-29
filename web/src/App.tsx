import {useEffect, useState} from "react";
import {welcome, zoomOut} from "./app/controller";
import {flushSave, loadHistory, openShared, startAutosave} from "./app/sessions";
import {isVerifiedPath, sharedPath} from "./app/publish";
import {hasNarration, stepN, toggleN} from "./engine/narrator";
import {api} from "./lib/api";
import {LIVE, setPlaying} from "./live/engine";
import {stopLive} from "./live/liveController";
import {useStore} from "./store/store";
import {Chat} from "./components/Chat";
import {ErrorBoundary} from "./components/ErrorBoundary";
import {loadEducator, VerifyDialog} from "./components/Educator";
import {Gallery} from "./components/Gallery";
import {Intro} from "./components/Intro";
import {Journey} from "./components/Journey";
import {Sidebar} from "./components/Sidebar";
import {Stage} from "./components/Stage";
import {TopBar} from "./components/TopBar";
import {PublishDialog} from "./components/PublishDialog";

export function App() {
  const verified = isVerifiedPath(window.location.pathname);   // /verified: the gallery over the stage
  useEffect(() => {
    const shared = sharedPath(window.location.pathname);   // /w/<id>: a published wonderflow, read-only
    if (shared) openShared(shared); else welcome();
    api.config().then(c => useStore.setState({gradium: c.gradium, stt: !!c.stt, tavily: !!c.tavily, model: c.model})).catch(() => {});
    loadHistory();
    loadEducator();
    const stop = startAutosave();
    const leave = () => { flushSave(); };
    window.addEventListener("pagehide", leave);
    // after a fork the URL is "/" without a reload; Back/Forward load whatever the URL then says
    const pop = () => { flushSave().finally(() => window.location.reload()); };
    window.addEventListener("popstate", pop);
    return () => { stop(); window.removeEventListener("pagehide", leave); window.removeEventListener("popstate", pop); };
  }, []);
  useShortcuts();
  // the start screen is just the box: the chat column appears once a topic or experiment begins
  const chatOn = useStore(s => !!s.shared || s.started || !!s.topic);
  const shared = useStore(s => !!s.shared);
  return (
    <>
      {!shared && <div style={{display: "contents"}} inert={verified}><Sidebar /></div>}
      <section className="stage" inert={verified}>
        <TopBar />
        <Stage />
        <Journey />
      </section>
      {chatOn && <div style={{display: "contents"}} inert={verified}><ErrorBoundary what="chat"><Chat /></ErrorBoundary></div>}
      <VerifyDialog />
      <PublishDialog />
      <Toast />
      {verified && <Gallery />}
      <Intro />
    </>
  );
}

function Toast() {
  const t = useStore(s => s.toast);
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!t) return;
    setShow(true); const h = setTimeout(() => setShow(false), 1800);
    return () => clearTimeout(h);
  }, [t]);
  return <div className={"toast" + (show ? " show" : "")}>{t?.text}</div>;
}

/** Esc: leave LIVE or zoom out. Space: pause LIVE, else the narrator. ←/→: previous/next sentence. */
function useShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (useStore.getState().introOpen) return;   // the intro handles its own keys
      const el = document.activeElement as HTMLElement | null, tag = el?.tagName || "";
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag);
      // Space on a focused control presses it (Build it, an option, New chat, the depth radios), never the narrator
      // only with keyboard focus: a button a mouse just clicked keeps focus in Chrome, and Space must still pause the narrator
      const control = !!el?.matches(":focus-visible")
        && (tag === "BUTTON" || tag === "A" || /^(button|radio|checkbox|switch|tab|menuitem|option|link)$/.test(el?.getAttribute("role") || ""));
      if (e.key === "Escape" && useStore.getState().cur && !typing) { if (LIVE.on) stopLive(); else zoomOut(); return; }
      if (typing) return;
      if (e.code === "Space" && control) return;
      if (e.code === "Space" && LIVE.on) { e.preventDefault(); setPlaying(!LIVE.playing); return; }
      if (LIVE.on || !hasNarration()) return;
      if (e.code === "Space") { e.preventDefault(); toggleN(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); stepN(-1); }
      else if (e.key === "ArrowRight") { e.preventDefault(); stepN(1); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
}
