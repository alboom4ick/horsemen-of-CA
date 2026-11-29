import {forkShared} from "../app/sessions";
import {secondsToMs} from "../app/publish";
import {badgeText} from "../lib/educator";
import type {ForkRef} from "../lib/types";
import {useStore} from "../store/store";
import {Glass} from "./Brand";

const home = () => location.assign("/");

/** "✔ Verified · <institution>" for a published wonderflow whose author the server verified; nothing otherwise. */
function Verified({institution}: {institution: string | null | undefined}) {
  if (!institution) return null;
  return <span className="vbadge small" title="Published by a verified educator">{badgeText({status: "verified", institution})}</span>;
}

/** "Forked from <title> · ✔ <institution>": a fork shows where it came from, never a badge of its own. */
export function ForkedFrom({from}: {from: ForkRef}) {
  return (
    <span className="forked" title={"A copy of the published wonderflow “" + from.title + "”"}>
      Forked from <a href={"/w/" + encodeURIComponent(from.id)}>{from.title}</a>
      {from.institution && <> · ✔ {from.institution}</>}
    </span>
  );
}

/** Bottom of the chat in the shared view: who published it, and Fork (the only way to keep exploring). */
export function SharedBanner() {
  const sh = useStore(s => s.shared);
  if (!sh) return null;
  const when = secondsToMs(sh.updated);
  return (
    <div className="shared-banner">
      <div className="sb-t"><b>{sh.title || "Shared wonderflow"}</b>{sh.author.verified && <Verified institution={sh.author.institution} />}</div>
      <div className="sb-m">
        Read-only{when ? " · published " + new Date(when).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric"}) : ""}
        {sh.forkedFrom && <> · <ForkedFrom from={sh.forkedFrom} /></>}
      </div>
      <p>Click labels and the journey map to move between its levels. Fork it to ask questions and zoom further.</p>
      <div className="vrow">
        <button className="tbtn" onClick={home}>← wonderflow home</button>
        <button className="tbtn on" disabled={sh.state !== "ready"} onClick={() => forkShared()}>Fork</button>
      </div>
    </div>
  );
}

/** On the stage while a shared wonderflow loads, or when it isn't there. */
export function SharedNotice() {
  const sh = useStore(s => s.shared), started = useStore(s => s.started);
  if (!sh) return null;
  const [h, p] = sh.state === "loading" ? ["Opening a shared wonderflow…", ""]
    : sh.state === "missing" ? ["This wonderflow isn’t here", "The link may be mistyped, or its author unpublished it."]
    : sh.state === "error" ? ["Couldn’t open this wonderflow", "The server didn’t answer. Try again in a moment."]
    : ["", ""];
  return (
    <div id="start" className={sh.state === "ready" && started ? "gone" : ""}>
      <Glass />
      <h1>{h}</h1>
      {p && <p>{p}</p>}
      {sh.state !== "loading" && sh.state !== "ready" && (
        <div className="examples"><button className="chip" onClick={home}>Go to wonderflow home</button>
          {sh.state === "error" && <button className="chip" onClick={() => location.reload()}>Try again</button>}</div>
      )}
    </div>
  );
}
