import {useEffect, useMemo, useState} from "react";
import {approveProposal, planDrafts, proposeExplainer} from "../live/liveController";
import {canBuild, leaveOut, normalizeSkeleton, removeItem, type SkeletonList} from "../live/proposal";
import type {ExplainerSkeleton, SkeletonItem} from "../lib/types";
import {setDepth, toast, useStore} from "../store/store";
import {DEPTHS, depthLabel} from "./DepthSwitch";

/** Gemini's plan for the explainer: the learner trims it, then builds it. */
export function ProposalCard({msgId, nodeId, skeleton: raw, built}: {msgId?: number; nodeId: string; skeleton: ExplainerSkeleton; built?: boolean}) {
  const skeleton = useMemo(() => normalizeSkeleton(raw), [raw]);   // a malformed (or old autosaved) skeleton must not crash
  const [sk, setSk] = useState(skeleton);
  const [menu, setMenu] = useState(false);
  useEffect(() => setSk(skeleton), [skeleton]);
  useEffect(() => { if (msgId !== undefined) planDrafts.set(msgId, {of: raw, sk}); }, [msgId, raw, sk]);   // "build it" typed in the chat builds this
  const msg = useStore(s => (msgId === undefined ? undefined : s.messages.find(m => m.id === msgId)));
  const extra = msg && msg.t === "proposal" ? msg : undefined, superseded = !built && !!extra?.superseded, want = extra?.want;
  const loading = useStore(s => s.live.loading), cur = useStore(s => s.cur);
  const edit = !built && !superseded;
  const depth = skeleton.meta.depth || "moderate";
  const redo = (d: typeof depth) => {
    setMenu(false);
    if (cur !== nodeId) return toast("Go back to that level first");
    setDepth(d); proposeExplainer();
  };
  const list = (name: SkeletonList, title: string, items: SkeletonItem[]) => (
    <div className="pc-list">
      <div className="pc-cap">{title}</div>
      {items.length === 0 && <div className="pc-empty">None</div>}
      {items.map(x => (
        <div key={x.id} className="pc-item">
          <span className="pc-l">{x.label}</span>
          {name === "processes" && x.type && <span className="pc-tag">{x.type}</span>}
          {edit && name === "objects" && <button className="pc-out" title="Remove it and keep it out of the explainer" onClick={() => setSk(leaveOut(sk, x.id))}>leave out</button>}
          {edit && <button className="pc-x" title="Remove" onClick={() => setSk(removeItem(sk, name, x.id))}>✕</button>}
        </div>
      ))}
    </div>
  );
  return (
    <div className={"card proposal" + (superseded ? " old" : "")}>
      <div className="h">
        <span className="k">⚡</span>{built ? "Explainer built" : superseded ? "Earlier plan" : "Explainer plan"}
        <span className="sp" />
        <span className="pc-depth">
          <span className="chip-s">{depthLabel(depth)}</span>
          {edit && <button className="pc-link" onClick={() => setMenu(!menu)}>change</button>}
          {menu && (
            <span className="pc-menu">
              {DEPTHS.filter(([k]) => k !== depth).map(([k, label]) => <button key={k} onClick={() => redo(k)}>{label}</button>)}
            </span>
          )}
        </span>
      </div>
      <h3>{sk.meta.title}</h3>
      {want && <div className="pc-want"><b>You asked for:</b> {want}</div>}
      {edit && <div className="pc-help">Remove anything you don’t want, then press <b>Build it</b>.</div>}
      {superseded && <div className="pc-help">A newer plan below replaced this one.</div>}
      {sk.learning_goals.length > 0 && <ul className="pc-goals">{sk.learning_goals.map((g, i) => <li key={i}>{g}</li>)}</ul>}
      {list("objects", "Objects", sk.objects)}
      {list("processes", "Processes", sk.processes)}
      {list("controls", "Controls", sk.controls)}
      {sk.scope.excludes.length > 0 && <div className="pc-ro"><b>Left out:</b> {sk.scope.excludes.join(", ")}</div>}
      {sk.scope.simplifications.length > 0 && <div className="pc-ro"><b>Simplified:</b> {sk.scope.simplifications.join("; ")}</div>}
      {edit && (
        <div className="f">
          <button className="tbtn life" disabled={!canBuild(sk) || loading} title={canBuild(sk) ? "" : "Keep at least one object and one process"}
                  onClick={() => approveProposal(nodeId, sk, msgId)}>Build it</button>
          {sk !== skeleton && <button className="tbtn" disabled={loading} onClick={() => setSk(skeleton)}>Undo changes</button>}
          {!canBuild(sk) && <span className="badge">Keep at least one object and one process.</span>}
        </div>
      )}
    </div>
  );
}
