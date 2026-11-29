import {useMemo, useState, type CSSProperties} from "react";
import {restart} from "../app/controller";
import {deleteSession, openSession, type SessionKind, type SessionMeta} from "../app/sessions";
import {useStore} from "../store/store";
import {Icon} from "./Icon";

type Tab = "all" | SessionKind;
const TABS: [Tab, string][] = [["all", "All"], ["explore", "Explore"], ["experiment", "Experiments"]];
// the open button fills the row and looks like the old clickable row (the row keeps its padding, hover and current styles)
const OPEN: CSSProperties = {display: "flex", alignItems: "center", gap: 10, flex: 1, minWidth: 0, border: 0, padding: 0, background: "transparent", textAlign: "left"};

export function ago(t: number): string {
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  return new Date(t).toLocaleDateString(undefined, {day: "numeric", month: "short"});
}
function group(t: number): string {
  const d = new Date(t), now = new Date(), day = 864e5;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return t >= start ? "Today" : t >= start - day ? "Yesterday" : d.getTime() >= start - 7 * day ? "Previous 7 days" : "Older";
}

/** Chat history: every topic and every experiment is its own chat. One click switches, nothing is lost. */
export function History() {
  const sessions = useStore(s => s.sessions), current = useStore(s => s.sessionId);
  const [tab, setTab] = useState<Tab>("all");
  const [q, setQ] = useState("");
  const [confirm, setConfirm] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);   // the delete button shows only on hover in CSS; a keyboard user must see it too
  const shown = useMemo(() => sessions.filter(x => (tab === "all" || x.kind === tab) && x.title.toLowerCase().includes(q.trim().toLowerCase())), [sessions, tab, q]);
  const count = (t: Tab) => sessions.filter(x => t === "all" || x.kind === t).length;
  let last = "";
  return (
    <div className="hist">
      <div className="hist-top">
        <button className="hist-new" onClick={() => restart()}><Icon name="plus" />New chat</button>
        <input className="hist-q" placeholder="Search chats" value={q} onChange={e => setQ(e.target.value)} />
        <div className="tabs hist-tabs">
          {TABS.map(([t, label]) => <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{label} <small>{count(t)}</small></button>)}
        </div>
      </div>
      <div className="hist-list">
        {!shown.length && <div className="hist-empty">{sessions.length ? "Nothing here." : "Your chats will appear here. Every topic and every experiment is saved automatically."}</div>}
        {shown.map((x: SessionMeta) => {
          const g = group(x.updatedAt), head = g !== last ? (last = g) : null;
          return (
            <div key={x.id}>
              {head && <div className="hist-group">{head}</div>}
              <div className={"hist-item" + (x.id === current ? " cur" : "")} title={x.title}>
                {/* a real button (keyboard and screen readers can open the chat); delete is its sibling, not nested inside */}
                <button type="button" style={OPEN} onClick={() => openSession(x.id)} aria-current={x.id === current ? "true" : undefined}>
                  <span className={"hist-ic " + x.kind}>{x.kind === "experiment" ? <Icon name="flask" /> : <Icon name="diagram" />}</span>
                  <span className="hist-t"><b>{x.title}</b><small>{x.levels} level{x.levels === 1 ? "" : "s"} · {ago(x.updatedAt)}</small></span>
                </button>
                <button type="button" className={"hist-del" + (confirm === x.id ? " sure" : "")} title="Delete chat" aria-label={"Delete chat " + x.title}
                  style={focused === x.id ? {opacity: 1} : undefined} onFocus={() => setFocused(x.id)} onBlur={() => setFocused(f => (f === x.id ? null : f))}
                  onClick={() => { if (confirm === x.id) { deleteSession(x.id); setConfirm(null); } else { setConfirm(x.id); setTimeout(() => setConfirm(c => (c === x.id ? null : c)), 2500); } }}>
                  {confirm === x.id ? "Delete?" : "×"}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
