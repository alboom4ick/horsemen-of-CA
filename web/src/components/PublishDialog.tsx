import {useEffect, useRef, useState} from "react";
import {badgeDropped, badLevelIds, cleanTitle, guessSubject, MAX_TITLE, publishPayload, shareLink} from "../app/publish";
import {flushSave, setPublished, snapshot} from "../app/sessions";
import {api, ApiError} from "../lib/api";
import {badgeText, readToken} from "../lib/educator";
import {SUBJECTS, type Subject} from "../lib/types";
import {toast, useStore} from "../store/store";
import {loadEducator} from "./Educator";
import {Icon} from "./Icon";

const SUBJECT_LABEL: Record<Subject, string> = {biology: "Biology", chemistry: "Chemistry", physics: "Physics", earth: "Earth science", maths: "Maths", other: "Other"};

/** Top-bar entry; hidden in the shared view, disabled until the chat has a finished level. */
export function PublishButton() {
  const shared = useStore(s => s.shared), sessionId = useStore(s => s.sessionId), busy = useStore(s => s.busy);
  const ready = useStore(s => s.order.some(id => s.nodes[id]?.state === "done"));
  const published = useStore(s => !!s.sessions.find(x => x.id === s.sessionId)?.published);
  if (shared) return null;
  return (
    <button className={"tbtn" + (published ? " on" : "")} disabled={!sessionId || !ready || busy}
      title={published ? "Published: copy the link, update or unpublish" : "Publish this wonderflow: anyone with the link can open it"}
      onClick={() => useStore.setState({publishOpen: true})}>
      <Icon name="globe" />{published ? "Published" : "Publish"}
    </button>
  );
}

function explain(e: unknown): string {
  const m = (e as Error).message || "unknown error";
  if (e instanceof ApiError) {
    if (e.status === 400) return "The server refused this wonderflow: " + m;
    if (e.status === 413) return "Too big to publish: " + m;
    if (e.status === 429) return "Too many publishes from here — try again later.";
  }
  return "Couldn’t publish: " + m;
}

