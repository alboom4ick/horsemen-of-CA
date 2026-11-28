"""DEEP ZOOM — explore any topic by zooming deeper, one picture at a time.

Espresso (F13) draws every level as labelled vector art, Gemini plans the levels and fact-checks
the pictures, Gradium narrates. Click a label to zoom into it, type "zoom in" for directions,
or ask any question (each answer is a new picture).

Run:   python3 deepzoom.py        then open the printed http://localhost:... address
Keys:  ESPRESSO_API_KEY, GEMINI_API_KEY, GRADIUM_API_KEY (optional) — from the environment,
       from a .env file next to this script, or asked in the terminal.
Optional: GEMINI_MODEL (default gemini-3.8-flash), GRADIUM_VOICE_ID, PORT (default 8020).
"""
import base64
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
CACHE = HERE / "deepzoom_cache"
ESPRESSO_URL = os.environ.get("ESPRESSO_API_URL",
                              "https://ls-espresso-openai-yezmxbhcwq-ew.a.run.app/v1/chat/completions")
GEMINI_BASE = os.environ.get("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta")
GRADIUM_URL = os.environ.get("GRADIUM_TTS_URL", "https://api.gradium.ai/api/speech/tts")
KEYS = {}

# ----------------------------------------------------------------------------------------------
# Prompts
# ----------------------------------------------------------------------------------------------
SYSTEM_LEVEL = """You are the engine of DEEP ZOOM, an educational explorer for school students, university students and teachers.
The learner starts from a topic and keeps zooming deeper into it, one picture at a time. Every level is ONE picture drawn by the
Espresso vector model (it returns labelled vector art: drawings, textbook diagrams, charts/timelines, maps), plus a short spoken narration.

Return ONLY a JSON object:
{"title": "2-5 words naming what this level shows",
 "narration": "the spoken text",
 "picture_kind": "drawing" | "diagram" | "chart" | "map",
 "picture_prompt": "the exact request for Espresso",
 "zoom_targets": ["4-7 parts or aspects that will be labelled in the picture and are worth zooming into next"],
 "directions": [{"title": "2-4 words", "teaser": "max 12 words, why it is fascinating", "kind": "drawing" | "diagram" | "chart" | "map"}],
 "wider": [{"title": "2-4 words", "teaser": "max 12 words", "kind": "drawing" | "diagram" | "chart" | "map"}],
 "contains_label": "only for a zoom-OUT level: the exact label text that names the previous subject in this picture, else empty"}

Content rules:
- Accuracy first. Only well-established facts that a textbook or encyclopedia would state. No myths, no invented numbers. If unsure, leave it out.
- Narration: 45-80 words, shown as subtitles while it is spoken: short sentences (max 14 words each), warm storyteller voice
  speaking to the learner as "you", 1-2 surprising but true facts, end by inviting them to zoom into one of the labelled parts.
  Plain text, no markdown, no lists, no emojis.
- directions: EXACTLY 3 ways to go deeper from THIS level. They are fixed for this level and shown every time the learner asks to
  zoom in, so make them the 3 best: clearly different angles (structure inside, how it works, history, numbers, where in the world,
  an even smaller scale), each deeper than this level, different picture kinds when that makes sense.
- wider: EXACTLY 2 ways to zoom OUT to the bigger picture this level's subject belongs to. Each must be a bigger whole whose
  picture can show this subject as one labelled part. Example for a human eye: "The human head" (the body part it sits in) and
  "Eye and brain" (the visual pathway: eye, optic nerve, brain). Prefer the most natural physical container first.
- Every level goes one step deeper or into a new angle compared with the path so far. Never repeat a previous level.
- Depth has no fixed end: finer scales (object -> part -> tissue -> cell -> molecule -> atom) or deeper context (mechanism, history, data, geography).

Rules for picture_prompt (Espresso turns words into exactly one picture and remembers nothing, so put everything into the prompt):
- Begin with the kind of picture: "a labelled diagram of ...", "cross-section of ..., labelled", "a <thing>, side view",
  "timeline of ...: <event> <year>, ...", "bar chart of ...: <name> <value>, ...", "flowchart of ...", "map of ... with ... marked".
- Say exactly what to show: subject, view (side view, cross-section, close-up, cutaway), and name every part to label;
  these labels must be the zoom_targets.
- Charts and timelines must contain every data value explicitly. Maps name the place and what to mark or highlight.
- English, at most 500 characters, no style or colour instructions unless they matter scientifically.
- Choose: "drawing" for a first look at a real object or creature, "diagram" for structure/anatomy/mechanisms,
  "chart" for numbers, timelines and processes, "map" for places, routes and geography."""

SYSTEM_OPTIONS = """You suggest where to go next in DEEP ZOOM, an educational explorer where every level is one labelled picture.
Return ONLY JSON: {"options": [{"title": "2-4 words", "teaser": "max 12 words, why it is fascinating", "kind": "drawing"|"diagram"|"chart"|"map"}]}
with exactly 3 options. They must fit this topic and the current depth, go deeper than the current level, take clearly different
angles (for example structure inside, how it works, history, numbers, where in the world, an even smaller scale), and use
different picture kinds when that makes sense. Only angles that can be explained with well-established facts."""

SYSTEM_WIDER = """You suggest how to zoom OUT in DEEP ZOOM, an educational explorer where every level is one labelled picture.
Return ONLY JSON: {"options": [{"title": "2-4 words", "teaser": "max 12 words", "kind": "drawing"|"diagram"|"chart"|"map"}]}
with exactly 2 options: bigger wholes that CONTAIN the current level's subject as a labelled part. Put the most natural physical
container first (eye -> the human head), then a system or context it belongs to (eye -> eye and brain)."""

SYSTEM_VERIFY = """You are a strict fact-checker for educational pictures used by students and teachers. You receive a rendered
picture and what it was meant to show. Look for factual errors a teacher would object to: wrong or misplaced labels, wrong structure,
impossible proportions, wrong data. Ignore artistic style, colours, fonts and small layout issues.
Return ONLY JSON: {"ok": true|false, "issues": ["max 3 issues, each max 20 words; empty list if ok"]}"""

ACTIONS = {
    "start": 'Create the first level: an inviting overview picture of "{value}" with its main parts labelled.',
    "part": 'The learner clicked the label "{value}" in the current picture. Zoom into "{value}": show it in more detail, one level deeper.',
    "option": 'The learner chose this direction: "{value}". Create that level.',
    "wider": ('The learner zoomed OUT from "{current}" to see the bigger picture: "{value}". Create a WIDER level that contains '
              '"{current}" as one of its labelled parts. In picture_prompt name that part with a short, plain label (for example '
              '"Eye") and list it among the labels; put exactly that label text in contains_label. The narration explains how '
              '"{current}" fits into this bigger whole. directions must go into parts of this bigger whole.'),
    "question": ('The learner asked: "{value}". Start the narration with an accurate, direct answer, then continue the story. '
                 "The picture must show the answer."),
}


# ----------------------------------------------------------------------------------------------
# API clients
# ----------------------------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            msg = json.loads(raw)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = raw[:300]
        raise ApiError(e.code, msg)
    except Exception as e:  # timeout, DNS, connection
        raise ApiError(504, str(e))


def gemini(system, parts):
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json"}}
    raw, _ = post(f"{GEMINI_BASE}/models/{model}:generateContent", body, {"x-goog-api-key": KEYS["gemini"]}, 120)
    data = json.loads(raw)
    try:
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
    except (KeyError, IndexError):
        raise ApiError(502, f"Gemini returned no answer: {str(data)[:200]}")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except ValueError:
        raise ApiError(502, f"Gemini did not return JSON: {text[:200]}")


def espresso(prompt):
    """Returns (svg, cached). Cached on disk so repeated demo paths are instant."""
    f = CACHE / (hashlib.sha1(prompt.encode()).hexdigest()[:20] + ".svg")
    if f.exists():
        return f.read_text(encoding="utf-8"), True
    body = {"model": "espresso", "messages": [{"role": "user", "content": prompt}], "labels": True}
    for attempt in range(3):
        try:
            raw, _ = post(ESPRESSO_URL, body, {"Authorization": f"Bearer {KEYS['espresso']}"}, 300)
            break
        except ApiError as e:
            if e.status in (429, 502, 504) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    svg = json.loads(raw)["choices"][0]["message"]["content"] or ""
    f.write_text(svg, encoding="utf-8")
    return svg, False


def path_text(path):
    return " > ".join(path) if path else "(nothing yet)"


# ----------------------------------------------------------------------------------------------
# HTTP handlers
# ----------------------------------------------------------------------------------------------
def api_level(req):
    action = req.get("action") or {}
    kind = action.get("type", "start")
    value = str(action.get("value", "")).strip()[:300]
    user = (f"TOPIC: {req.get('topic', '')}\nPATH SO FAR: {path_text(req.get('path'))}\n"
            f"ACTION: {ACTIONS.get(kind, ACTIONS['question']).format(value=value, current=str(req.get('current', ''))[:120])}")
    lvl = gemini(SYSTEM_LEVEL, [{"text": user}])
    for k in ("title", "narration", "picture_prompt"):
        if not lvl.get(k):
            raise ApiError(502, f"Gemini answer is missing '{k}'")
    lvl["picture_kind"] = lvl.get("picture_kind") if lvl.get("picture_kind") in ("drawing", "diagram", "chart", "map") else "diagram"
    lvl["zoom_targets"] = [str(t) for t in (lvl.get("zoom_targets") or [])][:8]
    lvl["directions"] = [d for d in (lvl.get("directions") or []) if isinstance(d, dict) and d.get("title")][:3]
    lvl["wider"] = [d for d in (lvl.get("wider") or []) if isinstance(d, dict) and d.get("title")][:2]
    lvl["contains_label"] = str(lvl.get("contains_label") or "").strip()[:60]
    return lvl


