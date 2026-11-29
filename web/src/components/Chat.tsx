import {useEffect, useRef, useState} from "react";
import {levelNumber, navigate, pickOption, pickWider, send} from "../app/controller";
import {stopSpeak} from "../engine/narrator";
import {goExperiment} from "../live/liveController";
import type {Direction} from "../lib/types";
import {msgUser, toast, useStore, type Msg} from "../store/store";
import {Icon} from "./Icon";
import {History} from "./History";
import {ErrorBoundary} from "./ErrorBoundary";
import {ProposalCard} from "./ProposalCard";

const QUICK: [string, string][] = [["zoom in", "zoom in"], ["zoom out", "zoom out"], ["⚡ bring it to life", "bring it to life"], ["🧪 experiments", "experiments"], ["why is this important?", "Why is this important?"]];

export function Chat() {
  const messages = useStore(s => s.messages), model = useStore(s => s.model), gradium = useStore(s => s.gradium);
  const histOpen = useStore(s => s.historyOpen), nChats = useStore(s => s.sessions.length), topic = useStore(s => s.topic);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const b = box.current; if (b) b.scrollTop = b.scrollHeight; }, [messages, histOpen]);
  return (
    <aside>
      <div className="chead">
        <span className="ctitle" title={model ? (gradium ? "Gradium voice · " : "browser voice · ") + model : ""}>{histOpen ? "Chats" : topic || "Guide"}</span>
        <span className="sp" />
        <button className={"hbtn" + (histOpen ? " on" : "")} title="Chat history: switch between topics and experiments" onClick={() => useStore.setState({historyOpen: !histOpen})}>
          {histOpen ? <>← Back to chat</> : <><Icon name="journey" />Chats {nChats > 0 && <small>{nChats}</small>}</>}
        </button>
      </div>
      {histOpen ? <History /> : <div id="msgs" ref={box}>{messages.map(m => <ErrorBoundary key={m.id} what="message"><Message m={m} /></ErrorBoundary>)}</div>}
      <div className="qhelp">{QUICK.map(([label, q]) => <button key={q} onClick={() => send(q)}>{label}</button>)}</div>
      <Composer />
    </aside>
  );
}

function Message({m}: {m: Msg}) {
  switch (m.t) {
    case "user": return <div className="m-user">{m.text}</div>;
    case "note": return <div className="m-note">{m.text}</div>;
    case "err": return <div className="m-err">{m.text}</div>;
    case "typing": return <div className="card"><span className="typing"><i /><i /><i /></span></div>;
    case "whatif": return <div className="card"><div className="h"><span className="k">⚡</span>What if</div><div className="n">{m.text}</div></div>;
    case "level": return <LevelRow nodeId={m.nodeId} />;
    case "proposal": return <ProposalCard nodeId={m.nodeId} skeleton={m.skeleton} built={m.built} />;
    case "options": return <Options nodeId={m.nodeId} items={m.items} wider={m.wider} />;
    case "experiments":
      return (
        <div className="opts">
          {m.items.map(o => (
            <button key={o.title} className="opt" onClick={() => { msgUser("🧪 " + o.title); goExperiment(o.idea); }}>
              <span className="ic"><Icon name="flask" /></span><div><b>{o.title}</b><span>{o.teaser}</span></div>
            </button>
          ))}
        </div>
      );
  }
}

/** The story is told in subtitles; the chat keeps a compact, clickable row per level with Gemini's check. */
function LevelRow({nodeId}: {nodeId: string}) {
  const n = useStore(s => s.nodes[nodeId]), cur = useStore(s => s.cur);
  if (!n) return null;
  const v = n.verify;
  return (
    <button className="lvl" onClick={() => { if (n.id !== cur && n.svg) navigate(n.id); }}>
      <div className="r"><span className="k"><Icon name={n.picture_kind || "diagram"} /></span><b>{n.title}</b><small>level {levelNumber(n)}</small></div>
      {v === "pending" && <span className="badge vb">Fact-checking picture…</span>}
      {v && v !== "pending" && (v.ok
        ? <span className="badge vb ok"><Icon name="check" />Picture fact-checked by Gemini</span>
        : <span className="badge vb warn"><Icon name="warn" />Gemini flagged possible issues</span>)}
      {v && v !== "pending" && !v.ok && <ul className="issues">{v.issues.map((x, i) => <li key={i}>{x}</li>)}</ul>}
    </button>
  );
}

function Options({nodeId, items, wider}: {nodeId: string; items: Direction[]; wider?: boolean}) {
  const n = useStore(s => s.nodes[nodeId]);
  return (
    <div className={"opts" + (wider ? " wider" : "")}>
      {items.map(o => {
        const value = o.title + (o.teaser ? " — " + o.teaser : "");
        const seen = !wider && !!n?.children["option:" + value.toLowerCase()];
        return (
          <button key={o.title} className={"opt" + (seen ? " seen" : "")} onClick={() => (wider ? pickWider(nodeId, o) : pickOption(nodeId, o))}>
            <span className="ic"><Icon name={o.kind || "diagram"} /></span>
            <div><b>{wider ? "↖ " + o.title : o.title}</b><span>{o.teaser || ""}</span></div>
          </button>
        );
      })}
    </div>
  );
}

/* ---------- typing and speaking (browser speech recognition) ---------- */
type SR = {lang: string; interimResults: boolean; start(): void; stop(): void; onresult: (e: {results: ArrayLike<{0: {transcript: string}; isFinal: boolean}>}) => void; onend: () => void; onerror: () => void};
const SRClass = (window as unknown as {SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR}).SpeechRecognition
  || (window as unknown as {webkitSpeechRecognition?: new () => SR}).webkitSpeechRecognition;

function Composer() {
  const [text, setText] = useState("");
  const [rec, setRec] = useState<SR | null>(null);
  const submit = (t = text) => { if (!t.trim()) return; setText(""); send(t); };
  const mic = () => {
    if (rec) { rec.stop(); return; }
    if (!SRClass) return;
    stopSpeak();
    const r = new SRClass(); r.lang = "en-US"; r.interimResults = true;
    r.onresult = e => {
      const all = Array.from(e.results).map(x => x[0].transcript).join(""); setText(all);
      if (e.results[e.results.length - 1].isFinal) { r.stop(); submit(all); }
    };
    r.onend = () => setRec(null);
    r.onerror = () => toast("Microphone not available");
    setRec(r); r.start();
  };
  return (
    <form className="composer" onSubmit={e => { e.preventDefault(); submit(); }}>
      <input id="ta" value={text} onChange={e => setText(e.target.value)} placeholder="Ask anything, or type “zoom in”…" autoComplete="off" />
      {SRClass && <button type="button" className={"ib" + (rec ? " rec" : "")} title="Speak" onClick={mic}><Icon name="mic" /></button>}
      <button className="ib send" title="Send"><Icon name="send" /></button>
    </form>
  );
}

