import {useEffect, useRef, useState} from "react";
import {startTopic} from "../app/controller";
import {goExperiment} from "../live/liveController";
import type {Depth} from "../lib/types";
import {setDepth, useStore} from "../store/store";
import {openSession} from "../app/sessions";
import {ago} from "./History";
import {Glass, Wordmark} from "./Brand";
import {DEPTHS} from "./DepthSwitch";
import {Icon} from "./Icon";
import {openIntro} from "./Intro";

/* Four ways in: three topics to explore and one experiment. Anything typed is sorted by Gemini (explore or
   experiment), so the box is the only thing a newcomer needs. */
const EXAMPLES: {text: string; lab?: boolean}[] = [
  {text: "a volcano"}, {text: "the human eye"}, {text: "a black hole"}, {text: "a simple pendulum", lab: true},
];

export function StartScreen() {
  const started = useStore(s => s.started);
  const last = useStore(s => s.sessions)[0];
  const depth = useStore(s => s.depth);
  const [topic, setTopic] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (!started) { setTopic(""); input.current?.focus(); } }, [started]);
  return (
    <div id="start" className={"minimal" + (started ? " gone" : "")} inert={started}>
      <Glass />
      <button type="button" className="intro-open" onClick={openIntro}>▶ What is wonderflow?</button>
      <div className="wordmark"><Wordmark /></div>
      <h1>What do you want to explore?</h1>
      <form className="bigin" onSubmit={e => { e.preventDefault(); startTopic(topic); }}>
        <input ref={input} value={topic} onChange={e => setTopic(e.target.value)} placeholder="A volcano, a car vs. air resistance…" autoComplete="off" aria-label="Topic or experiment" />
        <label className="depthsel" title="How much detail">
          <select value={depth} onChange={e => setDepth(e.target.value as Depth)} aria-label="Depth">
            {DEPTHS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          <Icon name="chevron" className="i dd" />
        </label>
        <button className="go">Explore <Icon name="arrowRight" /></button>
      </form>
      <div className="examples">
        {EXAMPLES.map(x => (
          <button key={x.text} className={"chip" + (x.lab ? " lab" : "")} onClick={() => (x.lab ? goExperiment(x.text) : startTopic(x.text, "explore"))}>
            {x.lab && <Icon name="flask" />}{x.text}
          </button>
        ))}
      </div>
      {last && (
        <div className="continue">
          <button className="again" onClick={() => openSession(last.id)}>
            <Icon name={last.kind === "experiment" ? "flask" : "replay"} />Continue: <b>{last.title}</b><small>{ago(last.updatedAt)}</small>
          </button>
          <button className="all" onClick={() => useStore.setState({historyOpen: true})}>All chats <Icon name="arrowRight" /></button>
        </div>
      )}
      <a className="verified-link" href="/verified">✔ Verified wonderflows by educators</a>
    </div>
  );
}
