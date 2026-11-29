import {afterEach, describe, expect, it, vi} from "vitest";
import {useStore} from "../store/store";
import {loadEducator} from "./Educator";

function memoryStorage(init: Record<string, string>) {
  const m = new Map(Object.entries(init));
  return {getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v),
          removeItem: (k: string) => void m.delete(k), has: (k: string) => m.has(k)};
}

describe("loadEducator", () => {
  afterEach(() => { vi.unstubAllGlobals(); useStore.setState({educator: null}); });

  it("clears a badge the server no longer vouches for (and forgets the token)", async () => {
    const ls = memoryStorage({"wf.educatorToken": "old"});
    vi.stubGlobal("localStorage", ls);
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", {status: 404})));
    useStore.setState({educator: {status: "verified", institution: "HU"}});
    await loadEducator();
    expect(useStore.getState().educator).toBeNull();
    expect(ls.has("wf.educatorToken")).toBe(false);
  });

  it("refreshes the badge from the server", async () => {
    vi.stubGlobal("localStorage", memoryStorage({"wf.educatorToken": "t"}));
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({status: "rejected", institution: "HU"}), {status: 200})));
    useStore.setState({educator: {status: "verified", institution: "HU"}});
    await loadEducator();
    expect(useStore.getState().educator).toEqual({status: "rejected", institution: "HU"});
  });
});
