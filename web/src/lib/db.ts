// Chat history storage: IndexedDB in the browser (pictures are big; localStorage would overflow).
// "meta" holds the light list for the sidebar, "sessions" the full journeys.
import type {SessionData, SessionMeta} from "../app/sessions";

const DB = "deepzoom", VERSION = 1;
let dbp: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  if (dbp) return dbp;
  const p: Promise<IDBDatabase> = new Promise((ok, bad) => {
    const r = indexedDB.open(DB, VERSION);
    r.onupgradeneeded = () => {
      const db = r.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", {keyPath: "id"});
      if (!db.objectStoreNames.contains("sessions")) db.createObjectStore("sessions", {keyPath: "id"});
    };
    r.onsuccess = () => {
      const d = r.result;
      // the browser can close the connection under us (site data cleared, Safari losing its IndexedDB server): reopen next time
      d.onclose = () => { if (dbp === p) dbp = null; };
      d.onversionchange = () => { d.close(); if (dbp === p) dbp = null; };
      ok(d);
    };
    r.onerror = () => bad(r.error);
  });
  dbp = p;
  p.catch(() => { if (dbp === p) dbp = null; });   // a failed open is tried again by the next call, not cached for the page's life
  return p;
}
/** A transaction on the cached connection; if that connection was closed meanwhile (InvalidStateError), one retry on a fresh one. */
async function tx(stores: string[], mode: IDBTransactionMode): Promise<IDBTransaction> {
  const d = await open();
  try { return d.transaction(stores, mode); }
  catch (e) {
    if ((e as Error)?.name !== "InvalidStateError") throw e;
    dbp = null;   // closed without onclose firing (not every browser fires it): reopen once
    return (await open()).transaction(stores, mode);
  }
}
function done(t: IDBTransaction): Promise<void> {
  return new Promise((ok, bad) => { t.oncomplete = () => ok(); t.onerror = () => bad(t.error); t.onabort = () => bad(t.error); });
}
function req<T>(r: IDBRequest<T>): Promise<T> {
  return new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
}

export const db = {
  async listMeta(): Promise<SessionMeta[]> {
    const t = await tx(["meta"], "readonly");
    const all = await req(t.objectStore("meta").getAll() as IDBRequest<SessionMeta[]>);
    return all.sort((a, b) => b.updatedAt - a.updatedAt);
  },
  async get(id: string): Promise<SessionData | undefined> {
    const t = await tx(["sessions"], "readonly");
    return req(t.objectStore("sessions").get(id) as IDBRequest<SessionData | undefined>);
  },
  async put(data: SessionData, meta: SessionMeta): Promise<void> {
    const t = await tx(["sessions", "meta"], "readwrite");
    t.objectStore("sessions").put(data); t.objectStore("meta").put(meta);
    return done(t);
  },
  async putMeta(meta: SessionMeta): Promise<void> {
    const t = (await open()).transaction("meta", "readwrite");
    t.objectStore("meta").put(meta);
    return done(t);
  },
  async remove(id: string): Promise<void> {
    const t = await tx(["sessions", "meta"], "readwrite");
    t.objectStore("sessions").delete(id); t.objectStore("meta").delete(id);
    return done(t);
  },
};
