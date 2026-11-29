// Chat history storage: IndexedDB in the browser (pictures are big; localStorage would overflow).
// "meta" holds the light list for the sidebar, "sessions" the full journeys.
import type {SessionData, SessionMeta} from "../app/sessions";

const DB = "deepzoom", VERSION = 1;
let dbp: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  if (!dbp) dbp = new Promise((ok, bad) => {
    const r = indexedDB.open(DB, VERSION);
    r.onupgradeneeded = () => {
      const db = r.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", {keyPath: "id"});
      if (!db.objectStoreNames.contains("sessions")) db.createObjectStore("sessions", {keyPath: "id"});
    };
    r.onsuccess = () => ok(r.result);
    r.onerror = () => bad(r.error);
  });
  return dbp;
}
function done(t: IDBTransaction): Promise<void> {
  return new Promise((ok, bad) => { t.oncomplete = () => ok(); t.onerror = () => bad(t.error); t.onabort = () => bad(t.error); });
}
function req<T>(r: IDBRequest<T>): Promise<T> {
  return new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
}

export const db = {
  async listMeta(): Promise<SessionMeta[]> {
    const t = (await open()).transaction("meta", "readonly");
    const all = await req(t.objectStore("meta").getAll() as IDBRequest<SessionMeta[]>);
    return all.sort((a, b) => b.updatedAt - a.updatedAt);
  },
  async get(id: string): Promise<SessionData | undefined> {
    const t = (await open()).transaction("sessions", "readonly");
    return req(t.objectStore("sessions").get(id) as IDBRequest<SessionData | undefined>);
  },
  async put(data: SessionData, meta: SessionMeta): Promise<void> {
    const t = (await open()).transaction(["sessions", "meta"], "readwrite");
    t.objectStore("sessions").put(data); t.objectStore("meta").put(meta);
    return done(t);
  },
  async putMeta(meta: SessionMeta): Promise<void> {
    const t = (await open()).transaction("meta", "readwrite");
    t.objectStore("meta").put(meta);
    return done(t);
  },
  async remove(id: string): Promise<void> {
    const t = (await open()).transaction(["sessions", "meta"], "readwrite");
    t.objectStore("sessions").delete(id); t.objectStore("meta").delete(id);
    return done(t);
  },
};
