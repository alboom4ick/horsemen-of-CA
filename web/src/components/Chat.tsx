import {useEffect, useRef, useState, type ReactNode} from "react";
import {levelNumber, navigate, pickOption, pickWider, send} from "../app/controller";
import {stopSpeak} from "../engine/narrator";
import {meta} from "../engine/parts";
import {currentSvg} from "../engine/stage";
import {api} from "../lib/api";
import {record, type Recording} from "../lib/recorder";
import {goExperiment} from "../live/liveController";
import type {Direction} from "../lib/types";
import {msgUser, toast, useStore, type Msg} from "../store/store";
import {Icon} from "./Icon";
import {ErrorBoundary} from "./ErrorBoundary";
import {AuthorBadge} from "./Educator";
import {ProposalCard} from "./ProposalCard";
import {ForkedFrom, SharedBanner} from "./SharedBanner";

const QUICK: [string, string][] = [["zoom in", "zoom in"], ["zoom out", "zoom out"], ["⚡ bring it to life", "bring it to life"], ["🧪 experiments", "experiments"], ["why is this important?", "Why is this important?"]];

export function Chat() {
  const messages = useStore(s => s.messages), model = useStore(s => s.model), gradium = useStore(s => s.gradium);
  const topic = useStore(s => s.topic), shared = useStore(s => s.shared), forkedFrom = useStore(s => s.forkedFrom);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const b = box.current; if (b) b.scrollTop = b.scrollHeight; }, [messages]);
  return (
    <aside className="chat">
      <div className="chead">
        <span className="ctitle" title={model ? (gradium ? "Gradium voice · " : "browser voice · ") + model : ""}>{shared ? shared.title || "Shared wonderflow" : topic || "Guide"}</span>
        {!shared && topic && (forkedFrom ? <ForkedFrom from={forkedFrom} /> : <AuthorBadge />)}
      </div>
      <div id="msgs" ref={box}>{messages.map(m => <ErrorBoundary key={m.id} what="message"><Message m={m} /></ErrorBoundary>)}</div>
      {shared ? <SharedBanner /> : <>
        {/* before a topic only the experiments button makes sense: the others need a picture */}
        <div className="qhelp">{QUICK.filter(([, q]) => topic || q === "experiments").map(([label, q]) => <button key={q} onClick={() => send(q)}>{label}</button>)}</div>
        <Composer />
      </>}
    </aside>
  );
}

function Message({m}: {m: Msg}) {
  switch (m.t) {
    case "user": return <div className="m-user">{m.text}</div>;
    case "note": return <div className="m-note">{m.text}</div>;
    case "err": return <ErrNote text={m.text} />;
    case "typing": return <div className="card"><span className="typing"><i /><i /><i /></span></div>;
    case "whatif": return <div className="card"><div className="h"><span className="k">⚡</span>What if</div><div className="n">{m.text}</div></div>;
    case "level": return <LevelRow nodeId={m.nodeId} />;
    case "proposal": return <ProposalCard msgId={m.id} nodeId={m.nodeId} skeleton={m.skeleton} built={m.built} />;
    case "options": return <Options nodeId={m.nodeId} items={m.items} wider={m.wider} />;
    case "experiments":
      return (
        <div className="opts">
          {m.items.map(o => (
            <button key={o.title} className="opt" onClick={() => {
              const s = useStore.getState(); if (s.busy || s.live.loading) return toast("Still working…");   // before the bubble
              if (!s.shared) msgUser("🧪 " + o.title);
              goExperiment(o.idea);   // blocked in the shared view (read-only toast)
            }}>
              <span className="ic"><Icon name="flask" /></span><div><b>{o.title}</b><span>{o.teaser}</span></div>
            </button>
          ))}
        </div>
      );
  }
}

/** A quiet, collapsed-by-default notice: one gray line, the details open on click. Clicks inside never reach the row under it. */
function Fold({label, children}: {label: string; children?: ReactNode}) {
  if (!children) return <div className="fold"><div className="fold-head"><Icon name="info" />{label}</div></div>;
  return (
    <details className="fold" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
      <summary className="fold-head"><Icon name="info" />{label}<Icon name="chevron" className="i fold-chev" /></summary>
      <div className="fold-body">{children}</div>
    </details>
  );
}

/** "Something went wrong: <the server's message>": the head stays visible, the technical part folds away. */
function ErrNote({text}: {text: string}) {
  const i = text.indexOf(": ");
  const head = i > 0 && i < 60 ? text.slice(0, i) : text, detail = i > 0 && i < 60 ? text.slice(i + 2) : "";
  return <div className="m-err"><Fold label={head}>{detail ? <p>{detail}</p> : null}</Fold></div>;
}

