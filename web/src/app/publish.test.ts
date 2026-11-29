import {describe, expect, it} from "vitest";
import type {LevelNode} from "../lib/types";
import type {PublishedFlow} from "../lib/types";
import type {SessionData} from "./sessions";
import {badgeDropped, badLevelIds, forkRef, forkSession, guessSubject, publishPayload, secondsToMs, sharedPath, shareLink} from "./publish";

const lvl = (id: string, parent: string | null = null, children: Record<string, string> = {}): LevelNode =>
  ({id, parent, children, via: parent ? "part" : "start", title: "L " + id, state: "done", svg: "<svg/>"});

function session(): SessionData {
  return {
    id: "s1", topic: "a volcano", seq: 3, cur: "n2", depth: "deep", order: ["n1", "n2"],
    nodes: {n1: lvl("n1", null, {"part:magma": "n2"}), n2: lvl("n2", "n1")},
    messages: [{id: 1, t: "user", text: "a volcano"}, {id: 2, t: "level", nodeId: "n1"}],
  };
}

describe("sharedPath", () => {
  it("reads the wonderflow id from /w/<id>", () => {
    expect(sharedPath("/w/abc123defg")).toBe("abc123defg");
    expect(sharedPath("/w/abc123defg/")).toBe("abc123defg");
  });
  it("is null for every other path", () => {
    for (const p of ["/", "", "/w/", "/w", "/verified", "/x/abc", "/w/abc/def", "/w/a%22b", "/w/<img>", "/w/" + "a".repeat(65)]) {
      expect(sharedPath(p)).toBeNull();
    }
  });
});

describe("shareLink / secondsToMs", () => {
  it("joins the origin and the relative url", () => {
    expect(shareLink("https://wonderflow.app", "/w/abc")).toBe("https://wonderflow.app/w/abc");
  });
  it("turns server seconds into milliseconds", () => {
    expect(secondsToMs(1764400000.5)).toBe(1764400000500);
    expect(secondsToMs(undefined)).toBeNull();
  });
});

describe("publishPayload", () => {
  it("sends the flow and meta; a first publish has no id or key", () => {
    const p = publishPayload({data: session(), title: "  The   volcano ", subject: "earth"});
    expect(p.meta).toEqual({title: "The volcano", subject: "earth"});
    expect(p.flow.nodes.n1.id).toBe("n1");
    expect(p).not.toHaveProperty("id");
    expect(p).not.toHaveProperty("publisher_key");
    expect(p).not.toHaveProperty("educator_token");
    expect(p).not.toHaveProperty("forked_from");
  });
  it("republishes with id and key, sends the educator token and the fork source", () => {
    const data = {...session(), forkedFrom: {id: "src0000001", title: "Orig", institution: "TU Berlin"}};
    const p = publishPayload({data, title: "x", subject: "other", published: {id: "abc0000001", url: "/w/abc0000001", key: "K"},
                              token: "T", forkedFrom: data.forkedFrom});
    expect(p.id).toBe("abc0000001");
    expect(p.publisher_key).toBe("K");
    expect(p.educator_token).toBe("T");
    expect(p.forked_from).toEqual({id: "src0000001"});
    expect(p.flow).not.toHaveProperty("forkedFrom");       // claims are the server's business
    expect(p.flow).not.toHaveProperty("published");
  });
  it("cuts the title to 80 characters", () => {
    expect(publishPayload({data: session(), title: "x".repeat(200), subject: "other"}).meta.title).toHaveLength(80);
  });
});

describe("badLevelIds", () => {
  it("accepts the ids the app makes", () => { expect(badLevelIds(session())).toEqual([]); });
  it("finds ids the server will refuse", () => {
    const d = session();
    d.nodes["bad id"] = {...lvl("bad id"), id: "bad id"};
    d.order.push("bad id");
    expect(badLevelIds(d)).toEqual(["bad id"]);
  });
});

describe("guessSubject", () => {
  it("uses the first level's subject when it is a gallery subject", () => {
    const d = session(); d.nodes.n1.subject = "Chemistry";
    expect(guessSubject(d)).toBe("chemistry");
  });
  it("falls back to other", () => { expect(guessSubject(session())).toBe("other"); });
});

function shared(verified: boolean): PublishedFlow {
  return {
    id: "abc0000001", meta: {title: "The volcano", subject: "earth", depth: "deep", levels: 2, kind: "original"},
    flow: {...session(), id: "s-author", published: {id: "x", key: "secret"}} as unknown as SessionData,
    author: {verified, institution: verified ? "TU Berlin" : null}, created: 1, updated: 2,
  };
}

describe("fork", () => {
  it("keeps the source title and the institution only when the author was verified", () => {
    expect(forkRef(shared(true))).toEqual({id: "abc0000001", title: "The volcano", institution: "TU Berlin"});
    expect(forkRef(shared(false))).toEqual({id: "abc0000001", title: "The volcano"});
  });
  it("copies nodes, messages, order, cur and depth into a new session and drops published", () => {
    const src = shared(true);
    const f = forkSession(src.flow, "snew", forkRef(src), "n1");
    expect(f.id).toBe("snew");
    expect(f.nodes).toEqual(src.flow.nodes);
    expect(f.messages).toEqual(src.flow.messages);
    expect(f.order).toEqual(["n1", "n2"]);
    expect(f.cur).toBe("n1");
    expect(f.depth).toBe("deep");
    expect(f.topic).toBe("a volcano");
    expect(f.forkedFrom).toEqual({id: "abc0000001", title: "The volcano", institution: "TU Berlin"});
    expect(f).not.toHaveProperty("published");
    expect(f.nodes).not.toBe(src.flow.nodes);              // a copy, not the shared object
  });
  it("makes seq larger than every n<seq> id so new levels don't collide", () => {
    const src = shared(false); src.flow.seq = 0;
    expect(forkSession(src.flow, "snew", forkRef(src)).seq).toBe(2);
  });
  it("falls back to the stored cur and to moderate depth", () => {
    const src = shared(false); delete src.flow.depth;
    const f = forkSession(src.flow, "snew", forkRef(src));
    expect(f.cur).toBe("n2");
    expect(f.depth).toBe("moderate");
  });
});

import {galleryQuery, isVerifiedPath} from "./publish";
describe("gallery", () => {
  it("omits empty params and encodes values", () => {
    expect(galleryQuery({})).toBe("");
    expect(galleryQuery({subject: "", depth: "", cursor: ""})).toBe("");
    expect(galleryQuery({subject: "earth", depth: "deep"})).toBe("?subject=earth&depth=deep");
    expect(galleryQuery({cursor: "a b/c+d="})).toBe("?cursor=a%20b%2Fc%2Bd%3D");
  });
  it("recognises /verified", () => {
    expect(isVerifiedPath("/verified")).toBe(true);
    expect(isVerifiedPath("/verified/")).toBe(true);
    expect(isVerifiedPath("/verifiedx")).toBe(false);
    expect(isVerifiedPath("/")).toBe(false);
  });
});

describe("badgeDropped", () => {
  const r = (author?: {verified: boolean; institution: string | null}) => ({id: "abcdefghij", url: "/w/abcdefghij", author});
  it("is true when the badge was expected but the server stored the flow without it", () => {
    expect(badgeDropped(true, r({verified: false, institution: null}))).toBe(true);
  });
  it("is false when the server kept the badge, nothing was expected, or the answer has no author", () => {
    expect(badgeDropped(true, r({verified: true, institution: "HU"}))).toBe(false);
    expect(badgeDropped(false, r({verified: false, institution: null}))).toBe(false);
    expect(badgeDropped(true, r())).toBe(false);
  });
});
