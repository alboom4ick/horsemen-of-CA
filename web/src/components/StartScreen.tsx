import {useEffect, useRef, useState} from "react";
import {startTopic} from "../app/controller";
import {goExperiment, LABS} from "../live/liveController";
import {useStore} from "../store/store";
import {openSession} from "../app/sessions";
import {ago} from "./History";
import {Glass, Wordmark} from "./Brand";
import {DepthSwitch} from "./DepthSwitch";
import {Icon} from "./Icon";
import {openIntro} from "./Intro";

const EXAMPLES = ["a volcano", "the human eye", "a smartphone", "a honeybee", "the Roman Colosseum", "a black hole", "a tree", "the Moon"];

export function StartScreen() {
  const started = useStore(s => s.started);
  const recent = useStore(s => s.sessions).slice(0, 4);
  const [topic, setTopic] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (!started) { setTopic(""); input.current?.focus(); } }, [started]);
  return (
    <div id="start" className={started ? "gone" : ""} inert={started}>
      <Glass />
      <button type="button" className="intro-open" onClick={openIntro}>▶ What is wonderflow?</button>
      <div className="wordmark"><Wordmark /></div>
      <h1>What do you want to explore?</h1>
      <p>Pick any topic. Click a label to zoom deeper, type “zoom in” for new directions, or ask anything — every answer becomes a new picture.</p>
      <form className="bigin" onSubmit={e => { e.preventDefault(); startTopic(topic); }}>
        <input ref={input} value={topic} onChange={e => setTopic(e.target.value)} placeholder="e.g. a volcano, the human eye, a smartphone…" autoComplete="off" />
        <button className="go">Explore <Icon name="arrowRight" /></button>
      </form>
      <a className="verified-link" href="/verified">✔ Verified wonderflows</a>
      <div className="depthline"><span>Depth</span><DepthSwitch /></div>
      <div className="examples">{EXAMPLES.map(x => <button key={x} className="chip" onClick={() => startTopic(x)}>{x}</button>)}</div>
      <div className="labline"><b>…or run an experiment.</b> Gemini designs it, Espresso draws it, you grab it and play.</div>
      <div className="examples labs">{LABS.map(x => <button key={x} className="chip lab" onClick={() => goExperiment(x)}>🧪 {x}</button>)}</div>
      {recent.length > 0 && (
        <div className="recent">
          <div className="labline"><b>Continue where you left off</b></div>
          <div className="examples" style={{marginTop: 0}}>
            {recent.map(x => (
              <button key={x.id} className="chip again" onClick={() => openSession(x.id)}>
                {x.kind === "experiment" ? "🧪 " : "↺ "}<b>{x.title}</b><small>{x.levels} lvl · {ago(x.updatedAt)}</small>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
