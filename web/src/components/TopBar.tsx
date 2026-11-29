import {navigate, restart, zoomOut} from "../app/controller";
import {voiceChanged} from "../engine/narrator";
import {chain, useStore} from "../store/store";
import {DepthSwitch} from "./DepthSwitch";
import {EducatorButton} from "./Educator";
import {Mark} from "./Brand";
import {Icon} from "./Icon";
import {PublishButton} from "./PublishDialog";

export function TopBar() {
  const cur = useStore(s => s.cur);
  const nodes = useStore(s => s.nodes);
  const voice = useStore(s => s.voice);
  const journeyOpen = useStore(s => s.journeyOpen);
  const shared = useStore(s => !!s.shared);
  const atRoot = !(cur && nodes[cur]?.parent);
  const crumbs = chain(cur ? nodes[cur] ?? null : null);
  return (
    <div className="top">
      <div className="brand"><div className="logo"><Mark /></div>wonderflow</div>
      <nav className="crumbs">
        {crumbs.map((n, i) => (
          <span key={n.id} style={{display: "contents"}}>
            {i > 0 && <span className="sep">›</span>}
            <button className={i === crumbs.length - 1 ? "cur" : ""} title={n.title} onClick={() => { if (n.id !== cur) navigate(n.id); }}>{n.title}</button>
          </span>
        ))}
      </nav>
      <span className="sp" />
      {!shared && <EducatorButton />}
      {!shared && <DepthSwitch />}
      <a className="tbtn" href="/verified" title="Browse wonderflows by verified educators">✔ <span>Verified</span></a>
      <PublishButton />
      <button className="tbtn" disabled={!cur || (shared && atRoot)} title="Zoom out to the previous level" onClick={zoomOut}><Icon name="zoomOut" />Zoom out</button>
      <button className={"tbtn" + (journeyOpen ? " on" : "")} title="Show or hide the journey map" onClick={() => useStore.setState({journeyOpen: !journeyOpen})}>
        <Icon name="journey" />Journey
      </button>
      <button className={"tbtn" + (voice ? " on" : "")} title="Narration on/off" onClick={() => { useStore.setState({voice: !voice}); voiceChanged(); }}>
        <Icon name="sound" /><span>Voice</span>
      </button>
      <button className="tbtn" title={shared ? "Leave the shared wonderflow and start your own" : "New topic"} onClick={restart}><Icon name="plus" />New topic</button>
    </div>
  );
}
