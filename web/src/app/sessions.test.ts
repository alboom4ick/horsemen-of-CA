import {beforeEach, describe, expect, it, vi} from "vitest";
import type {LevelNode} from "../lib/types";
import type {SessionData, SessionMeta} from "./sessions";

// IndexedDB, the stage, audio and LIVE are mocked; the store, the guard and sessions.ts itself are real
const m = vi.hoisted(() => ({db: {put: vi.fn(), get: vi.fn(), remove: vi.fn(), listMeta: vi.fn()}, flow: vi.fn()}));
vi.mock("../lib/api", () => ({abortAll: vi.fn(), api: {flow: m.flow}}));
vi.mock("../lib/db", () => ({db: m.db}));
vi.mock("../engine/narrator", () => ({stopSpeak: vi.fn()}));
vi.mock("../engine/stage", () => ({clearLayers: vi.fn(), reveal: vi.fn()}));
vi.mock("../live/liveController", () => ({stopLive: vi.fn()}));

import {beginSession, deleteSession, flushSave, forkShared, openSession, openShared, startAutosave} from "./sessions";
import {alive} from "./guard";
import {msgNote, status, useStore} from "../store/store";
import {reveal} from "../engine/stage";
import {abortAll} from "../lib/api";

const level = (id: string): LevelNode => ({id, parent: null, children: {}, via: "start", title: "Eye", state: "done", svg: "<svg/>"});
const saved = (id: string): SessionData => ({id, topic: "the eye", nodes: {n1: level("n1")}, order: ["n1"], cur: "n1", seq: 1,
                                              messages: [{id: 1, t: "note", text: "Topic: the eye"}, {id: 2, t: "level", nodeId: "n1"}]});
const meta = (id: string, updatedAt: number): SessionMeta => ({id, title: "the eye", kind: "explore", createdAt: 1000, updatedAt, levels: 1});
const tick = () => new Promise(r => setTimeout(r, 0));

let unsub: (() => void) | null = null;
beforeEach(async () => {
  vi.stubGlobal("window", globalThis);   // autosave uses window.setTimeout; the tests run in node
  unsub?.(); unsub = startAutosave();
  vi.clearAllMocks();
  vi.mocked(reveal).mockImplementation(n => useStore.setState({cur: n.id}));   // what stageHooks.onShown does, synchronously
  m.db.put.mockReset().mockResolvedValue(undefined);
  m.db.get.mockReset().mockImplementation(async (id: string) => saved(id));
  m.db.remove.mockReset().mockResolvedValue(undefined);
  useStore.setState({sessionId: null, topic: null, nodes: {}, order: [], cur: null, messages: [], busy: false, status: null, toast: null,
                     sessions: [meta("old", 1000), meta("other", 2000)], live: {on: false, loading: false, playing: true, speed: 1, ui: null}});
  await openSession("old");   // a clean chat, just opened
  m.db.put.mockClear(); vi.mocked(abortAll).mockClear();
});

describe("saving only what changed", () => {
  it("opening a chat, a pagehide flush and leaving it again do not re-save it or bump its time", async () => {
    vi.useFakeTimers();
    try {
      expect(useStore.getState().cur).toBe("n1");
      await flushSave();   // pagehide
      await vi.advanceTimersByTimeAsync(2000);   // no autosave either
      await openSession("other");   // leaving "old" flushes it
      await vi.advanceTimersByTimeAsync(2000);
      expect(m.db.put).not.toHaveBeenCalled();
      expect(useStore.getState().sessions.find(x => x.id === "old")!.updatedAt).toBe(1000);
    } finally { vi.useRealTimers(); }
  });
  it("a real change after opening is saved, with a new time", async () => {
    msgNote("Zoomed out to Eye");
    await flushSave();
    expect(m.db.put).toHaveBeenCalledTimes(1);
    const [data, saveMeta] = m.db.put.mock.calls[0] as [SessionData, SessionMeta];
    expect(data.messages.at(-1)).toMatchObject({t: "note", text: "Zoomed out to Eye"});
    expect(saveMeta).toMatchObject({id: "old", createdAt: 1000});
    expect(saveMeta.updatedAt).toBeGreaterThan(1000);
    expect(useStore.getState().sessions[0].id).toBe("old");
  });
  it("a failed save says so once and is tried again", async () => {
    m.db.put.mockRejectedValue(new Error("QuotaExceededError"));
    msgNote("change 1"); await flushSave();
    expect(useStore.getState().toast?.text).toBe("Chat history could not be saved in this browser");
    useStore.setState({toast: null});
    msgNote("change 2"); await flushSave();
    expect(m.db.put).toHaveBeenCalledTimes(2);
    expect(useStore.getState().toast).toBeNull();   // said once per page load
    m.db.put.mockResolvedValue(undefined);
    await flushSave();   // nothing new changed, but the chat is still unsaved: it is written now
    expect(m.db.put).toHaveBeenCalledTimes(3);
    await flushSave();
    expect(m.db.put).toHaveBeenCalledTimes(3);   // saved: nothing left to write
  });
});

