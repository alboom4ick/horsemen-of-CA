import {memo, useEffect, useLayoutEffect, useMemo, useRef, useState} from "react";
import {navigate} from "../app/controller";
import type {LevelNode} from "../lib/types";
import {svgThumb} from "../lib/util";
import {chain, useStore} from "../store/store";
import {Icon} from "./Icon";

/* Journey map: a node map of every picture, drawn as light cards like the rest of the app.
   Tidy tree left -> right: depth is the column, leaves take rows, a parent sits in the middle of its children. */
const NW = 172, NH = 132, GX = 64, GY = 22;
const VIA: Record<string, string> = {start: "topic", part: "label", option: "zoom in", question: "question", out: "zoom out", experiment: "experiment"};

type Pos = Record<string, {x: number; y: number}>;
function layout(nodes: Record<string, LevelNode>, order: string[]): Pos {
  const kids = (id: string | null) => order.filter(x => nodes[x] && nodes[x].parent === id);
  const raw: Record<string, {c: number; r: number}> = {}; let row = 0;
  const place = (id: string, depth: number) => {
    const k = kids(id);
    if (!k.length) raw[id] = {c: depth, r: row++};
    else { k.forEach(c => place(c, depth + 1)); const rs = k.map(c => raw[c].r); raw[id] = {c: depth, r: (Math.min(...rs) + Math.max(...rs)) / 2}; }
  };
  kids(null).forEach(r => place(r, 0));
  const pos: Pos = {};
  for (const id in raw) pos[id] = {x: raw[id].c * (NW + GX), y: raw[id].r * (NH + GY)};
  return pos;
}

const Thumb = memo(function Thumb({svg}: {svg: string}) { return <img alt="" src={svgThumb(svg)} />; });

