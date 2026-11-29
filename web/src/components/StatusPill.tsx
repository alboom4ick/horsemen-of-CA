import {useEffect, useState} from "react";
import {useStore} from "../store/store";

const GLYPHS = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];

/** "Espresso is drawing …" pill with the Claude-style spinner and elapsed seconds. */
export function StatusPill() {
  const own = useStore(s => s.status), cur = useStore(s => s.cur);
  const status = own && (!own.owner || own.owner === cur) ? own : null;   // a redraw of another level is not news here
  const [i, setI] = useState(0);
  useEffect(() => {
    if (!status) return;
    const t = setInterval(() => setI(x => x + 1), 120);
    return () => clearInterval(t);
  }, [status]);
  const secs = status ? Math.floor((Date.now() - status.t0) / 1000) : 0;
  return (
    <div id="status" className={status ? "show" : ""}>
      <span className="g">{GLYPHS[i % GLYPHS.length]}</span><span className="s">{status?.text}</span><span className="t">{status ? secs + "s" : ""}</span>
    </div>
  );
}
