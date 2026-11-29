import {useEffect, useState} from "react";
import {useStore} from "../store/store";
import {Icon} from "./Icon";

const GLYPHS = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];

/* While a level is being made, show the pipeline instead of a bare spinner: research -> drawing -> fact-check,
   each step credited to the model doing it. Statuses that are not about making a level stay a simple pill. */
type Step = 0 | 1 | 2;
function stepOf(text: string): Step | null {
  if (/drawing|espresso/i.test(text)) return 1;
  if (/sources|planning|thinking|zooming out|bigger picture/i.test(text)) return 0;
  return null;
}

export function StatusPill() {
  const own = useStore(s => s.status), cur = useStore(s => s.cur), tavily = useStore(s => s.tavily);
  const checking = useStore(s => (s.cur ? s.nodes[s.cur]?.verify === "pending" : false));
  const status = own && (!own.owner || own.owner === cur) ? own : null;   // a redraw of another level is not news here
  const [i, setI] = useState(0);
  const ticking = !!status || checking;
  useEffect(() => {
    if (!ticking) return;
    const t = setInterval(() => setI(x => x + 1), 120);
    return () => clearInterval(t);
  }, [ticking]);
  const secs = status ? Math.floor((Date.now() - status.t0) / 1000) : 0;
  const step: Step | null = status ? stepOf(status.text) : checking ? 2 : null;

  if (step === null) {
    return (
      <div id="status" className={status ? "show" : ""}>
        <span className="g">{GLYPHS[i % GLYPHS.length]}</span><span className="s">{status?.text}</span><span className="t">{status ? secs + "s" : ""}</span>
      </div>
    );
  }
  const steps: [string, string, string][] = [
    ["sources", tavily ? "Tavily" : "Gemini", tavily ? "Finding sources" : "Planning"],
    ["pen", "Espresso", "Drawing"],
    ["shield", "Gemini", "Fact-checking"],
  ];
  return (
    <div className={"steps show" + (status ? " big" : " small")} role="status" aria-live="polite">
      <div className="row">
        {steps.map(([icon, who, what], k) => (
          <div key={k} className={"st" + (k < step ? " done" : k === step ? " now" : "")}>
            <span className="ic">{k < step ? <Icon name="check" /> : <Icon name={icon} />}</span>
            <span className="tx"><b>{what}</b><small>{who}</small></span>
          </div>
        ))}
      </div>
      {status && <div className="sub"><span className="g">{GLYPHS[i % GLYPHS.length]}</span>{status.text}<span className="t">{secs}s</span></div>}
    </div>
  );
}
