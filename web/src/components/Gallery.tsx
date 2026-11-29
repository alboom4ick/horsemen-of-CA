import {useCallback, useEffect, useRef, useState} from "react";
import {galleryQuery, secondsToMs} from "../app/publish";
import {api} from "../lib/api";
import type {GalleryCard} from "../lib/types";
import {SUBJECTS} from "../lib/types";
import {ago} from "./History";
import {DEPTHS, depthLabel} from "./DepthSwitch";

const SUBJECT_LABEL: Record<string, string> = {biology: "Biology", chemistry: "Chemistry", physics: "Physics", earth: "Earth & space", maths: "Maths", other: "Other"};

/** /verified: wonderflows published by verified educators. Full screen over the app; a card opens /w/<id>. */
export function Gallery() {
  const [subject, setSubject] = useState("");
  const [depth, setDepth] = useState("");
  const [items, setItems] = useState<GalleryCard[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const token = useRef(0);   // bumped on every request: only the latest one may write state
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => { back.current?.focus(); }, []);

  const load = useCallback(async (cursor: string, replace: boolean) => {
    const mine = ++token.current, stale = () => token.current !== mine;
    setLoading(true); setError("");
    try {
      const page = await api.gallery(galleryQuery({subject, depth, cursor}));
      if (stale()) return;
      setItems(old => (replace ? page.items : [...old, ...page.items])); setNext(page.next || null);
    } catch (e) {
      if (!stale()) setError(e instanceof Error ? e.message : "Could not load the gallery.");
    } finally { if (!stale()) setLoading(false); }
  }, [subject, depth]);

  useEffect(() => {
    setItems([]); setNext(null);
    load("", true);
    return () => { token.current++; };
  }, [load]);

  return (
    <div className="gallery" role="region" aria-label="Verified wonderflows">
      <div className="gal-top">
        <button ref={back} type="button" className="tbtn" onClick={() => window.location.assign("/")}>← Back</button>
        <h2>Verified wonderflows</h2>
        <span className="sp" />
        <label>Subject <select value={subject} onChange={e => setSubject(e.target.value)}>
          <option value="">All</option>{SUBJECTS.map(s => <option key={s} value={s}>{SUBJECT_LABEL[s]}</option>)}
        </select></label>
        <label>Depth <select value={depth} onChange={e => setDepth(e.target.value)}>
          <option value="">Any</option>{DEPTHS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select></label>
      </div>
      {error && <p className="gal-msg err">{error}</p>}
      {!error && !loading && items.length === 0 && (
        <p className="gal-msg">No verified wonderflows yet. Educators can verify with their work email and publish a wonderflow.</p>
      )}
      <div className="gal-grid">
        {items.map(c => {
          const ms = secondsToMs(c.published);
          return (
            <a key={c.id} className="gal-card" href={"/w/" + encodeURIComponent(c.id)}>
              <div className="gal-cover">{c.cover ? <img src={c.cover} alt="" loading="lazy" /> : null}</div>
              <b className="gal-title">{c.title}</b>
              <span className="gal-meta">{SUBJECT_LABEL[c.subject] ?? c.subject} · {depthLabel(c.depth)}</span>
              <span className="gal-foot">
                {c.institution && <span className="vbadge small">✔ {c.institution}</span>}
                {ms !== null && <small>{ago(ms)}</small>}
              </span>
            </a>
          );
        })}
      </div>
      {loading && <p className="gal-msg">Loading…</p>}
      {next && !loading && <button type="button" className="tbtn gal-more" onClick={() => load(next, false)}>Load more</button>}
    </div>
  );
}
