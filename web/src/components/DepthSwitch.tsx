import type {Depth} from "../lib/types";
import {setDepth, useStore} from "../store/store";

export const DEPTHS: [Depth, string][] = [["basic", "Basic"], ["moderate", "Moderate"], ["deep", "Deep research"]];
export const depthLabel = (d: Depth | undefined) => DEPTHS.find(([k]) => k === (d || "moderate"))![1];

/** Basic · Moderate · Deep research. Affects the next level and the next proposal, never the one on screen. */
export function DepthSwitch() {
  const depth = useStore(s => s.depth);
  return (
    <div className="depth" role="radiogroup" aria-label="Depth" title="How much detail the next level and the next explainer get">
      {DEPTHS.map(([k, label]) => (
        <button key={k} type="button" role="radio" aria-checked={depth === k} className={depth === k ? "on" : ""} onClick={() => setDepth(k)}>{label}</button>
      ))}
    </div>
  );
}