describe("leaving the chat on screen", () => {
  it("deleting it while it is drawing releases busy, drops its requests and does not put it back", async () => {
    vi.useFakeTimers();
    try {
      const ok = alive();   // e.g. go() waiting for the picture
      useStore.setState({busy: true}); status("Espresso is drawing…"); msgNote("a change");   // an autosave is pending
      await deleteSession("old");
      expect(useStore.getState()).toMatchObject({busy: false, status: null, sessionId: null, topic: null});
      expect(ok()).toBe(false);
      expect(abortAll).toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(2000);
      await flushSave();
      expect(m.db.put).not.toHaveBeenCalled();
      expect(m.db.remove).toHaveBeenCalledWith("old");
      expect(useStore.getState().sessions.map(x => x.id)).toEqual(["other"]);
    } finally { vi.useRealTimers(); }
  });
  it("an action started while beginSession() writes the old chat is dropped and does not keep busy", async () => {
    msgNote("a change");   // the old chat is written first
    let written!: () => void; m.db.put.mockReturnValueOnce(new Promise<void>(r => (written = r)));
    const b = beginSession();
    expect(m.db.put).toHaveBeenCalledTimes(1);
    const ok = alive(); useStore.setState({busy: true}); status("Planning the next level…");   // what go() does on a click now
    written(); await b;
    expect(ok()).toBe(false);
    expect(useStore.getState()).toMatchObject({busy: false, status: null});
    expect(useStore.getState().sessionId).not.toBe("old");
  });
  it("an action started while openSession() writes the old chat is dropped and does not keep busy", async () => {
    msgNote("a change");
    let written!: () => void; m.db.put.mockReturnValueOnce(new Promise<void>(r => (written = r)));
    const o = openSession("other"); await tick();
    expect(m.db.put).toHaveBeenCalledTimes(1);
    const ok = alive(); useStore.setState({busy: true}); status("Planning the next level…");
    written(); await o;
    expect(ok()).toBe(false);
    expect(useStore.getState()).toMatchObject({busy: false, status: null, sessionId: "other"});
  });
});

describe("db", () => {
  it("a failed open is tried again, and a connection closed under us is reopened once (InvalidStateError)", async () => {
    const {db} = await vi.importActual<typeof import("../lib/db")>("../lib/db");
    type Req = {result?: unknown; error?: unknown; onsuccess?: () => void; onerror?: () => void};
    const later = (f: () => void) => setTimeout(f, 0);
    let opens = 0;
    const conn = (broken: boolean) => ({
      close() {},
      transaction() {
        if (broken) throw Object.assign(new Error("The database connection is closing."), {name: "InvalidStateError"});
        return {objectStore: () => ({getAll() { const r: Req = {result: [meta("a", 1), meta("b", 2)]}; later(() => r.onsuccess!()); return r; }})};
      },
    });
    vi.stubGlobal("indexedDB", {open() {
      const r: Req = {}, n = ++opens;
      later(() => { if (n === 1) { r.error = new Error("open failed"); r.onerror!(); } else { r.result = conn(n === 2); r.onsuccess!(); } });
      return r;
    }});
    await expect(db.listMeta()).rejects.toThrow("open failed");   // not cached for the page's life
    expect((await db.listMeta()).map(x => x.id)).toEqual(["b", "a"]);
    expect(opens).toBe(3);   // the closed connection was replaced once
  });
});

describe("shared (read-only) wonderflows", () => {
  const published = () => ({id: "w1", meta: {title: "The eye", subject: "biology"}, flow: saved("pub"), author: {verified: false, institution: null},
                             created: 1, updated: 2});
  it("opening one saves the chat on screen first, then is never autosaved into the history", async () => {
    vi.stubGlobal("history", {pushState: vi.fn()});
    useStore.setState({messages: [...useStore.getState().messages, {id: 99, t: "note", text: "changed"}]});   // the open chat changed
    m.flow.mockResolvedValue(published());
    await openShared("w1");
    expect(m.db.put).toHaveBeenCalledTimes(1);
    expect(m.db.put.mock.calls[0][0].id).toBe("old");
    const s = useStore.getState();
    expect([s.shared?.state, s.sessionId, s.topic]).toEqual(["ready", null, "the eye"]);
    m.db.put.mockClear();
    useStore.setState({messages: [...s.messages, {id: 100, t: "note", text: "x"}], nodes: {...s.nodes}});
    await flushSave(); await new Promise(r => setTimeout(r, 1000));
    expect(m.db.put).not.toHaveBeenCalled();
  });
  it("forking it makes a new saved chat that remembers where it came from", async () => {
    vi.stubGlobal("history", {pushState: vi.fn()});
    m.flow.mockResolvedValue(published());
    await openShared("w1"); m.db.put.mockClear();
    await forkShared();
    const s = useStore.getState();
    expect(s.shared).toBeNull();
    expect(s.sessionId).toMatch(/^s/);
    expect(s.forkedFrom?.id).toBe("w1");
    expect(m.db.put).toHaveBeenCalledTimes(1);
    const [data, meta] = m.db.put.mock.calls[0];
    expect([data.id, data.forkedFrom?.id, meta.forkedFrom?.id]).toEqual([s.sessionId, "w1", "w1"]);
  });
});