export function PublishDialog() {
  const open = useStore(s => s.publishOpen), sessionId = useStore(s => s.sessionId), topic = useStore(s => s.topic);
  const published = useStore(s => s.sessions.find(x => x.id === s.sessionId)?.published ?? null);
  const forkedFrom = useStore(s => s.forkedFrom), educator = useStore(s => s.educator);
  const [title, setTitle] = useState(""), [subject, setSubject] = useState<Subject>("other");
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), [lost, setLost] = useState(false);
  const [noBadge, setNoBadge] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!open) return;
    const snap = snapshot();
    setTitle(cleanTitle(published?.title || topic || ""));
    setSubject(published?.subject ?? (snap ? guessSubject(snap.data) : "other"));
    setErr(""); setLost(false); setNoBadge(false);
    setTimeout(() => input.current?.focus(), 0);
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!open || !sessionId) return null;
  const close = () => { if (!busy) useStore.setState({publishOpen: false}); };
  const link = published ? shareLink(location.origin, published.url) : "";

  const publish = async (asNew = false) => {
    setBusy(true); setErr(""); setLost(false); setNoBadge(false);
    const expected = !forkedFrom && educator?.status === "verified";
    try {
      await flushSave();
      const snap = snapshot();
      if (!snap) { setErr("Nothing to publish yet — wait until a picture is finished."); return; }
      const bad = badLevelIds(snap.data);
      if (bad.length) { setErr("This chat has a level id the server can’t accept (" + bad.slice(0, 3).join(", ") + "). Fork or recreate it to publish."); return; }
      const prev = asNew ? null : published;
      const r = await api.publish(publishPayload({data: snap.data, title, subject, published: prev, token: readToken(), forkedFrom}));
      const key = prev?.key ?? r.publisher_key;
      if (!key) { setErr("The server didn’t return a publisher key."); return; }
      await setPublished(sessionId, {id: r.id, url: r.url, key, title: cleanTitle(title), subject}, snap.meta);
      if (badgeDropped(expected, r)) {   // the server didn't accept this browser's educator token any more
        setNoBadge(true);
        void loadEducator();             // refresh the top-bar badge from the server
        toast(prev ? "Updated — without the verified badge" : "Published — without the verified badge");
      } else toast(prev ? "Updated — the link shows the new version" : "Published — anyone with the link can open it");
    } catch (e) {
      if (e instanceof ApiError && e.status === 403 && published && !asNew) { setLost(true); setErr("This browser can’t change the published copy any more (it may have been unpublished)."); }
      else setErr(explain(e));
    } finally { setBusy(false); }
  };
  const unpublish = async () => {
    if (!published) return;
    if (!window.confirm("Unpublish “" + (published.title || topic) + "”? The link stops working for everyone. Your chat stays here.")) return;
    setBusy(true); setErr("");
    try { await api.unpublish(published.id, published.key); await setPublished(sessionId, null); toast("Unpublished"); }
    catch (e) {
      if (e instanceof ApiError && e.status === 403) { await setPublished(sessionId, null); toast("It was already unpublished"); }
      else setErr("Couldn’t unpublish: " + (e as Error).message);
    } finally { setBusy(false); }
  };
  const copy = () => navigator.clipboard?.writeText(link).then(() => toast("Link copied"), () => toast("Copy failed — select the link"));

  return (
    <div className="vmodal" role="dialog" aria-modal="true" aria-labelledby="ptitle" onKeyDown={e => { if (e.key === "Escape") close(); }}
      onClick={e => { if (e.target === e.currentTarget) close(); }}>
      <div className="vcard pcard">
        <h3 id="ptitle">{published ? "Published wonderflow" : "Publish this wonderflow"}</h3>
        {published && (
          <div className="plink">
            <input readOnly value={link} onFocus={e => e.currentTarget.select()} aria-label="Link" />
            <button type="button" className="tbtn on" onClick={copy}>Copy</button>
          </div>
        )}
        <form onSubmit={e => { e.preventDefault(); if (!busy && cleanTitle(title)) publish(); }}>
          <p>{published ? "Change the title or subject, or publish what you added since. Everyone with the link sees the update."
            : "Anyone with the link can open it read-only and fork their own copy. The pictures, the map and the chat are shared."}</p>
          <label className="pfield"><span>Title</span>
            <input ref={input} value={title} maxLength={MAX_TITLE} onChange={e => setTitle(e.target.value)} required />
          </label>
          <label className="pfield"><span>Subject</span>
            <select value={subject} onChange={e => setSubject(e.target.value as Subject)}>
              {SUBJECTS.map(s => <option key={s} value={s}>{SUBJECT_LABEL[s]}</option>)}
            </select>
          </label>
          <p className="vnote">
            {forkedFrom ? "Forks are shown without a badge."
              : educator?.status === "verified" ? <>Shown with <span className="vbadge small">{badgeText(educator)}</span></>
              : "Shown without a badge. Verified educators get ✔ Verified with their institution."}
          </p>
          <div className="vrow">
            <button type="button" className="tbtn" onClick={close} disabled={busy}>{published ? "Close" : "Cancel"}</button>
            {published && <button type="button" className="tbtn danger" onClick={unpublish} disabled={busy}>Unpublish</button>}
            <button type="submit" className="tbtn on" disabled={busy || !cleanTitle(title)}>{busy ? "Working…" : published ? "Update" : "Publish"}</button>
          </div>
        </form>
        {noBadge && <p className="verr" role="alert">It was published without the ✔ Verified badge: this browser’s
          educator verification is no longer valid. Verify again, then press Update to add the badge.</p>}
        {err && <p className="verr" role="alert">{err}</p>}
        {lost && <div className="vrow"><button className="tbtn" disabled={busy} onClick={() => publish(true)}>Publish as a new link</button></div>}
      </div>
    </div>
  );
}