def api_options(req):
    user = (f"TOPIC: {req.get('topic', '')}\nPATH SO FAR: {path_text(req.get('path'))}\n"
            f"CURRENT LEVEL: {(req.get('path') or ['?'])[-1]}")
    if req.get("mode") == "wider":
        system, n = SYSTEM_WIDER, 2
    else:
        system, n = SYSTEM_OPTIONS, 3
    opts = gemini(system, [{"text": user}]).get("options") or []
    return {"options": [o for o in opts if isinstance(o, dict) and o.get("title")][:n]}


def api_draw(req):
    prompt = str(req.get("prompt", "")).strip()[:2000]
    t0 = time.time()
    try:
        svg, cached = espresso(prompt)
        used = prompt
    except ApiError as e:
        if e.status != 422 or not req.get("title"):
            raise
        used = f"a labelled diagram of {req['title']}"  # Espresso could not draw the words: try a plain diagram
        svg, cached = espresso(used)
    return {"svg": svg, "cached": cached, "seconds": round(time.time() - t0, 1), "prompt_used": used}


def api_verify(req):
    png = str(req.get("png", "")).split(",")[-1]
    user = (f"TOPIC: {req.get('topic', '')}\nLEVEL: {req.get('title', '')}\n"
            f"MEANT TO SHOW: {req.get('prompt', '')}\nNARRATION: {req.get('narration', '')}")
    res = gemini(SYSTEM_VERIFY, [{"text": user}, {"inlineData": {"mimeType": "image/png", "data": png}}])
    return {"ok": bool(res.get("ok", True)), "issues": [str(i) for i in (res.get("issues") or [])][:3]}


def api_tts(req):
    if not KEYS.get("gradium"):
        raise ApiError(501, "No Gradium key")
    body = {"text": str(req.get("text", ""))[:2000], "output_format": "wav", "only_audio": True,
            "voice_id": os.environ.get("GRADIUM_VOICE_ID", "YTpq7expH9539ERJ")}
    audio, ctype = post(GRADIUM_URL, body, {"x-api-key": KEYS["gradium"]}, 60)
    return audio, ctype or "audio/wav"


