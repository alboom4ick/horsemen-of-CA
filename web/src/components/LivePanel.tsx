import {msgUser, useStore, toast} from "../store/store";
import {bringToLife, whatIf} from "../live/liveController";
import {applyPreset, LIVE, liveDom, registerPlot, resetAll, restartRun, setParam, setPlaying, setSpeed, stepOnce} from "../live/engine";
import {fmt} from "../lib/util";
import {REBUILD_LABEL} from "../live/proposal";
import {Icon} from "./Icon";
import type {LiveParamUi} from "../store/store";

/** Toggle / select / stepper. They register a `show` callback in liveDom (like sliders register their input),
    so setParam, presets and drags redraw them through syncParam. */
function WidgetParam({p}: {p: LiveParamUi}) {
  const opts = p.options, w = p.widget;
  const label = (v: number) => opts?.[Math.round(v)] ?? fmt(v);
  const bind = (show: (v: number) => void) => (el: HTMLElement | null) => {
    if (!el) return;
    const input = el as unknown as HTMLInputElement, output = el as unknown as HTMLOutputElement;
    liveDom.params.set(p.id, {input, output, show});
  };
  if (w === "toggle") {
    return (
      <label className="lv-p lv-w">
        <span>{p.label}</span>
        <input type="checkbox" defaultChecked={p.value >= 0.5} ref={bind(v => { const el = document.getElementById("lvw-" + p.id) as HTMLInputElement | null; if (el) el.checked = v >= 0.5; })}
          id={"lvw-" + p.id} onChange={e => setParam(p.id, e.target.checked ? 1 : 0)} />
      </label>
    );
  }
  if (w === "select") {
    return (
      <label className="lv-p lv-w">
        <span>{p.label}</span>
        <select id={"lvw-" + p.id} defaultValue={String(Math.round(p.value))} ref={bind(v => { const el = document.getElementById("lvw-" + p.id) as HTMLSelectElement | null; if (el) el.value = String(Math.round(v)); })}
          onChange={e => setParam(p.id, parseInt(e.target.value, 10))}>
          {(opts || []).map((o, i) => <option key={i} value={i}>{o}</option>)}
        </select>
      </label>
    );
  }
  // stepper
  const step = (d: number) => setParam(p.id, Math.round((LIVE.env?.[p.id] ?? p.value) + d));
  const show = (v: number) => {
    const r = document.getElementById("lvw-" + p.id); if (!r) return;
    const t = r.querySelector("span"), [a, b] = r.querySelectorAll("button");
    if (t) t.textContent = label(v);
    if (a) (a as HTMLButtonElement).disabled = Math.round(v) <= p.min;
    if (b) (b as HTMLButtonElement).disabled = Math.round(v) >= p.max;
  };
  return (
    <div className="lv-p lv-w">
      <span>{p.label}</span>
      <div className="lv-step" id={"lvw-" + p.id} ref={bind(show)}>
        <button type="button" aria-label="previous" disabled={Math.round(p.value) <= p.min} onClick={() => step(-1)}>◀</button>
        <span>{label(p.value)}</span>
        <button type="button" aria-label="next" disabled={Math.round(p.value) >= p.max} onClick={() => step(1)}>▶</button>
      </div>
    </div>
  );
}

const SPEEDS: [string, number][] = [["slow", 0.25], ["1×", 1], ["fast", 2]];

/** Side panel (sliders, readouts, challenge, "what if…") and bottom panel (controls, live plots) of LIVE mode.
    Fast-changing numbers are written by live/engine.ts into the elements registered here. */
export function LivePanel() {
  const live = useStore(s => s.live);
  const shared = useStore(s => !!s.shared);   // shared view: the model runs locally; what-if and rebuild need Gemini
  const ui = live.ui;
  if (!live.on || !ui) return <div id="live" hidden />;
  return (
    <div id="live">
      <div className="lv-side">
        <div className="lv-h"><span className="bolt">⚡</span><span>{ui.title}</span></div>
        <div className="lv-x">{ui.explain}</div>
        <div>
          {ui.params.map(p => p.widget && p.widget !== "slider" ? <WidgetParam key={p.id + ":" + p.min + ":" + p.max} p={p} /> : (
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
        {ui.presets.length > 0 && (
          <div className="lv-presets">
            {ui.presets.map(pr => <button key={pr.label} className="mini" onClick={() => applyPreset(pr.set)}>{pr.label}</button>)}
          </div>
        )}
        <div className="lv-read">
          {ui.readouts.map((r, i) => (
            <div key={r.id}><small>{r.label}</small><b ref={b => { liveDom.readouts[i] = b; }} /></div>
          ))}
        </div>
        {ui.particles?.length > 0 && (
          <div className="lv-legend">
            {ui.particles.map((p, i) => (
              <span key={i}><i style={{background: p.color}} />{p.label}<b ref={b => { liveDom.particles[i] = b; }} /></span>
            ))}
          </div>
        )}
        {ui.challenge && (
          <div className={"lv-chal" + (ui.challenge.solved ? " done" : "")}>
            <small>{ui.challenge.solved ? "✓ Challenge solved in " + ui.challenge.solvedIn.toFixed(1) + " s" : "Challenge"}</small>
            <span>{ui.challenge.goal}</span>
          </div>
        )}
        {!shared && ui.whatIf.length > 0 && <div className="lv-cap">Ask what if…</div>}
        {!shared && <div className="targets">
          {ui.whatIf.map(w => <button key={w} onClick={() => { if (useStore.getState().live.loading) return toast("Still working…"); msgUser(w); whatIf(w); }}>{w}</button>)}
        </div>}
        <div className="lv-foot">
          {!shared && <button className="mini" title="Ask Gemini to propose the explainer again" onClick={() => bringToLife(true)}>↻ {REBUILD_LABEL}</button>}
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
