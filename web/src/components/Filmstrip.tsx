import {memo} from "react";
import {navigate} from "../app/controller";
import {svgThumb} from "../lib/util";
import {chain, useStore} from "../store/store";
import {Icon} from "./Icon";

const Thumb = memo(function Thumb({svg}: {svg: string}) { return <img alt="" src={svgThumb(svg)} />; });

/** The way down to this picture as a strip of thumbnails; the map button opens the full journey map. */
export function Filmstrip() {
  const cur = useStore(s => s.cur), nodes = useStore(s => s.nodes), order = useStore(s => s.order);
  const liveOn = useStore(s => s.live.on), open = useStore(s => s.journeyOpen);
  if (!cur || liveOn) return null;
  const path = chain(nodes[cur] ?? null).filter(n => n.svg).slice(-5);
  return (
    <div className="strip">
      {path.map((n, i) => (
        <button key={n.id} className={"fr" + (n.id === cur ? " on" : "")} title={n.title} onClick={() => { if (n.id !== cur) navigate(n.id); }}>
          <Thumb svg={n.svg!} /><span>{String(i + 1 + Math.max(0, chain(nodes[cur] ?? null).filter(x => x.svg).length - 5)).padStart(2, "0")}</span>
        </button>
      ))}
      <button className={"fr map" + (open ? " on" : "")} title="Journey map" onClick={() => useStore.setState({journeyOpen: !open})}>
        <Icon name="journey" /><span>{order.length}</span>
      </button>
    </div>
  );
}