ROUTES = {"/api/level": api_level, "/api/options": api_options, "/api/draw": api_draw, "/api/verify": api_verify}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/api/config":
            return self._send(200, {"gradium": bool(KEYS.get("gradium")),
                                    "model": os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self._send(400, {"error": "Body must be JSON"})
        t0 = time.time()
        try:
            if path == "/api/tts":
                audio, ctype = api_tts(req)
                return self._send(200, audio, ctype)
            fn = ROUTES.get(path)
            if not fn:
                return self._send(404, {"error": "not found"})
            res = fn(req)
            print(f"200 {path:<12} {time.time() - t0:5.1f}s  {str(req.get('action') or req.get('title') or '')[:60]}")
            self._send(200, res)
        except ApiError as e:
            print(f"{e.status} {path:<12} {time.time() - t0:5.1f}s  {e}")
            self._send(e.status if 400 <= e.status < 600 else 502, {"error": str(e)})
        except Exception as e:  # keep the server alive on anything unexpected
            print(f"500 {path:<12} {e!r}")
            self._send(500, {"error": repr(e)})

    def log_message(self, *args):
        pass


# ----------------------------------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------------------------------
PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deep Zoom</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,400;8..60,500&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#FAF9F5;--side:#F3F1EA;--panel:#FFFFFF;--text:#141413;--muted:#73726C;--faint:#A3A199;
  --border:#E6E3D9;--hover:#EAE7DD;--bubble:#F0EEE6;--accent:#D97757;--accent-2:#C6613F;
  --danger:#B5432F;--ok:#4F7F45;--canvas:#FFFFFF;
  --shadow:0 1px 2px rgba(20,20,19,.04),0 6px 24px rgba(20,20,19,.06);
  --serif:"Source Serif 4",Georgia,"Times New Roman",serif;
  --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{height:100%;margin:0}
body{display:flex;background:var(--bg);color:var(--text);font:14.5px/1.5 var(--sans);-webkit-font-smoothing:antialiased;overflow:hidden}
button,input{font:inherit;color:inherit}
button{cursor:pointer}
svg.i{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}

/* ---------- stage ---------- */
.stage{flex:1;display:flex;flex-direction:column;min-width:0}
.top{height:56px;flex:none;display:flex;align-items:center;gap:14px;padding:0 20px}
.brand{display:flex;align-items:center;gap:9px;font:500 18px var(--serif);letter-spacing:-.01em;white-space:nowrap}
.logo{width:28px;height:28px;border-radius:8px;background:var(--accent);display:grid;place-items:center;color:#fff}
.logo svg{width:17px;height:17px;stroke-width:2.2}
.crumbs{display:flex;align-items:center;gap:2px;overflow:hidden;min-width:0;color:var(--muted)}
.crumbs button{border:0;background:transparent;padding:4px 8px;border-radius:7px;white-space:nowrap;color:var(--muted);max-width:220px;overflow:hidden;text-overflow:ellipsis}
.crumbs button:hover{background:var(--hover);color:var(--text)}
.crumbs button.cur{color:var(--text);font-weight:500}
.crumbs .sep{color:var(--faint)}
.top .sp{flex:1}
.tbtn{flex:none;white-space:nowrap;display:flex;align-items:center;gap:6px;border:1px solid var(--border);background:var(--panel);padding:6px 11px;border-radius:9px;color:var(--muted);font-size:13px}
.tbtn:hover{color:var(--text);border-color:var(--faint)}
.tbtn:disabled{opacity:.4;cursor:default}
.tbtn.on{color:var(--accent-2);border-color:color-mix(in srgb,var(--accent) 50%,transparent)}

#vp{position:relative;flex:1;margin:0 20px 20px;border:1px solid var(--border);border-radius:18px;background:var(--canvas);overflow:hidden;box-shadow:var(--shadow)}
.layer{position:absolute;inset:0;padding:34px 34px 46px;display:flex;align-items:center;justify-content:center;will-change:transform,opacity,filter}
.layer svg{width:100%;height:100%;display:block}
.layer:not(.current){pointer-events:none}
.zt{cursor:pointer;transition:fill .15s}
.zt:hover{fill:var(--accent-2)!important;text-decoration:underline}
.layer.pulse .zt{animation:pulse 1.4s ease 2}
@keyframes pulse{50%{fill:var(--accent)}}

.hint{position:absolute;left:16px;bottom:12px;font-size:12.5px;color:var(--faint);pointer-events:none;transition:color .2s}
.hint.hot{color:var(--accent-2);font-weight:500}
.kindtag{position:absolute;right:14px;bottom:10px;font:11.5px var(--mono);color:var(--faint);border:1px solid var(--border);border-radius:6px;padding:1px 7px;background:var(--canvas)}
#status{position:absolute;left:50%;top:16px;transform:translate(-50%,-8px);display:flex;align-items:center;gap:9px;padding:8px 14px 8px 12px;border-radius:999px;background:var(--text);color:var(--bg);font-size:13px;opacity:0;transition:.25s;pointer-events:none;box-shadow:var(--shadow);z-index:5}
#status.show{opacity:1;transform:translate(-50%,0)}
#status .g{color:var(--accent);width:14px;text-align:center;font-size:15px}
#status .t{font:12px var(--mono);opacity:.6}

/* start screen */
#start{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;text-align:center;background:radial-gradient(1200px 500px at 50% 110%,color-mix(in srgb,var(--accent) 10%,transparent),transparent 70%);transition:opacity .5s,transform .6s;z-index:4}
#start.gone{opacity:0;transform:scale(1.6);pointer-events:none}
#start h1{font:400 44px/1.1 var(--serif);letter-spacing:-.02em;margin:0 0 10px}
#start h1 .spark{color:var(--accent)}
#start p{color:var(--muted);margin:0 0 26px;max-width:520px}
.bigin{display:flex;gap:8px;width:min(560px,100%);background:var(--panel);border:1px solid var(--border);border-radius:16px;padding:8px 8px 8px 18px;box-shadow:var(--shadow)}
.bigin:focus-within{border-color:var(--faint)}
.bigin input{flex:1;border:0;outline:0;background:transparent;font-size:17px}
.go{border:0;background:var(--accent);color:#fff;border-radius:10px;padding:0 18px;font-weight:500;display:flex;align-items:center;gap:6px}
.go:hover{background:var(--accent-2)}
.examples{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:18px;max-width:620px}
.chip{border:1px solid var(--border);background:var(--panel);border-radius:999px;padding:6px 13px;font-size:13px;color:var(--muted)}
.chip:hover{color:var(--text);border-color:var(--faint)}

/* ---------- chat ---------- */
aside{width:400px;flex:none;background:var(--side);border-left:1px solid var(--border);display:flex;flex-direction:column;min-height:0}
.chead{height:56px;flex:none;display:flex;align-items:center;gap:8px;padding:0 18px;border-bottom:1px solid var(--border);font-weight:500}
.chead small{color:var(--faint);font-weight:400;font-size:12px}
.chead .sp{flex:1}
#msgs{flex:1;overflow:auto;padding:16px 16px 8px;display:flex;flex-direction:column;gap:12px}
.m-user{align-self:flex-end;background:var(--bubble);padding:8px 13px;border-radius:15px;max-width:85%;white-space:pre-wrap;word-break:break-word}
.m-note{align-self:center;color:var(--faint);font-size:12.5px;text-align:center}
.m-err{background:color-mix(in srgb,var(--danger) 7%,var(--panel));border:1px solid color-mix(in srgb,var(--danger) 30%,var(--border));color:var(--danger);border-radius:12px;padding:10px 12px;font-size:13px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow)}
.card .h{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px;margin-bottom:4px}
.card .h .k{color:var(--accent-2)}
.card h3{margin:0 0 6px;font:500 18px/1.25 var(--serif);letter-spacing:-.01em}
.card .n{color:var(--text);font-size:14px;line-height:1.55}
.card .f{display:flex;align-items:center;gap:8px;margin-top:10px;flex-wrap:wrap}
.mini{display:flex;align-items:center;gap:5px;border:0;background:transparent;color:var(--muted);font-size:12.5px;padding:3px 7px;border-radius:7px}
.mini:hover{background:var(--hover);color:var(--text)}
.badge{font-size:12px;display:flex;align-items:center;gap:5px;color:var(--faint)}
.badge.ok{color:var(--ok)}.badge.warn{color:#A0601C}
.issues{margin:6px 0 0;padding-left:18px;color:#A0601C;font-size:12.5px}
.targets{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.targets button{border:1px solid var(--border);background:var(--bg);border-radius:999px;padding:3px 10px;font-size:12.5px;color:var(--muted)}
.targets button:hover{color:var(--accent-2);border-color:color-mix(in srgb,var(--accent) 50%,transparent)}
.opts{display:flex;flex-direction:column;gap:8px}
.opt{display:flex;gap:10px;align-items:flex-start;text-align:left;border:1px solid var(--border);background:var(--panel);border-radius:12px;padding:10px 12px;box-shadow:var(--shadow)}
.opt:hover{border-color:var(--accent)}
.opt .ic{color:var(--accent-2);margin-top:2px}
.opt b{display:block;font-weight:500}
.opt span{color:var(--muted);font-size:13px}
.typing{display:inline-flex;gap:4px}.typing i{width:6px;height:6px;border-radius:50%;background:var(--faint);animation:bl 1s infinite}.typing i:nth-child(2){animation-delay:.15s}.typing i:nth-child(3){animation-delay:.3s}
@keyframes bl{50%{opacity:.25}}

.composer{flex:none;margin:8px 14px 14px;background:var(--panel);border:1px solid var(--border);border-radius:16px;box-shadow:var(--shadow);padding:8px 8px 8px 14px;display:flex;align-items:center;gap:6px}
.composer:focus-within{border-color:var(--faint)}
.composer input{flex:1;border:0;outline:0;background:transparent;font-size:14.5px;min-width:0}
.ib{width:34px;height:34px;border-radius:10px;border:0;display:grid;place-items:center;background:transparent;color:var(--muted)}
.ib:hover{background:var(--hover);color:var(--text)}
.ib.send{background:var(--accent);color:#fff}.ib.send:hover{background:var(--accent-2)}
.ib.rec{background:var(--danger);color:#fff;animation:bl 1.2s infinite}
.qhelp{display:flex;gap:6px;flex-wrap:wrap;padding:0 16px}
.qhelp button{border:1px dashed var(--border);background:transparent;border-radius:999px;padding:3px 10px;font-size:12px;color:var(--muted)}
.qhelp button:hover{color:var(--text);border-color:var(--faint)}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%) translateY(8px);background:var(--text);color:var(--bg);padding:7px 14px;border-radius:10px;font-size:13px;opacity:0;transition:.2s;pointer-events:none;z-index:9}
.toast.show{opacity:1;transform:translateX(-50%)}
/* part highlight on label hover */
.layer svg > *{transition:opacity .22s ease}
.layer svg.hl-on > :not(.hl-layer){opacity:.22}
.hl-layer{pointer-events:none}
.zp{cursor:pointer}
.hl-target{filter:drop-shadow(0 0 5px rgba(217,119,87,.95)) drop-shadow(0 0 14px rgba(217,119,87,.55));animation:hlpulse 1.3s ease-in-out infinite}
.hl-target,.hl-target *{stroke:#D97757!important;stroke-width:2.5px!important;vector-effect:non-scaling-stroke;stroke-opacity:1!important}
.hl-leader{stroke:#D97757!important;stroke-width:2px!important;vector-effect:non-scaling-stroke;stroke-dasharray:none!important}
.hl-label{fill:#C6613F!important;font-weight:700!important}
@keyframes hlpulse{50%{filter:drop-shadow(0 0 2px rgba(217,119,87,.9)) drop-shadow(0 0 8px rgba(217,119,87,.35))}}
#tip{position:absolute;transform:translate(-50%,-100%) translateY(4px);background:var(--text);color:#fff;padding:6px 11px 7px;border-radius:9px;font-size:13px;font-weight:500;pointer-events:none;opacity:0;transition:opacity .15s,transform .15s;z-index:6;white-space:nowrap;box-shadow:var(--shadow);text-align:center}
#tip.show{opacity:1;transform:translate(-50%,-100%)}
#tip small{display:block;font-weight:400;font-size:11px;opacity:.65}
/* subtitles */
#subs{position:absolute;left:50%;bottom:44px;transform:translateX(-50%);max-width:min(860px,86%);text-align:center;pointer-events:none;z-index:3;transition:opacity .4s}
#subs.off{opacity:0}
#subs span{display:inline;background:rgba(20,20,19,.82);color:#fff;font:500 19px/1.55 var(--sans);padding:4px 12px;border-radius:8px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
#subs span b{color:#F3B79F;font-weight:500}
.stagebtns{position:absolute;right:14px;top:14px;display:flex;gap:6px;z-index:3}
.stagebtns .tbtn{background:color-mix(in srgb,var(--panel) 85%,transparent);backdrop-filter:blur(6px)}
.kindtag .ok{color:var(--ok)}.kindtag .warn{color:#A0601C}
/* chat tabs + compact level rows */
.tabs{display:flex;background:var(--hover);border-radius:9px;padding:3px;gap:2px}
.tabs button{border:0;background:transparent;padding:4px 12px;border-radius:7px;font-size:13px;color:var(--muted)}
.tabs button.on{background:var(--panel);color:var(--text);box-shadow:0 1px 2px rgba(0,0,0,.06)}
.lvl{display:flex;flex-direction:column;gap:4px;align-self:stretch;background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:9px 12px;cursor:pointer;text-align:left}
.lvl:hover{border-color:var(--faint)}
.lvl .r{display:flex;align-items:center;gap:8px}
.lvl .r .k{color:var(--accent-2)}
.lvl .r b{font:500 15px var(--serif);flex:1}
.lvl .r small{color:var(--faint);font-size:12px}
.opts.wider .opt{border-style:dashed}.opts.wider .opt .ic{color:#4F7F45}
.opt.seen{opacity:.75}.opt.seen b::after{content:"  ✓ visited";color:var(--ok);font:12px var(--sans)}
/* journey map — node editor look (DaVinci Resolve) */
#journey{flex:none;height:min(38vh,330px);margin:0 20px 20px;border-radius:14px;overflow:hidden;background:#1c1c1e;border:1px solid #2c2c2f;display:flex;flex-direction:column;transition:height .3s ease,margin .3s,opacity .3s;box-shadow:var(--shadow)}
body.journey-closed #journey{height:0;margin-bottom:0;opacity:0;border:0}
.jhead{height:34px;flex:none;display:flex;align-items:center;gap:12px;padding:0 10px 0 14px;background:#242426;border-bottom:1px solid #303033;color:#c9c9cc;font-size:12px}
.jhead b{color:#ececef;font-weight:600;letter-spacing:.02em}
.jhead .jsub{color:#77777c;text-transform:uppercase;letter-spacing:.08em;font-size:10.5px}
.jhead .leg{display:flex;align-items:center;gap:5px;color:#8e8e93}
.jhead .leg i{width:14px;height:3px;border-radius:2px;display:inline-block}
.l-part,.edge.via-part{--c:#E8955E}.l-option,.edge.via-option{--c:#5FB3D9}.l-question,.edge.via-question{--c:#B48BE0}.l-out,.edge.via-out{--c:#7CC77A}
.jhead .leg i{background:var(--c)}
.jhead .sp{flex:1}
#gcount{color:#77777c;font-family:var(--mono);font-size:11px}
.jhead button{border:1px solid #3a3a3e;background:#2c2c2f;color:#c9c9cc;border-radius:6px;padding:2px 10px;font-size:12px}
.jhead button:hover{background:#38383c;color:#fff}
#gview{position:relative;flex:1;overflow:hidden;cursor:grab;background-color:#1c1c1e;background-image:radial-gradient(#323236 1px,transparent 1px);background-size:18px 18px}
#gview.grab{cursor:grabbing}
#gworld{position:absolute;left:0;top:0;transform-origin:0 0}
#gempty{position:absolute;inset:0;display:grid;place-items:center;color:#6b6b70;font-size:13px;pointer-events:none}
.gedges{position:absolute;left:0;top:0;overflow:visible;pointer-events:none}
.edge{fill:none;stroke:var(--c,#888);stroke-width:2;opacity:.45}
.edge.onpath{opacity:1;stroke-width:2.6}
.edge.pending{stroke-dasharray:6 5;animation:dash 1s linear infinite;opacity:.9}
@keyframes dash{to{stroke-dashoffset:-22}}
.gn{position:absolute;width:172px;height:132px;background:#2a2a2d;border:1px solid #3c3c40;border-radius:8px;color:#d8d8dc;cursor:pointer;display:flex;flex-direction:column;box-shadow:0 2px 8px rgba(0,0,0,.35);transition:border-color .15s,box-shadow .15s}
.gn:hover{border-color:#6a6a70}
.gn.onpath{border-color:#55555b}
.gn.cur{border-color:var(--accent);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 55%,transparent),0 4px 14px rgba(0,0,0,.5)}
.gn.pending{border-style:dashed;cursor:default}
.gn .port{position:absolute;top:50%;width:9px;height:9px;margin-top:-4.5px;border-radius:50%;background:#1c1c1e;border:2px solid #8a8a90}
.gn .port.in{left:-5.5px}.gn .port.out{right:-5.5px}
.gn.cur .port{border-color:var(--accent)}
.gh{display:flex;align-items:center;gap:6px;padding:5px 8px 4px;font-size:11.5px;min-width:0}
.gh .num{font:600 10.5px var(--mono);color:#1c1c1e;background:#a8a8ae;border-radius:3px;padding:0 4px}
.gn.cur .gh .num{background:var(--accent);color:#fff}
.gh .t{flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.gh .vok{color:#7cc77a}.gh .vwarn{color:#e3a84f}
.gthumb{flex:1;margin:0 6px;border-radius:4px;background:#f6f5f1;overflow:hidden;display:grid;place-items:center;min-height:0}
.gthumb img{width:100%;height:100%;object-fit:contain;display:block}
.gn.pending .gthumb{background:#232326}
.gwait{color:#8a8a90;font-size:11.5px;animation:bl 1.2s infinite}
.gf{display:flex;align-items:center;justify-content:space-between;padding:4px 8px 5px;font:10.5px var(--mono);color:#8a8a90}
.gf .via{color:var(--c,#8a8a90)}
.gf .via-part{--c:#E8955E}.gf .via-option{--c:#5FB3D9}.gf .via-question{--c:#B48BE0}.gf .via-out{--c:#7CC77A}.gf .via-start{--c:#c9c9cc}
@media (max-width:900px){aside{width:330px}}
</style></head>
<body>
<section class="stage">
  <div class="top">
    <div class="brand"><div class="logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m20 20-4.8-4.8M10.5 7.5v6M7.5 10.5h6"/></svg></div>Deep Zoom</div>
    <nav class="crumbs" id="crumbs"></nav>
    <span class="sp"></span>
    <button class="tbtn" id="back" disabled title="Zoom out to the previous level"><svg class="i" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m20 20-4.8-4.8M7.5 10.5h6"/></svg>Zoom out</button>
    <button class="tbtn on" id="journeyBtn" title="Show or hide the journey map"><svg class="i" viewBox="0 0 24 24"><rect x="3" y="4" width="6" height="5" rx="1"/><rect x="15" y="4" width="6" height="5" rx="1"/><rect x="15" y="15" width="6" height="5" rx="1"/><path d="M9 6.5h6M12 6.5v11h3"/></svg>Journey</button>
    <button class="tbtn on" id="sound" title="Narration on/off"><svg class="i" viewBox="0 0 24 24"><path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg><span>Voice</span></button>
    <button class="tbtn" id="restart" title="New topic"><svg class="i" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>New topic</button>
  </div>
  <div id="vp">
    <div id="start">
      <h1><span class="spark">✻</span> What do you want to explore?</h1>
      <p>Pick any topic. Click a label to zoom deeper, type “zoom in” for new directions, or ask anything — every answer becomes a new picture.</p>
      <form class="bigin" id="startform"><input id="topic" placeholder="e.g. a volcano, the human eye, a smartphone…" autocomplete="off"><button class="go">Explore <svg class="i" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form>
      <div class="examples" id="examples"></div>
    </div>
    <div id="status"><span class="g">·</span><span class="s"></span><span class="t"></span></div>
    <div class="stagebtns"><button class="tbtn" id="replay" hidden title="Replay narration"><svg class="i" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>Replay</button></div>
    <div id="subs" class="off"><span></span></div>
    <div id="tip"></div>
    <div class="hint" id="hint"></div>
    <div class="kindtag" id="kindtag" hidden></div>
  </div>
  <div id="journey">
    <div class="jhead">
      <b>Journey</b><span class="jsub">node map</span>
      <span class="leg"><i class="l-part"></i>label</span><span class="leg"><i class="l-option"></i>zoom in</span><span class="leg"><i class="l-question"></i>question</span><span class="leg"><i class="l-out"></i>zoom out</span>
      <span class="sp"></span><span id="gcount"></span>
      <button id="gfit" title="Fit all nodes">Fit</button><button id="gclose" title="Hide">▾</button>
    </div>
    <div id="gview"><div id="gworld"></div><div id="gempty">Your journey will grow here — every picture becomes a node.</div></div>
  </div>
</section>

<aside>
  <div class="chead">Guide<span class="sp"></span><small id="model"></small></div>
  <div id="msgs"></div>
  <div class="qhelp" id="qhelp"><button data-q="zoom in">zoom in</button><button data-q="zoom out">zoom out</button><button data-q="Why is this important?">why is this important?</button></div>
  <form class="composer" id="chatform">
    <input id="ta" placeholder="Ask anything, or type “zoom in”…" autocomplete="off">
    <button type="button" class="ib" id="mic" title="Speak"><svg class="i" viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>
    <button class="ib send" title="Send"><svg class="i" viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button>
  </form>
</aside>
<div class="toast" id="toast"></div>

<script>
const $ = id => document.getElementById(id);
const EXAMPLES = ["a volcano", "the human eye", "a smartphone", "a honeybee", "the Roman Colosseum", "a black hole", "a tree", "the Moon"];
const GLYPHS = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];
const ICON = {
  drawing: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  diagram: '<circle cx="12" cy="12" r="2.5"/><circle cx="12" cy="12" r="9"/><path d="M12 3v6.5M21 12h-6.5"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  map: '<path d="m9 4-6 2v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
  check: '<path d="m5 12 5 5L20 7"/>',
  warn: '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.5"/>',
};
const VIA = {start: "", part: "label", option: "zoom in", question: "question", out: "zoom out"};
const icon = (n, c = "i") => `<svg class="${c}" viewBox="0 0 24 24">${ICON[n] || ICON.diagram}</svg>`;

const S = {topic: null, nodes: {}, order: [], cur: null, busy: false, voice: true, gradium: false, seq: 0, rec: null};

/* ---------- helpers ---------- */
function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
function toast(m) { const t = $("toast"); t.textContent = m; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 1800); }
async function api(path, body) {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({error: r.statusText}));
  if (!r.ok) throw new Error(d.error || ("HTTP " + r.status));
  return d;
}
function chain(node) { const c = []; while (node) { c.unshift(node); node = S.nodes[node.parent]; } return c; }
function titles(node) { return chain(node).map(n => n.title); }
function isAncestor(a, b) { let n = S.nodes[b]; while (n) { if (n.id === a) return true; n = S.nodes[n.parent]; } return false; }
function scopeIds(s, p) {
  const ids = new Set([...s.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
  if (!ids.size) return s;
  return s.replace(/\sid="([^"]+)"/g, (m, id) => ` id="${p}${id}"`)
          .replace(/url\(\s*['"]?#([^)'"]+)['"]?\s*\)/g, (m, id) => ids.has(id) ? `url(#${p}${id})` : m)
          .replace(/href="#([^"]+)"/g, (m, id) => ids.has(id) ? `href="#${p}${id}"` : m);
}
let statusTimer = null;
function status(text) {
  const st = $("status"); clearInterval(statusTimer);
  if (!text) { st.classList.remove("show"); return; }
  st.querySelector(".s").textContent = text; st.classList.add("show");
  const t0 = Date.now(); let i = 0;
  statusTimer = setInterval(() => { st.querySelector(".g").textContent = GLYPHS[i++ % GLYPHS.length];
    st.querySelector(".t").textContent = Math.floor((Date.now() - t0) / 1000) + "s"; }, 120);
}
function hint(text) { const h = $("hint"); h.textContent = text || (S.cur ? "Click any label to zoom in · type “zoom in” for directions · ask anything" : ""); h.classList.toggle("hot", !!text); }

/* ---------- chat ---------- */
const msgs = $("msgs");
function push(node) { msgs.appendChild(node); msgs.scrollTop = msgs.scrollHeight; return node; }
function msgUser(t) { const m = el("div", "m-user"); m.textContent = t; push(m); }
function msgNote(t) { const m = el("div", "m-note"); m.textContent = t; push(m); }
function msgErr(t) { const m = el("div", "m-err"); m.textContent = t; push(m); }
function msgTyping() { return push(el("div", "card", '<span class="typing"><i></i><i></i><i></i></span>')); }
// The story itself is told in subtitles; the chat keeps a compact, clickable row per level.
function msgLevel(node, holder) {
  const row = el("button", "lvl", `<div class="r"><span class="k">${icon(node.picture_kind)}</span><b></b><small>level ${chain(node).length}</small></div><span class="badge vb"></span>`);
  row.querySelector("b").textContent = node.title;
  row.onclick = () => { if (node.id !== S.cur && node.svg) navigate(node.id); };
  if (holder) holder.replaceWith(row); else push(row);
  node._rows = (node._rows || []).concat(row);
  setVerify(node); msgs.scrollTop = msgs.scrollHeight;
}
function setVerify(node) {
  const v = node.verify;
  (node._rows || []).forEach(row => {
    const b = row.querySelector(".vb");
    if (v === "pending") { b.className = "badge vb"; b.textContent = "Fact-checking picture…"; }
    else if (!v) { b.textContent = ""; }
    else if (v.ok) { b.className = "badge vb ok"; b.innerHTML = icon("check") + "Picture fact-checked by Gemini"; }
    else {
      b.className = "badge vb warn"; b.innerHTML = icon("warn") + "Gemini flagged possible issues";
      if (!row.querySelector(".issues")) { const u = el("ul", "issues"); v.issues.forEach(i => { const li = el("li"); li.textContent = i; u.appendChild(li); }); row.appendChild(u); }
    }
  });
  if (node.id === S.cur) kindTag(node);
  renderGraph();
}
function kindTag(node) {
  const kt = $("kindtag"); kt.hidden = false;
  const v = node.verify;
  const mark = v && v !== "pending" ? (v.ok ? ' · <span class="ok">✓ checked</span>' : ' · <span class="warn">⚠ check flagged</span>') : "";
  kt.innerHTML = `${node.picture_kind} · Espresso${mark}`;
}

/* ---------- journey map: a node editor in the style of DaVinci Resolve ---------- */
// Tidy tree left -> right: depth is the column, leaves take rows, a parent sits in the middle of its children.
const G = {k: 0.85, tx: 30, ty: 30, open: true, userMovedAt: 0};
const NW = 172, NH = 132, GX = 64, GY = 22;
function layout() {
  const kids = id => S.order.filter(x => S.nodes[x].parent === id);
  const pos = {}; let row = 0;
  const place = (id, depth) => {
    const k = kids(id);
    if (!k.length) pos[id] = {c: depth, r: row++};
    else { k.forEach(c => place(c, depth + 1)); const rs = k.map(c => pos[c].r); pos[id] = {c: depth, r: (Math.min(...rs) + Math.max(...rs)) / 2}; }
  };
  kids(null).forEach(r => place(r, 0));
  for (const id in pos) { pos[id].x = pos[id].c * (NW + GX); pos[id].y = pos[id].r * (NH + GY); }
  return pos;
}
function svgThumb(svg) { return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg); }
function renderTree() { renderGraph(); }
function renderGraph() {
  const world = $("gworld"); if (!world) return;
  const pos = layout(), ids = Object.keys(pos);
  $("gempty").hidden = ids.length > 0;
  $("gcount").textContent = ids.length ? `${ids.length} node${ids.length > 1 ? "s" : ""}` : "";
  const path = new Set(chain(S.nodes[S.cur]).map(n => n.id));
  let maxX = 0, maxY = 0; ids.forEach(id => { maxX = Math.max(maxX, pos[id].x + NW); maxY = Math.max(maxY, pos[id].y + NH); });
  let edges = "";
  ids.forEach(id => {
    const n = S.nodes[id]; if (!n.parent || !pos[n.parent]) return;
    const a = pos[n.parent], b = pos[id];
    const x1 = a.x + NW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2, dx = Math.max(30, (x2 - x1) / 2);
    edges += `<path class="edge via-${n.edgeVia || n.via}${path.has(id) ? " onpath" : ""}${n.state !== "done" ? " pending" : ""}" d="M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}"/>`;
  });
  world.innerHTML = `<svg class="gedges" width="${maxX + 40}" height="${maxY + 40}">${edges}</svg>`;
  ids.forEach((id, i) => {
    const n = S.nodes[id], p = pos[id];
    const num = String(S.order.indexOf(id) + 1).padStart(2, "0");
    const cls = "gn" + (id === S.cur ? " cur" : path.has(id) ? " onpath" : "") + (n.state !== "done" ? " pending" : "");
    const d = el("div", cls); d.style.left = p.x + "px"; d.style.top = p.y + "px";
    const v = n.verify, chk = v && v !== "pending" ? (v.ok ? '<span class="vok" title="Fact-checked by Gemini">✓</span>' : '<span class="vwarn" title="Gemini flagged issues">⚠</span>') : "";
    d.innerHTML = `<i class="port in"></i><i class="port out"></i>
      <div class="gh"><span class="num">${num}</span><span class="t"></span>${chk}</div>
      <div class="gthumb">${n.svg ? `<img alt="" src="${svgThumb(n.svg)}">` : `<span class="gwait">${n.state === "planning" ? "Planning…" : "Drawing…"}</span>`}</div>
      <div class="gf"><span class="via via-${n.via}">${n.via === "start" ? "topic" : VIA[n.via]}</span><span class="kind">${n.picture_kind || ""}</span></div>`;
    d.querySelector(".t").textContent = n.title;
    d.title = (n.via === "question" ? "Q: " : n.via === "part" ? "Label: " : n.via === "option" ? "Zoom in: " : "Topic: ") + (n.viaText || n.title);
    d.onclick = () => { if (id !== S.cur && n.svg) navigate(id); };
    world.appendChild(d);
  });
  if (Date.now() - G.userMovedAt > 6000 && S.cur && pos[S.cur]) focusNode(pos[S.cur]);
  applyView();
}
function applyView(anim) {
  const w = $("gworld"); w.style.transition = anim ? "transform .45s cubic-bezier(.2,.7,.2,1)" : "none";
  w.style.transform = `translate(${G.tx}px,${G.ty}px) scale(${G.k})`;
}
function focusNode(p) {  // keep the current node in view, without fighting the user
  const v = $("gview").getBoundingClientRect(); if (!v.width) return;
  const sx = p.x * G.k + G.tx, sy = p.y * G.k + G.ty;
  if (sx < 20 || sy < 10 || sx + NW * G.k > v.width - 20 || sy + NH * G.k > v.height - 10) {
    G.tx = v.width / 2 - (p.x + NW / 2) * G.k; G.ty = v.height / 2 - (p.y + NH / 2) * G.k; applyView(true);
  }
}
function fitGraph() {
  const pos = layout(), ids = Object.keys(pos), v = $("gview").getBoundingClientRect();
  if (!ids.length || !v.width) return;
  const maxX = Math.max(...ids.map(i => pos[i].x + NW)), maxY = Math.max(...ids.map(i => pos[i].y + NH));
  G.k = Math.max(.25, Math.min(1, (v.width - 60) / maxX, (v.height - 40) / maxY));
  G.tx = (v.width - maxX * G.k) / 2; G.ty = (v.height - maxY * G.k) / 2; applyView(true);
}
(() => {  // pan by dragging the background, zoom with the wheel around the pointer
  const view = $("gview"); let drag = null;
  view.addEventListener("pointerdown", e => { if (e.target.closest(".gn")) return; drag = {x: e.clientX - G.tx, y: e.clientY - G.ty}; view.setPointerCapture(e.pointerId); view.classList.add("grab"); });
  view.addEventListener("pointermove", e => { if (!drag) return; G.tx = e.clientX - drag.x; G.ty = e.clientY - drag.y; G.userMovedAt = Date.now(); applyView(); });
  view.addEventListener("pointerup", () => { drag = null; view.classList.remove("grab"); });
  view.addEventListener("wheel", e => {
    e.preventDefault(); const r = view.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const k = Math.max(.25, Math.min(1.6, G.k * Math.exp(-e.deltaY * 0.0015)));
    G.tx = mx - (mx - G.tx) * k / G.k; G.ty = my - (my - G.ty) * k / G.k; G.k = k; G.userMovedAt = Date.now(); applyView();
  }, {passive: false});
  $("gfit").onclick = () => { G.userMovedAt = Date.now(); fitGraph(); };
  const toggle = () => { G.open = !G.open; document.body.classList.toggle("journey-closed", !G.open); $("journeyBtn").classList.toggle("on", G.open); if (G.open) setTimeout(renderGraph, 320); };
  $("journeyBtn").onclick = toggle; $("gclose").onclick = toggle;
})();

/* ---------- label -> part highlighting ----------
   Espresso connects most labels to their part with a thin leader line. We follow the line from the label to its far end
   and take the smallest filled shape under that point. Labels without a line use the shape they sit on. All in the browser. */
const NS = "http://www.w3.org/2000/svg";
const SHAPES = "path,rect,circle,ellipse,polygon";
function rootMatrix(svg, el) { return svg.getScreenCTM().inverse().multiply(el.getScreenCTM()); }
function pt(svg, x, y, m) { const p = svg.createSVGPoint(); p.x = x; p.y = y; return m ? p.matrixTransform(m) : p; }
function rootBox(svg, el) {
  const b = el.getBBox(), m = rootMatrix(svg, el);
  const c = [pt(svg, b.x, b.y, m), pt(svg, b.x + b.width, b.y, m), pt(svg, b.x, b.y + b.height, m), pt(svg, b.x + b.width, b.y + b.height, m)];
  const xs = c.map(p => p.x), ys = c.map(p => p.y);
  return {x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys)};
}
function distToBox(p, b) { const dx = Math.max(b.x - p.x, 0, p.x - b.x - b.w), dy = Math.max(b.y - p.y, 0, p.y - b.y - b.h); return Math.hypot(dx, dy); }
function usable(el) { return !el.closest("defs,clipPath,mask,pattern,symbol,marker,.hl-layer"); }
function endpoints(svg, el) {
  const m = rootMatrix(svg, el), tag = el.tagName.toLowerCase();
  if (tag === "line") return [pt(svg, +el.getAttribute("x1"), +el.getAttribute("y1"), m), pt(svg, +el.getAttribute("x2"), +el.getAttribute("y2"), m)];
  try { const L = el.getTotalLength(); if (!L) return null; const a = el.getPointAtLength(0), b = el.getPointAtLength(L); return [pt(svg, a.x, a.y, m), pt(svg, b.x, b.y, m)]; }
  catch { return null; }
}
function mapLabel(svg, t) {
  if (t._part !== undefined) return t._part;
  const vb = svg.viewBox.baseVal, W = vb.width || 800, H = vb.height || 600, AREA = W * H;
  const lb = rootBox(svg, t), labelArea = Math.max(1, lb.w * lb.h);
  // 1. the leader line: a thin unfilled stroke whose one end touches this label
  let leader = null, anchor = null, best = Math.max(W, H) * 0.045;
  svg.querySelectorAll("line,polyline,path").forEach(el => {
    if (!usable(el)) return;
    const cs = getComputedStyle(el);
    if (cs.stroke === "none" || (el.tagName !== "line" && cs.fill !== "none" && cs.fillOpacity !== "0")) return;
    const ends = endpoints(svg, el); if (!ends) return;
    const d0 = distToBox(ends[0], lb), d1 = distToBox(ends[1], lb);
    const d = Math.min(d0, d1); const far = d0 <= d1 ? ends[1] : ends[0];
    if (d < best && distToBox(far, lb) > Math.max(lb.h, 6)) { best = d; leader = el; anchor = far; }
  });
  const viaLine = !!anchor;
  if (!anchor) anchor = pt(svg, lb.x + lb.w / 2, lb.y + lb.h / 2);
  // 2. the smallest filled shape under the anchor (skip the background, marker dots, and the label's own box)
  let hit = null, hitArea = Infinity, boxHit = null, boxArea = Infinity;
  svg.querySelectorAll(SHAPES).forEach(el => {
    if (!usable(el) || el === leader) return;
    const cs = getComputedStyle(el); if (cs.fill === "none" || cs.visibility === "hidden") return;
    let b; try { b = rootBox(svg, el); } catch { return; }
    const a = b.w * b.h;
    if (a > AREA * 0.55 || a < AREA * 0.00025) return;
    if (!viaLine && a < labelArea * 3) return;
    if (distToBox(anchor, b) > 0) return;
    let inside = false;
    try { inside = el.isPointInFill(pt(svg, anchor.x, anchor.y, rootMatrix(svg, el).inverse())); } catch {}
    if (inside && a < hitArea) { hit = el; hitArea = a; }
    if (a < boxArea) { boxHit = el; boxArea = a; }
  });
  let target = hit || (viaLine ? boxHit : null);
  // parts are often drawn as a small group of shapes: take the group when it is only a little bigger than the shape
  if (target) {
    const g = target.parentElement;
    if (g && g !== svg && g.tagName.toLowerCase() === "g" && usable(g)) {
      try { const gb = rootBox(svg, g); if (gb.w * gb.h < Math.max(hitArea === Infinity ? boxArea : hitArea, 1) * 2.5 && gb.w * gb.h < AREA * 0.3) target = g; } catch {}
    }
  }
  return (t._part = {target, leader});
}
function cloneOnTop(svg, layer, el, cls) {
  const c = el.cloneNode(true), m = rootMatrix(svg, el);
  c.removeAttribute("id"); c.querySelectorAll("[id]").forEach(x => x.removeAttribute("id"));
  c.setAttribute("transform", `matrix(${m.a},${m.b},${m.c},${m.d},${m.e},${m.f})`);
  c.classList.add(cls); layer.appendChild(c);
}
function highlightPart(svg, t, label) {
  clearHighlight(svg);
  let part = {target: null, leader: null};
  try { part = mapLabel(svg, t); } catch {}
  const layer = document.createElementNS(NS, "g"); layer.setAttribute("class", "hl-layer");
  if (part.target) cloneOnTop(svg, layer, part.target, "hl-target");
  if (part.leader) cloneOnTop(svg, layer, part.leader, "hl-leader");
  cloneOnTop(svg, layer, t, "hl-label");
  svg.appendChild(layer); svg.classList.add("hl-on");
  const tip = $("tip"), r = t.getBoundingClientRect(), v = vp.getBoundingClientRect();
  tip.innerHTML = ""; tip.appendChild(document.createTextNode(label));
  tip.appendChild(el("small", "", part.target ? "click to zoom in" : "click to zoom in · part not found in picture"));
  tip.style.left = Math.min(v.width - 20, Math.max(20, r.left - v.left + r.width / 2)) + "px";
  tip.style.top = Math.max(8, r.top - v.top - 8) + "px";
  tip.classList.add("show");
}
function clearHighlight(svg) {
  svg.querySelectorAll(".hl-layer").forEach(x => x.remove()); svg.classList.remove("hl-on");
  $("tip").classList.remove("show");
}

/* ---------- stage: layers & zoom ---------- */
const vp = $("vp");
function currentLayer() { return vp.querySelector(".layer.current"); }
function makeLayer(node) {
  const L = el("div", "layer", scopeIds(node.svg, "z" + node.id + "_"));
  const svg = L.querySelector("svg");
  if (svg) {
    if (!svg.getAttribute("viewBox")) { const w = parseFloat(svg.getAttribute("width")) || 800, h = parseFloat(svg.getAttribute("height")) || 600; svg.setAttribute("viewBox", `0 0 ${w} ${h}`); }
    svg.removeAttribute("width"); svg.removeAttribute("height");
    svg._labels = [];
    svg.querySelectorAll("text").forEach(t => {
      const label = t.textContent.replace(/\s+/g, " ").trim();
      if (!label || label.length > 60 || /^[\d\s.,:%°′″'"+\-−–—/()$€£×x]+$/i.test(label)) return;  // skip numbers & axis ticks
      t.classList.add("zt"); svg._labels.push({t, label});
      t.addEventListener("click", e => { e.stopPropagation(); clearHighlight(svg); clickPart(label, t.getBoundingClientRect()); });
      t.addEventListener("mouseenter", () => { svg._labelHover = true; showPart(svg, t, label); });
      t.addEventListener("mouseleave", () => { svg._labelHover = false; hidePart(svg); });
    });
    // the other direction: hovering a part lights up its label; clicking a part zooms into it.
    // Hit-test by point, because leader lines and their dots often sit on top of the part.
    let raf = 0;
    svg.addEventListener("mousemove", e => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        if (svg._labelHover) return;
        const h = partAtPoint(svg, e.clientX, e.clientY);
        if (h) { if (svg._hov !== h.t) showPart(svg, h.t, h.label); }
        else if (svg._hov) hidePart(svg);
      });
    });
    svg.addEventListener("mouseleave", () => hidePart(svg));
    svg.addEventListener("click", e => {
      if (e.target.closest?.(".zt")) return;
      const h = partAtPoint(svg, e.clientX, e.clientY);
      if (h) { hidePart(svg); clickPart(h.label, h.t.getBoundingClientRect()); }
    });
  }
  return L;
}
function showPart(svg, t, label) { svg._hov = t; hint(`Zoom into “${label}”`); highlightPart(svg, t, label); }
function hidePart(svg) { svg._hov = null; hint(null); clearHighlight(svg); }
// Index of label -> part, built once per picture (lazily, or when the browser is idle after the picture appears).
function partIndex(svg) {
  if (svg._index) return svg._index;
  svg._index = [];
  (svg._labels || []).forEach(({t, label}) => {
    let target = null; try { target = mapLabel(svg, t).target; } catch {}
    if (!target) return;
    let area = 0; try { const b = rootBox(svg, target); area = b.w * b.h; } catch {}
    target.classList.add("zp"); svg._index.push({t, label, target, area});
  });
  svg._index.sort((a, b) => a.area - b.area);  // smallest first: the most specific part wins
  return svg._index;
}
function partAtPoint(svg, x, y) {
  for (const n of document.elementsFromPoint(x, y)) {
    if (!svg.contains(n) || n === svg) continue;
    const h = partAt(svg, n); if (h) return h;
  }
  return null;
}
function partAt(svg, node) {
  if (!node || node.closest?.(".hl-layer,.zt")) return null;
  return partIndex(svg).find(x => x.target === node || x.target.contains(node)) || null;
}
// Push the current picture toward the clicked point while the next level is being made: feels like flying in.
function holdZoom(rect) {
  const L = currentLayer(); if (!L) return;
  const vr = vp.getBoundingClientRect();
  const cx = rect ? rect.left + rect.width / 2 - vr.left : vr.width / 2;
  const cy = rect ? rect.top + rect.height / 2 - vr.top : vr.height / 2;
  const tx = vr.width / 2 - cx, ty = vr.height / 2 - cy;
  L.style.transformOrigin = `${cx}px ${cy}px`;
  L.style.transition = "transform 1.4s cubic-bezier(.6,0,.25,1), filter 1.4s, opacity 1.4s";
  L.style.transform = `translate(${tx}px,${ty}px) scale(${rect ? 2.4 : 1.6})`;
  L.style.filter = "blur(1px)"; L.style.opacity = ".6";
  L._drift = setTimeout(() => {  // then keep drifting in slowly while Espresso draws
    L.style.transition = "transform 40s linear, opacity 40s, filter 40s";
    L.style.transform = `translate(${tx}px,${ty}px) scale(${rect ? 4.5 : 3})`; L.style.opacity = ".25"; L.style.filter = "blur(3px)";
  }, 1400);
}
function releaseZoom() {
  const L = currentLayer(); if (!L) return; clearTimeout(L._drift);
  L.style.transition = "transform .8s ease, filter .8s, opacity .8s"; L.style.transform = "none"; L.style.filter = "none"; L.style.opacity = "1";
}
function reveal(node, dir) {
  const old = currentLayer(); if (old) clearTimeout(old._drift);
  const L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0";
  L.style.transform = dir === "out" ? "scale(2.4)" : "scale(.35)";
  vp.appendChild(L); L.getBoundingClientRect();
  L.style.transition = "transform 1.2s cubic-bezier(.16,.8,.24,1), opacity .9s ease";
  L.style.transform = "none"; L.style.opacity = "1";
  if (old) {
    old.classList.remove("current");
    old.style.transition = "transform 1.1s cubic-bezier(.5,0,.75,.3), opacity .8s, filter .8s";
    old.style.transform = (old.style.transform && old.style.transform !== "none" ? old.style.transform : "") + (dir === "out" ? " scale(.3)" : " scale(2.5)");
    old.style.opacity = "0"; old.style.filter = "blur(4px)";
    setTimeout(() => old.remove(), 1300);
  }
  finishReveal(node, L);
}
function finishReveal(node, L) {
  setTimeout(() => { L.classList.add("pulse"); setTimeout(() => L.classList.remove("pulse"), 3000); }, 1200);
  S.cur = node.id; crumbs(); hint(null); kindTag(node); renderTree();
  $("replay").hidden = false;
  const sv = L.querySelector("svg"); if (sv) setTimeout(() => (window.requestIdleCallback || setTimeout)(() => partIndex(sv)), 1300);
}
function norm(x) { return String(x || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim(); }
function sameLabel(a, b) { a = norm(a); b = norm(b); return !!a && !!b && (a === b || (Math.min(a.length, b.length) >= 3 && (a.includes(b) || b.includes(a)))); }
function findLabel(L, label) {
  const ts = [...L.querySelectorAll("text.zt")];
  return ts.find(t => norm(t.textContent) === norm(label)) || ts.find(t => sameLabel(t.textContent, label)) || null;
}
// Zoom OUT into a bigger picture: the new picture starts magnified on the part we came from, then pulls back to show the whole.
function revealOut(node, childLabel) {
  const old = currentLayer(); if (old) clearTimeout(old._drift);
  const L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0"; vp.appendChild(L);
  const t = childLabel ? findLabel(L, childLabel) : null, vr = vp.getBoundingClientRect();
  let start = "scale(2.6)";
  if (t) {
    const r = t.getBoundingClientRect(), cx = r.left + r.width / 2 - vr.left, cy = r.top + r.height / 2 - vr.top;
    L.style.transformOrigin = `${cx}px ${cy}px`;
    start = `translate(${vr.width / 2 - cx}px,${vr.height / 2 - cy}px) scale(3.2)`;
  }
  L.style.transform = start; L.getBoundingClientRect();
  L.style.transition = "transform 1.6s cubic-bezier(.16,.8,.24,1), opacity .9s ease";
  L.style.transform = "none"; L.style.opacity = "1";
  if (old) {
    old.classList.remove("current");
    old.style.transition = "transform 1.2s cubic-bezier(.3,0,.3,1), opacity .9s, filter .9s";
    old.style.transformOrigin = "50% 50%"; old.style.transform = "scale(.22)"; old.style.opacity = "0"; old.style.filter = "blur(3px)";
    setTimeout(() => old.remove(), 1300);
  }
  finishReveal(node, L);
  if (t) setTimeout(() => {  // show where we came from
    const svg = L.querySelector("svg"); if (!svg || svg._hov) return;
    highlightPart(svg, t, t.textContent.trim()); setTimeout(() => { if (!svg._hov) clearHighlight(svg); }, 2600);
  }, 1700);
}
function holdZoomOut() {
  const L = currentLayer(); if (!L) return;
  L.style.transformOrigin = "50% 50%";
  L.style.transition = "transform 1.4s cubic-bezier(.6,0,.25,1), filter 1.4s, opacity 1.4s";
  L.style.transform = "scale(.72)"; L.style.opacity = ".6"; L.style.filter = "blur(1px)";
  L._drift = setTimeout(() => { L.style.transition = "transform 40s linear, opacity 40s, filter 40s"; L.style.transform = "scale(.4)"; L.style.opacity = ".25"; L.style.filter = "blur(3px)"; }, 1400);
}
function crumbs() {
  const c = $("crumbs"); c.innerHTML = "";
  chain(S.nodes[S.cur]).forEach((n, i, all) => {
    if (i) c.appendChild(el("span", "sep", "›"));
    const b = el("button", i === all.length - 1 ? "cur" : ""); b.textContent = n.title; b.title = n.title;
    b.onclick = () => { if (n.id !== S.cur) navigate(n.id); };
    c.appendChild(b);
  });
  $("back").disabled = !S.cur;
}
// Jump to any level we already have: zooms out if it is above us, in otherwise.
function navigate(id) {
  if (S.busy) return toast("Still drawing…");
  const n = S.nodes[id]; if (!n?.svg) return;
  const dir = isAncestor(id, S.cur) ? "out" : "in";
  msgNote((dir === "out" ? "Zoomed out to " : "Back to ") + n.title);
  reveal(n, dir); narrate(n.narration);
}

/* ---------- the core: go one level ---------- */
async function go(action, rect) {
  if (S.busy) return toast("Still drawing the last picture…");
  const parent = S.nodes[S.cur] || null;
  const ckey = action.type + ":" + action.value.toLowerCase();
  if (parent?.children[ckey] && S.nodes[parent.children[ckey]]) { holdZoom(rect); setTimeout(() => navigate(parent.children[ckey]), 700); return; }
  if (action.type === "part" && parent?._childId && S.nodes[parent._childId] && sameLabel(action.value, parent._childLabel)) {
    holdZoom(rect); setTimeout(() => navigate(parent._childId), 700); return;
  }
  S.busy = true; stopSpeak();
  if (parent) holdZoom(rect);
  // the node appears in the journey map at once and is tracked: planning -> drawing -> done
  const node = {id: "n" + (++S.seq), parent: parent?.id || null, children: {}, via: action.type, viaText: action.value,
                title: action.value.split(" — ")[0].slice(0, 40), state: "planning"};
  S.nodes[node.id] = node; S.order.push(node.id); if (parent) parent.children[ckey] = node.id;
  renderGraph();
  status(action.type === "question" ? "Thinking about your question…" : "Planning the next level…");
  const typing = msgTyping();
  try {
    const lvl = await api("/api/level", {topic: S.topic, path: titles(parent), action});
    Object.assign(node, lvl, {state: "drawing"}); renderGraph();
    msgLevel(node, typing);
    const voice = prepareVoice(node.narration);   // fetched in the background, played together with the picture
    status(`Espresso is drawing “${node.title}”…`);
    const d = await api("/api/draw", {prompt: node.picture_prompt, title: node.title});
    node.svg = d.svg; node.state = "done";
    $("start").classList.add("gone");
    reveal(node, "in");
    status(null);
    setTimeout(() => narrate(node.narration, voice), 450);
    verify(node);
  } catch (e) {
    typing.remove(); msgErr("Something went wrong: " + e.message); releaseZoom(); stopSpeak();
    delete S.nodes[node.id]; S.order = S.order.filter(x => x !== node.id); if (parent) delete parent.children[ckey];
    renderGraph();
  } finally { S.busy = false; status(null); }
}
function clickPart(label, rect) { msgUser("🔍 " + label); go({type: "part", value: label}, rect); }

// "zoom in": every level has exactly 3 fixed directions, made once together with the level.
async function askOptions() {
  const node = S.nodes[S.cur];
  if (!node) return toast("Pick a topic first");
  if (S.busy) return toast("Still drawing…");
  if (!node.directions?.length) {   // older answer without directions: ask once, then keep them
    const typing = msgTyping();
    try { node.directions = (await api("/api/options", {topic: S.topic, path: titles(node)})).options; }
    catch (e) { typing.remove(); return msgErr("Could not get directions: " + e.message); }
    typing.remove();
  }
  const box = push(el("div", "opts"));
  node.directions.forEach(o => {
    const value = o.title + (o.teaser ? " — " + o.teaser : "");
    const seen = !!node.children["option:" + value.toLowerCase()];
    const b = el("button", "opt" + (seen ? " seen" : ""), `<span class="ic">${icon(o.kind)}</span><div><b></b><span></span></div>`);
    b.querySelector("b").textContent = o.title; b.querySelector("span:last-child").textContent = o.teaser || "";
    b.onclick = () => { if (S.cur !== node.id) return toast("These directions belong to " + node.title); msgUser("→ " + o.title); go({type: "option", value}); };
    box.appendChild(b);
  });
  msgs.scrollTop = msgs.scrollHeight;
}

/* Gemini looks at the finished picture and checks it for factual errors (Espresso can be quietly wrong). */
async function verify(node) {
  node.verify = "pending"; setVerify(node);
  try {
    const png = await toPng(node.svg);
    node.verify = await api("/api/verify", {png, topic: S.topic, title: node.title, prompt: node.picture_prompt, narration: node.narration});
  } catch (e) { node.verify = null; }
  setVerify(node);
}
function toPng(svg) {
  return new Promise((ok, bad) => {
    const img = new Image(), url = URL.createObjectURL(new Blob([svg], {type: "image/svg+xml"}));
    img.onload = () => {
      const k = 1024 / Math.max(img.naturalWidth || 1024, img.naturalHeight || 1024);
      const c = document.createElement("canvas"); c.width = Math.round((img.naturalWidth || 1024) * k); c.height = Math.round((img.naturalHeight || 1024) * k);
      const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); ok(c.toDataURL("image/png"));
    };
    img.onerror = bad; img.src = url;
  });
}

/* ---------- narrator: voice + subtitles ---------- */
// Subtitles are cut into short chunks and follow the voice: Gradium audio time, browser word boundaries, or reading pace.
let audio = null, speakId = 0, subTick = null;
function chunks(text) {
  const out = [];
  text.replace(/\s+/g, " ").trim().split(/(?<=[.!?])\s+/).forEach(sent => {
    const w = sent.split(" ");
    if (w.length <= 14) return out.push(sent);
    const parts = sent.split(/(?<=[,;:—])\s+/); let cur = "";
    parts.forEach(p => { if ((cur + " " + p).trim().split(" ").length > 14 && cur) { out.push(cur.trim()); cur = p; } else cur = (cur + " " + p).trim(); });
    if (cur) out.push(cur.trim());
  });
  return out.flatMap(c => { const w = c.split(" "); const r = []; for (let i = 0; i < w.length; i += 16) r.push(w.slice(i, i + 16).join(" ")); return r; });
}
function showSub(text) {
  const box = $("subs"), span = box.querySelector("span");
  if (!text) { box.classList.add("off"); return; }
  span.textContent = text; box.classList.remove("off");
}
function stopSpeak() {
  speakId++; clearInterval(subTick); showSub(null);
  if (audio) { audio.pause(); audio = null; }
  try { speechSynthesis.cancel(); } catch {}
}
function prepareVoice(text) {
  if (!S.voice || !S.gradium || !text) return null;
  return fetch("/api/tts", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text})})
    .then(r => r.ok ? r.blob() : null).catch(() => null);
}
async function narrate(text, prepared) {
  stopSpeak(); if (!text) return;
  const my = speakId, parts = chunks(text), starts = [];
  let acc = 0; parts.forEach(p => { starts.push(acc); acc += p.length + 1; });
  const total = acc, idxAt = pos => { let i = 0; while (i + 1 < starts.length && starts[i + 1] <= pos) i++; return i; };
  let pos = 0, last = -1, done = false, clock = null;
  const finish = () => { done = true; };
  subTick = setInterval(() => {
    if (my !== speakId) return clearInterval(subTick);
    if (clock) pos = clock() * total;
    const i = idxAt(pos); if (i !== last) { last = i; showSub(parts[i]); }
    if (done || (clock && clock() >= 1)) { clearInterval(subTick); setTimeout(() => { if (my === speakId) showSub(null); }, 1800); }
  }, 80);
  showSub(parts[0]);
  const reading = () => { const t0 = Date.now(), ms = Math.max(3000, text.split(" ").length / 2.6 * 1000); clock = () => (Date.now() - t0) / ms; };
  if (!S.voice) return reading();
  if (S.gradium) {
    try {
      const blob = await (prepared || prepareVoice(text));
      if (my !== speakId) return;
      if (blob) {
        audio = new Audio(URL.createObjectURL(blob)); const a = audio;
        a.onended = finish;
        await a.play();
        clock = () => (a.duration && isFinite(a.duration) ? a.currentTime / a.duration : 0);
        return;
      }
    } catch {}
    if (my !== speakId) return;
  }
  try {
    const u = new SpeechSynthesisUtterance(text); u.lang = "en-US"; u.rate = 1.02;
    let gotBoundary = false;
    u.onboundary = e => { gotBoundary = true; clock = null; pos = e.charIndex; };
    u.onend = finish; u.onerror = finish;
    speechSynthesis.speak(u);
    setTimeout(() => { if (!gotBoundary && my === speakId && !done) reading(); }, 1500);  // some voices send no word events
  } catch { reading(); }
}

/* ---------- voice in (browser speech recognition) ---------- */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!SR) $("mic").style.display = "none";
$("mic").onclick = () => {
  if (S.rec) { S.rec.stop(); return; }
  stopSpeak();
  const rec = new SR(); S.rec = rec; rec.lang = "en-US"; rec.interimResults = true;
  $("mic").classList.add("rec");
  rec.onresult = e => {
    $("ta").value = [...e.results].map(r => r[0].transcript).join("");
    if (e.results[e.results.length - 1].isFinal) { rec.stop(); send(); }
  };
  rec.onend = () => { S.rec = null; $("mic").classList.remove("rec"); };
  rec.onerror = () => toast("Microphone not available");
  rec.start();
};

/* ---------- input routing ---------- */
function send() {
  const text = $("ta").value.trim(); if (!text) return; $("ta").value = "";
  if (!S.topic) return startTopic(text);
  if (/^\s*(zoom( in)?|zoom deeper|go deeper|deeper|dive( in)?|more|options|where next\??)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return askOptions(); }
  if (/^\s*(zoom out|back|go back|up)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return zoomOut(); }
  msgUser(text); go({type: "question", value: text});
}
// Inside the tree, zoom out goes back up. At the top it offers 2 fixed bigger pictures that contain the current subject.
function zoomOut() {
  const n = S.nodes[S.cur]; if (!n) return toast("Pick a topic first");
  if (n.parent) return navigate(n.parent);
  askWider(n);
}
async function askWider(node) {
  if (S.busy) return toast("Still drawing…");
  if (!node.wider?.length) {
    const typing = msgTyping();
    try { node.wider = (await api("/api/options", {topic: S.topic, path: titles(node), mode: "wider"})).options; }
    catch (e) { typing.remove(); return msgErr("Could not get bigger pictures: " + e.message); }
    typing.remove();
  }
  msgNote(`See the bigger picture around ${node.title}:`);
  const box = push(el("div", "opts wider"));
  node.wider.forEach(o => {
    const value = o.title + (o.teaser ? " — " + o.teaser : "");
    const b = el("button", "opt", `<span class="ic">${icon(o.kind)}</span><div><b></b><span></span></div>`);
    b.querySelector("b").textContent = "↖ " + o.title; b.querySelector("span:last-child").textContent = o.teaser || "";
    b.onclick = () => {
      if (S.cur !== node.id || node.parent) return node.parent ? navigate(node.parent) : toast("These belong to " + node.title);
      msgUser("↖ " + o.title); goWider(node, value);
    };
    box.appendChild(b);
  });
  msgs.scrollTop = msgs.scrollHeight;
}
async function goWider(root, value) {
  if (S.busy) return toast("Still drawing the last picture…");
  S.busy = true; stopSpeak(); holdZoomOut();
  // the bigger picture becomes the new root of the journey; the old root hangs under it
  const node = {id: "n" + (++S.seq), parent: null, children: {}, via: "out", viaText: value,
                title: value.split(" — ")[0].slice(0, 40), state: "planning"};
  S.nodes[node.id] = node; S.order.push(node.id); root.parent = node.id; root.edgeVia = "out";
  renderGraph();
  status("Zooming out to the bigger picture…");
  const typing = msgTyping();
  try {
    const lvl = await api("/api/level", {topic: S.topic, path: [], current: root.title, action: {type: "wider", value}});
    Object.assign(node, lvl, {state: "drawing"});
    node._childLabel = lvl.contains_label || root.title; node._childId = root.id;
    node.children["part:" + node._childLabel.toLowerCase()] = root.id;
    renderGraph(); msgLevel(node, typing);
    const voice = prepareVoice(node.narration);
    status(`Espresso is drawing “${node.title}”…`);
    const d = await api("/api/draw", {prompt: node.picture_prompt, title: node.title});
    node.svg = d.svg; node.state = "done";
    revealOut(node, node._childLabel);
    status(null);
    setTimeout(() => narrate(node.narration, voice), 600);
    verify(node);
  } catch (e) {
    typing.remove(); msgErr("Something went wrong: " + e.message); releaseZoom(); stopSpeak();
    delete S.nodes[node.id]; S.order = S.order.filter(x => x !== node.id); root.parent = null; delete root.edgeVia;
    renderGraph();
  } finally { S.busy = false; status(null); }
}
function startTopic(topic) {
  topic = topic.trim(); if (!topic) return;
  S.topic = topic; S.nodes = {}; S.order = []; S.cur = null;
  msgs.innerHTML = ""; msgNote("Topic: " + topic); msgUser(topic); renderTree();
  go({type: "start", value: topic});
}

$("chatform").onsubmit = e => { e.preventDefault(); send(); };
$("startform").onsubmit = e => { e.preventDefault(); startTopic($("topic").value); };
$("back").onclick = zoomOut;
$("replay").onclick = () => { const n = S.nodes[S.cur]; if (n) narrate(n.narration); };
$("restart").onclick = () => {
  if (S.busy) return toast("Still drawing…");
  stopSpeak(); S.topic = null; S.cur = null; S.nodes = {}; S.order = []; vp.querySelectorAll(".layer").forEach(l => l.remove());
  $("start").classList.remove("gone"); $("crumbs").innerHTML = ""; $("kindtag").hidden = true; $("replay").hidden = true; $("back").disabled = true; hint(null);
  msgs.innerHTML = ""; welcome(); renderTree(); $("topic").value = ""; $("topic").focus();
};
$("sound").onclick = () => { S.voice = !S.voice; $("sound").classList.toggle("on", S.voice); if (!S.voice) { if (audio) audio.pause(); try { speechSynthesis.cancel(); } catch {} } };
document.querySelectorAll("#qhelp button").forEach(b => b.onclick = () => { $("ta").value = b.dataset.q; send(); });
EXAMPLES.forEach(x => { const b = el("button", "chip"); b.textContent = x; b.onclick = () => startTopic(x); $("examples").appendChild(b); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && S.cur && document.activeElement !== $("ta")) zoomOut(); });

function welcome() { msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next."); }
fetch("/api/config").then(r => r.json()).then(c => {
  S.gradium = c.gradium; $("model").textContent = (c.gradium ? "Gradium voice · " : "browser voice · ") + c.model;
}).catch(() => {});
welcome(); renderTree(); $("topic").focus();
</script>
</body></html>"""


# ----------------------------------------------------------------------------------------------
def load_dotenv():
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    load_dotenv()
    CACHE.mkdir(exist_ok=True)
    port = int(os.environ.get("PORT", "8020"))
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            print(f"Port {p} is busy, trying {p + 1}…")
    else:
        raise SystemExit("No free port found.")

    asked = {}
    for name, env, optional in (("espresso", "ESPRESSO_API_KEY", False), ("gemini", "GEMINI_API_KEY", False),
                                 ("gradium", "GRADIUM_API_KEY", True)):
        KEYS[name] = os.environ.get(env, "").strip()
        if not KEYS[name]:
            label = f"{name.capitalize()} API key" + (" (Enter to skip → browser voice)" if optional else "")
            try:
                KEYS[name] = input(f"{label}: ").strip()
            except EOFError:
                KEYS[name] = ""
            if KEYS[name]:
                asked[env] = KEYS[name]
        if not KEYS[name] and not optional:
            raise SystemExit(f"{env} is required.")
    if asked and input("Save these keys to .env next to this script for next time? [y/N] ").strip().lower() == "y":
        with open(HERE / ".env", "a", encoding="utf-8") as f:
            f.writelines(f"{k}={v}\n" for k, v in asked.items())
        print("Saved to .env (keep it out of git).")

    url = f"http://localhost:{server.server_address[1]}"
    print(f"Deep Zoom → {url}   model: {os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')}   "
          f"voice: {'Gradium' if KEYS['gradium'] else 'browser'}   Ctrl+C to stop")
    webbrowser.open(url)
    server.serve_forever()


if __name__ == "__main__":
    main()
