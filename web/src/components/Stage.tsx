import {useEffect, useRef} from "react";
import {replay} from "../app/controller";
import {dom} from "../engine/dom";
import {bringToLife} from "../live/liveController";
import {useStore} from "../store/store";
import {Icon} from "./Icon";
import {LivePanel} from "./LivePanel";
import {Player, Subtitles} from "./Player";
import {StartScreen} from "./StartScreen";
import {Filmstrip} from "./Filmstrip";
import {StatusPill} from "./StatusPill";
import {SharedNotice} from "./SharedBanner";

/** The picture viewport. Picture layers are added and animated by engine/stage.ts inside `.layers`. */
export function Stage() {
  const vp = useRef<HTMLDivElement>(null), layers = useRef<HTMLDivElement>(null), tip = useRef<HTMLDivElement>(null);
  useEffect(() => { dom.vp = vp.current; dom.layers = layers.current; dom.tip = tip.current; }, []);
  const liveOn = useStore(s => s.live.on);
  const cur = useStore(s => s.cur);
  const shared = useStore(s => !!s.shared);
  const hasSim = useStore(s => !!(s.cur && s.nodes[s.cur]?.sim));   // shared view: LIVE runs only a model that was published
  return (
    <div id="vp" ref={vp} className={liveOn ? "live" : ""}>
      <div className="layers" ref={layers} style={{position: "absolute", inset: 0}} />
      {shared ? <SharedNotice /> : <StartScreen />}
      <StatusPill />
      <div className="stagebtns">
        <button className={"tbtn life" + (liveOn ? " on" : "")} hidden={!cur || (shared && !hasSim && !liveOn)} title="Turn this picture into a running simulation" onClick={() => bringToLife()}>
          ⚡<span>{liveOn ? "Exit live" : "Bring it to life"}</span>
        </button>
        <button className="tbtn ic" hidden={!cur || liveOn} title="Replay narration" aria-label="Replay narration" onClick={replay}><Icon name="replay" /></button>
      </div>
      <Subtitles />
      <Player />
      <div id="tip" ref={tip} />
      <div className="meta"><KindTag /><Hint /></div>
      <Filmstrip />
      <LivePanel />
    </div>
  );
}

function Hint() {
  const hint = useStore(s => s.hint);
  const hot = !!hint && hint.startsWith("Zoom into");
  return <div className={"hint" + (hot ? " hot" : "")}>{hint ?? ""}</div>;
}

/** "diagram · Espresso · ✓ checked" for the level on screen. */
function KindTag() {
  const n = useStore(s => (s.cur ? s.nodes[s.cur] : null));
  if (!n) return null;
  const v = n.verify;
  return (
    <div className="kindtag">
      <Icon name={n.picture_kind === "drawing" ? "pen" : "diagram"} />{n.picture_kind} · Espresso
      {v && v !== "pending" && (v.ok ? <> · <span className="ok">✓ checked</span></> : <> · <span className="warn">⚠ check flagged</span></>)}
    </div>
  );
}