export function Journey() {
  const nodes = useStore(s => s.nodes), order = useStore(s => s.order), cur = useStore(s => s.cur);
  const open = useStore(s => s.journeyOpen), liveOn = useStore(s => s.live.on), started = useStore(s => s.started);
  const view = useRef<HTMLDivElement>(null), world = useRef<HTMLDivElement>(null);
  const G = useRef({k: 0.85, tx: 30, ty: 30, userMovedAt: 0, drag: null as null | {x: number; y: number}});
  const pos = useMemo(() => layout(nodes, order), [nodes, order]);
  // the panel opens and closes with a CSS transition: re-check the view once it has its real size
  const [vsize, setVsize] = useState("");
  useEffect(() => {
    const el = view.current; if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setVsize(Math.round(e.contentRect.width) + "x" + Math.round(e.contentRect.height)));
    ro.observe(el); return () => ro.disconnect();
  }, []);
  const ids = Object.keys(pos);
  const path = new Set(chain(cur ? nodes[cur] ?? null : null).map(n => n.id));
  let maxX = 0, maxY = 0; ids.forEach(id => { maxX = Math.max(maxX, pos[id].x + NW); maxY = Math.max(maxY, pos[id].y + NH); });

  // the experiment needs the whole stage: the map closes during LIVE and comes back on exit;
  // on the start screen there is no journey yet, so the map makes room for it
  useEffect(() => { document.body.classList.toggle("journey-closed", !open || liveOn || !started); }, [open, liveOn, started]);

  const apply = (anim?: boolean) => {
    const w = world.current; if (!w) return;
    w.style.transition = anim ? "transform .45s cubic-bezier(.2,.7,.2,1)" : "none";
    w.style.transform = `translate(${G.current.tx}px,${G.current.ty}px) scale(${G.current.k})`;
  };
  // keep the current node in view, without fighting the user
  useLayoutEffect(() => {
    const p = cur ? pos[cur] : null, v = view.current?.getBoundingClientRect(), g = G.current;
    if (p && v && v.width && Date.now() - g.userMovedAt > 6000) {
      const sx = p.x * g.k + g.tx, sy = p.y * g.k + g.ty;
      if (sx < 20 || sy < 10 || sx + NW * g.k > v.width - 20 || sy + NH * g.k > v.height - 10) {
        g.tx = v.width / 2 - (p.x + NW / 2) * g.k; g.ty = v.height / 2 - (p.y + NH / 2) * g.k; apply(true); return;
      }
    }
    apply();
  }, [pos, cur, open, liveOn, started, vsize]);

  const fit = () => {
    const v = view.current?.getBoundingClientRect(); if (!ids.length || !v?.width) return;
    const g = G.current; g.userMovedAt = Date.now();
    g.k = Math.max(0.25, Math.min(1, (v.width - 60) / maxX, (v.height - 40) / maxY));
    g.tx = (v.width - maxX * g.k) / 2; g.ty = (v.height - maxY * g.k) / 2; apply(true);
  };
  // pan by dragging the background, zoom with the wheel around the pointer
  useEffect(() => {
    const el = view.current!; const g = G.current;
    const wheel = (e: WheelEvent) => {
      e.preventDefault(); const r = el.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const k = Math.max(0.25, Math.min(1.6, g.k * Math.exp(-e.deltaY * 0.0015)));
      g.tx = mx - (mx - g.tx) * k / g.k; g.ty = my - (my - g.ty) * k / g.k; g.k = k; g.userMovedAt = Date.now(); apply();
    };
    el.addEventListener("wheel", wheel, {passive: false});
    return () => el.removeEventListener("wheel", wheel);
  }, []);
  const toggle = () => useStore.setState({journeyOpen: !open});

  return (
    <div id="journey">
      <div className="jhead">
        <span className="jt"><Icon name="journey" />Journey</span>
        <span className="legs">
          <span className="leg"><i className="l-part" />label</span><span className="leg"><i className="l-option" />zoom in</span>
          <span className="leg"><i className="l-question" />question</span><span className="leg"><i className="l-out" />zoom out</span>
        </span>
        <span className="sp" /><span id="gcount">{ids.length ? `${ids.length} step${ids.length > 1 ? "s" : ""}` : ""}</span>
        <button className="jbtn" title="Fit all steps" onClick={fit}>Fit</button>
        <button className="jbtn ic" title="Hide the journey map" aria-label="Hide the journey map" onClick={toggle}><Icon name="chevron" className="i down" /></button>
      </div>
      <div id="gview" ref={view}
        onPointerDown={e => { if ((e.target as Element).closest(".gn")) return; G.current.drag = {x: e.clientX - G.current.tx, y: e.clientY - G.current.ty}; view.current!.setPointerCapture(e.pointerId); view.current!.classList.add("grab"); }}
        onPointerMove={e => { const d = G.current.drag; if (!d) return; G.current.tx = e.clientX - d.x; G.current.ty = e.clientY - d.y; G.current.userMovedAt = Date.now(); apply(); }}
        onPointerUp={() => { G.current.drag = null; view.current!.classList.remove("grab"); }}>
        <div id="gworld" ref={world}>
          <svg className="gedges" width={maxX + 40} height={maxY + 40}>
            {ids.map(id => {
              const n = nodes[id]; if (!n.parent || !pos[n.parent]) return null;
              const a = pos[n.parent], b = pos[id];
              const x1 = a.x + NW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2, dx = Math.max(30, (x2 - x1) / 2);
              const cls = `edge via-${n.edgeVia || n.via}${path.has(id) ? " onpath" : ""}${n.state !== "done" ? " pending" : ""}`;
              return <path key={id} className={cls} d={`M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`} />;
            })}
          </svg>
          {ids.map(id => {
            const n = nodes[id], p = pos[id], v = n.verify;
            const cls = "gn" + (id === cur ? " cur" : path.has(id) ? " onpath" : "") + (n.state !== "done" ? " pending" : "");
            const title = (n.via === "question" ? "Q: " : n.via === "part" ? "Label: " : n.via === "option" ? "Zoom in: " : "Topic: ") + (n.viaText || n.title);
            return (
              <div key={id} className={cls} style={{left: p.x, top: p.y}} title={title} onClick={() => { if (id !== cur && n.svg) navigate(id); }}>
                <i className="port in" /><i className="port out" />
                <div className="gh">
                  <span className="num">{String(order.indexOf(id) + 1).padStart(2, "0")}</span><span className="t">{n.title}</span>
                  {v && v !== "pending" && (v.ok ? <span className="vok" title="Fact-checked by Gemini"><Icon name="check" /></span> : <span className="vwarn" title="Gemini flagged possible issues"><Icon name="info" /></span>)}
                </div>
                <div className="gthumb">{n.svg ? <Thumb svg={n.svg} /> : <span className="gwait">{n.state === "planning" ? "Planning…" : "Drawing…"}</span>}</div>
                <div className="gf"><span className={"via via-" + n.via}><i />{VIA[n.via] ?? n.via}</span><span className="kind">{n.picture_kind || ""}</span></div>
              </div>
            );
          })}
        </div>
        <div id="gempty" hidden={ids.length > 0}>Your journey will grow here — every picture becomes a node.</div>
      </div>
    </div>
  );
}