/** The story is told in subtitles; the chat keeps a compact, clickable row per level with Gemini's check. */
function host(url: string): string {
  try { return new URL(url).hostname.replace(/^(www|en|m)\./, ""); } catch { return url; }
}

function LevelRow({nodeId}: {nodeId: string}) {
  const n = useStore(s => s.nodes[nodeId]), cur = useStore(s => s.cur);
  if (!n) return null;
  const v = n.verify;
  const open = () => { if (n.id !== cur && n.svg) navigate(n.id); };
  return (
    <div className="lvl" role="button" tabIndex={0} onClick={open} onKeyDown={e => { if (e.key === "Enter") open(); }}>
      <div className="r"><span className="k"><Icon name={n.picture_kind || "diagram"} /></span><b>{n.title}</b><small>level {levelNumber(n)}</small></div>
      {v === "pending" && <span className="badge vb">Fact-checking picture…</span>}
      {v && v !== "pending" && (v.ok
        ? <span className="badge vb ok"><Icon name="check" />Picture fact-checked by Gemini</span>
        : <Fold label={v.issues.length ? `Gemini flagged ${v.issues.length} possible issue${v.issues.length === 1 ? "" : "s"}` : "Gemini flagged possible issues"}>
            {!!v.issues.length && <ul className="issues">{v.issues.map((x, i) => <li key={i}>{x}</li>)}</ul>}
          </Fold>)}
      {!!n.sources?.length && (
        <div className="srcs"><Icon name="globe" />Sources:
          {n.sources.map(s => (
            <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer" title={s.title} onClick={e => e.stopPropagation()}>{host(s.url)}</a>
          ))}
        </div>
      )}
    </div>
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

/** Words Gradium should expect: the labels in the picture on screen, plus our commands. */
function sttWords(): string[] {
  const svg = currentSvg(), out = new Set(["zoom", "experiment", "experiments", "Deep"]);
  if (svg) meta(svg).labels.forEach(l => l.label.split(/[^\p{L}\p{N}'-]+/u).forEach(w => { if (w.length > 2) out.add(w); }));
  return [...out].slice(0, 120);
}

function Composer() {
  const [text, setText] = useState("");
  const [rec, setRec] = useState<SR | null>(null);
  const [g, setG] = useState<"idle" | "listening" | "transcribing">("idle");   // Gradium microphone
  const recording = useRef<Recording | null>(null), level = useRef<HTMLSpanElement>(null);
  const stt = useStore(s => s.stt);
  // refused (still drawing): the text stays in the box, a spoken question included, so nothing is lost
  const submit = (t = text) => { if (!t.trim()) return; if (send(t)) setText(""); else setText(t); };
  const finish = async () => {
    const r = recording.current; if (!r) return;
    recording.current = null; setG("transcribing");
    try {
      const audio = await r.stop();
      if (!audio) { toast("Didn’t hear anything — try again"); return; }
      const said = (await api.stt(audio, sttWords())).trim();
      if (said) submit(said); else toast("Couldn’t make that out — try again");
    } catch (e) { toast("Speech recognition failed: " + (e as Error).message); }
    finally { setG("idle"); }
  };
  useEffect(() => () => recording.current?.cancel(), []);
  const mic = async () => {
    if (stt) {
      if (g === "listening") { finish(); return; }
      if (g !== "idle") return;
      stopSpeak();
      try {
        recording.current = await record({
          onLevel: v => { if (level.current) level.current.style.transform = `scale(${1 + v * 0.6})`; },
          onAutoStop: () => { finish(); },
        });
        setG("listening");
      } catch { toast("Microphone not available — allow it in the browser"); }
      return;
    }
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
      <input id="ta" value={text} onChange={e => setText(e.target.value)} autoComplete="off" disabled={g !== "idle"}
        placeholder={g === "listening" ? "Listening… ask your question (Gradium)" : g === "transcribing" ? "Gradium is writing it down…" : "Ask anything, or type “zoom in”…"} />
      {(stt || SRClass) && (
        <button type="button" className={"ib" + (rec || g === "listening" ? " rec" : "") + (g === "transcribing" ? " busy" : "")}
          title={stt ? (g === "listening" ? "Stop and send" : "Speak (Gradium)") : "Speak"} onClick={mic}>
          {g === "listening" && <span className="lvl-ring" ref={level} />}<Icon name="mic" />
        </button>
      )}
      <button className="ib send" title="Send"><Icon name="send" /></button>
    </form>
  );
}

