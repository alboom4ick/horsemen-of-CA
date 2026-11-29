import {useEffect, useRef, useState} from "react";
import {navigate, restart, zoomOut} from "../app/controller";
import {voiceChanged} from "../engine/narrator";
import {chain, useStore} from "../store/store";
import {DepthSwitch, depthLabel} from "./DepthSwitch";
import {EducatorButton} from "./Educator";
import {Mark} from "./Brand";
import {Icon} from "./Icon";
import {PublishButton} from "./PublishDialog";

/** Brand, the path you took (every step clickable), and one settings menu. The picture gets the rest of the screen. */
export function TopBar() {
  const cur = useStore(s => s.cur);
  const nodes = useStore(s => s.nodes);
  const shared = useStore(s => !!s.shared);   // a published wonderflow opened by link: read-only
  const atRoot = !(cur && nodes[cur]?.parent);
  const all = chain(cur ? nodes[cur] ?? null : null);
  // long paths: the start, "…", and the last three steps
  const crumbs = all.length > 5 ? [all[0], null, ...all.slice(-3)] : all;
  return (
    <div className="top">
      {shared
        ? <div className="brand"><div className="logo"><Mark /></div>wonderflow</div>
        : <button className="tbtn ic sb-menu" title="Chats" aria-label="Open chats" onClick={() => useStore.setState({historyOpen: true})}><Icon name="menu" /></button>}
      {!!cur && <button className="tbtn ic" disabled={shared && atRoot} title="Zoom out (Esc)" aria-label="Zoom out" onClick={zoomOut}><Icon name="zoomOut" /></button>}
      <nav className="crumbs" aria-label="Your path">
        {crumbs.map((n, i) => (
          <span key={n ? n.id : "gap"} className="crumb">
            {i > 0 && <Icon name="chevron" className="i sep" />}
            {n
              ? <button className={n.id === cur ? "cur" : ""} title={n.title} onClick={() => { if (n.id !== cur) navigate(n.id); }}>{n.title}</button>
              : <span className="gap">…</span>}
          </span>
        ))}
      </nav>
      <span className="sp" />
      {!shared && <EducatorButton />}
      <a className="tbtn" href="/verified" title="Browse wonderflows by verified educators">✔ <span>Verified</span></a>
      <PublishButton />
      <Settings shared={shared} />
      {shared && <button className="tbtn" title="Leave the shared wonderflow and start your own" onClick={restart}><Icon name="plus" /><span>New topic</span></button>}
    </div>
  );
}

function Settings({shared}: {shared: boolean}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const voice = useStore(s => s.voice), depth = useStore(s => s.depth), journeyOpen = useStore(s => s.journeyOpen);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } };
    document.addEventListener("pointerdown", away); document.addEventListener("keydown", esc, true);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc, true); };
  }, [open]);
  return (
    <div className="settings" ref={box}>
      <button className={"tbtn" + (open ? " on" : "")} aria-expanded={open} onClick={() => setOpen(!open)} title="Depth, voice and journey map">
        <Icon name="sliders" /><span>{depthLabel(depth)}</span><span className="dotsep">·</span><span>{voice ? "Voice on" : "Muted"}</span>
      </button>
      {open && (
        <div className="menu" role="dialog" aria-label="Settings">
          {!shared && <div className="row col"><span className="lab">Depth</span><DepthSwitch /></div>}
          <label className="row">
            <span className="lab">Narrator voice</span>
            <input type="checkbox" className="sw" checked={voice} onChange={() => { useStore.setState({voice: !voice}); voiceChanged(); }} />
          </label>
          <label className="row">
            <span className="lab">Journey map</span>
            <input type="checkbox" className="sw" checked={journeyOpen} onChange={() => useStore.setState({journeyOpen: !journeyOpen})} />
          </label>
          <div className="keys"><kbd>Space</kbd> pause <kbd>←</kbd><kbd>→</kbd> sentence <kbd>Esc</kbd> zoom out</div>
        </div>
      )}
    </div>
  );
}
