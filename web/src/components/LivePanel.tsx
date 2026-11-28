import {msgUser, useStore} from "../store/store";
import {bringToLife, whatIf} from "../live/liveController";
import {liveDom, registerPlot, resetAll, restartRun, setParam, setPlaying, setSpeed, stepOnce} from "../live/engine";
import {fmt} from "../lib/util";
import {Icon} from "./Icon";

const SPEEDS: [string, number][] = [["slow", 0.25], ["1×", 1], ["fast", 2]];

/** Side panel (sliders, readouts, challenge, "what if…") and bottom panel (controls, live plots) of LIVE mode.
    Fast-changing numbers are written by live/engine.ts into the elements registered here. */
export function LivePanel() {
  const live = useStore(s => s.live);
  const ui = live.ui;
  if (!live.on || !ui) return <div id="live" hidden />;
  return (
    <div id="live">
      <div className="lv-side">
        <div className="lv-h"><span className="bolt">⚡</span><span>{ui.title}</span></div>
        <div className="lv-x">{ui.explain}</div>
        <div>
          {ui.params.map(p => (
            <label key={p.id + ":" + p.min + ":" + p.max} className="lv-p">
              <span>{p.label}</span>
              <output ref={o => { const r = liveDom.params.get(p.id); if (o) liveDom.params.set(p.id, {input: r?.input as HTMLInputElement, output: o}); }}>
                {fmt(p.value) + (p.unit ? " " + p.unit : "")}
              </output>
              <input type="range" min={p.min} max={p.max} step={(p.max - p.min) / 400 || 1} defaultValue={p.value}
                ref={i => { const r = liveDom.params.get(p.id); if (i) liveDom.params.set(p.id, {input: i, output: r?.output as HTMLOutputElement}); }}
                onInput={e => setParam(p.id, parseFloat((e.target as HTMLInputElement).value))} />
            </label>
          ))}
        </div>
        <div className="lv-read">
          {ui.readouts.map((r, i) => (
            <div key={r.id}><small>{r.label}</small><b ref={b => { liveDom.readouts[i] = b; }} /></div>
          ))}
        </div>
        {ui.challenge && (
          <div className={"lv-chal" + (ui.challenge.solved ? " done" : "")}>
            <small>{ui.challenge.solved ? "✓ Challenge solved in " + ui.challenge.solvedIn.toFixed(1) + " s" : "Challenge"}</small>
            <span>{ui.challenge.goal}</span>
          </div>
        )}
        {ui.whatIf.length > 0 && <div className="lv-cap">Ask what if…</div>}
        <div className="targets">
          {ui.whatIf.map(w => <button key={w} onClick={() => { msgUser(w); whatIf(w); }}>{w}</button>)}
        </div>
        <div className="lv-foot">
          <button className="mini" title="Ask Gemini to build the model again" onClick={() => bringToLife(true)}>↻ Rebuild model</button>
          <button className="mini" title="Sliders back to the original values" onClick={resetAll}>Reset all</button>
        </div>
      </div>
      <div className="lv-bottom">
        <div className="lv-ctl">
          <button className="ib" title="Restart from the beginning" onClick={restartRun}><Icon name="replay" /></button>
          <button className="ib send" title="Play / pause (space)" onClick={() => setPlaying(!live.playing)}><Icon name={live.playing ? "pause" : "play"} /></button>
          <button className="ib" title="One step forward" onClick={stepOnce}><Icon name="stepFwd" /></button>
          <div className="tabs">
            {SPEEDS.map(([label, s]) => <button key={label} className={live.speed === s ? "on" : ""} onClick={() => setSpeed(s)}>{label}</button>)}
          </div>
          <span className="lv-t" ref={t => { liveDom.time = t; }} /><span className="sp" /><span className="lv-tip">{ui.tip}</span>
        </div>
        <div className="lv-plots">
          {Array.from({length: ui.plots}, (_, i) => (
            <div key={i} className="lv-plot"><canvas ref={cv => registerPlot(i, cv)} /></div>
          ))}
        </div>
      </div>
    </div>
  );
}
