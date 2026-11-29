"""wonderflow — explore any topic by zooming deeper, one picture at a time.

Espresso (F13) draws every level as labelled vector art, Gemini plans the levels and fact-checks
the pictures, Gradium narrates. Click a label to zoom into it, type "zoom in" for directions,
or ask any question (each answer is a new picture).

LIVE: press "Bring it to life" on any level and the static picture becomes a running simulation (PhET style):
Gemini writes a small model (SimSpec) and binds it to the named vector parts of the Espresso SVG; the browser
integrates it (RK4) and moves the parts. Grab parts with the mouse, tune sliders, watch live plots, ask "what if…".
"experiment: <idea>" lets Gemini design a whole new experiment from scratch.

Run:  python3 deepzoom.py        then open the printed http://localhost:... address
Keys:  ESPRESSO_API_KEY, GEMINI_API_KEY — from the environment, from a .env file next to this script,
       or asked in the terminal. With GRADIUM_API_KEY the narrator speaks with Gradium and the microphone uses Gradium
       speech recognition; DEEPZOOM_VOICE=browser keeps the browser's built-in voice.
Optional: TAVILY_API_KEY (web facts + sources for every level), GEMINI_MODEL (default gemini-4-neon), GRADIUM_VOICE_ID,
          PORT (default 8020), GEMINI_FALLBACK_MODEL (a spare model used while the main one is overloaded or out of
          quota), GEMINI_CONCURRENCY / ESPRESSO_CONCURRENCY (calls in flight per service, default 4).
"""
import base64
import hashlib
import ipaddress
import json
import math
import mimetypes
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

import explainer
import flows
import schemas
import storage
import verification
from exprcheck import EXPR_HELP

HERE = Path(__file__).resolve().parent
CACHE = HERE / "deepzoom_cache"
WEB_DIST = HERE / "web" / "dist"   # the React app (cd web && npm install && npm run build); the classic page stays at /classic
ESPRESSO_URL = os.environ.get("ESPRESSO_API_URL",
                              "https://ls-espresso-openai-yezmxbhcwq-ew.a.run.app/v1/chat/completions")
GEMINI_BASE = os.environ.get("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta")
GRADIUM_URL = os.environ.get("GRADIUM_TTS_URL", "https://api.gradium.ai/api/speech/tts")
GRADIUM_STT_URL = os.environ.get("GRADIUM_STT_URL", "https://api.gradium.ai/api/speech/asr")
TAVILY_URL = os.environ.get("TAVILY_API_URL", "https://api.tavily.com/search")
# Tavily prefers these when they have the topic (a hard filter would leave odd topics with nothing)
TRUSTED = ["wikipedia.org", "britannica.com", "nasa.gov", "nih.gov", "ncbi.nlm.nih.gov", "khanacademy.org", "nationalgeographic.com",
           "sciencedirect.com", "nature.com", "si.edu", "noaa.gov", "usgs.gov", "who.int", "bbc.co.uk", "openstax.org",
           "physics.info", "hyperphysics.phy-astr.gsu.edu", "chem.libretexts.org", "bio.libretexts.org", "phys.libretexts.org",
           "smithsonianmag.com", "scientificamerican.com", "esa.int", "cern.ch", "metoffice.gov.uk", "history.com", "worldhistory.org"]
KEYS = {}
NO_THINKING_LEVEL = {}
LIVE_THINKING = os.environ.get("GEMINI_LIVE_THINKING", "low")   # set to "high" for slower, more careful models
# Planning a level (title, narration, picture prompt, directions): "low" answers in ~10 s instead of 20-40 s at the
# model default, with the same quality. Set GEMINI_LEVEL_THINKING="" to use the model default.
LEVEL_THINKING = os.environ.get("GEMINI_LEVEL_THINKING", "low")

# ----------------------------------------------------------------------------------------------
# Prompts
# ----------------------------------------------------------------------------------------------
SYSTEM_LEVEL = """You are the engine of WONDERFLOW, an educational explorer for school students, university students and teachers.
The learner starts from a topic and keeps zooming deeper into it, one picture at a time. Every level is ONE picture drawn by the
Espresso vector model (it returns labelled vector art: drawings, textbook diagrams, charts/timelines, maps), plus a short spoken narration.

Return ONLY a JSON object:
{"lens": "the field and point of view of the WHOLE journey in one line: 'classical mechanics: how a simple pendulum swings', 'human biology: how the eye turns light into sight', 'history: daily life in the Roman Colosseum'. When JOURNEY LENS is given, copy it unchanged",
 "title": "2-5 words naming what this level shows",
 "subject": "the plain textbook name of the thing in the picture, 1-5 words: 'the human heart', 'a first-class lever', 'a black hole'",
 "narration": "the spoken text",
 "picture_kind": "drawing" | "diagram" | "chart" | "map",
 "picture_prompt": "the exact request for Espresso",
 "zoom_targets": ["the parts or aspects that will be labelled in the picture and are worth zooming into next (count as given by DEPTH)"],
 "directions": [{"title": "2-4 words", "teaser": "max 12 words, why it is fascinating", "kind": "drawing" | "diagram" | "chart" | "map"}],
 "wider": [{"title": "2-4 words", "teaser": "max 12 words", "kind": "drawing" | "diagram" | "chart" | "map"}],
 "contains_label": "only for a zoom-OUT level: the exact label text that names the previous subject in this picture, else empty"}

Content rules:
- Accuracy first. Only well-established facts that a textbook or encyclopedia would state. No myths, no invented numbers. If unsure, leave it out.
- Narration: length as given by DEPTH (words), shown as subtitles while it is spoken: short sentences (max 14 words each), warm storyteller voice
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
- Keep the LENS of the CURRENT PICTURE. A label means what it does in that picture's subject and science, not the everyday object
  with the same name. In a physics or engineering diagram, zoom into the physics of the part (a pendulum's "String" -> tension and
  the forces along the string, the length that sets the period; a "Spring" -> Hooke's law), never the material it is made of
  (yarn, fibres, weaving). In an anatomy picture, zoom into the organ's structure and function; in a map, into the place.
  Go to the material or a much smaller scale only when the current picture is about that or the learner asks for it.
- An EXPERIMENT picture is a physics or chemistry setup: every zoom stays inside that experiment's science.
- JOURNEY LENS: every level of the journey stays inside it, whatever is clicked or asked. Read every label and every question
  as it is meant inside the lens. Leave the lens only when the learner explicitly asks for something outside it.
- subject and picture_prompt ALWAYS name the thing together with its context: "a pendulum string under tension", "the bob of a
  simple pendulum", "the lens of the human eye" - never a bare "string", "bob" or "lens". The drawing model sees nothing but these
  words: a bare word makes it draw whatever it knows by that name (a rope, an electrical cable, yarn, a creature).

Rules for picture_prompt (Espresso turns words into exactly one picture and remembers nothing, so put everything into the prompt):
- Begin with the kind of picture: "a labelled diagram of ...", "cross-section of ..., labelled", "a <thing>, side view",
  "timeline of ...: <event> <year>, ...", "bar chart of ...: <name> <value>, ...", "flowchart of ...", "map of ... with ... marked".
- Drawings and diagrams: SHORT and plain, at most 20 words: the thing by its ordinary textbook name and the view (side view,
  cross-section, close-up, cutaway). Espresso has exact textbook diagrams for standard subjects and labels them correctly by
  itself. Long requests, unusual adjectives ("active rotating ...", "anatomy of ...") and long lists of labels to force make
  it invent a wrong object with nonsense parts. Name at most 3 parts, only when the picture is about exactly those.
  zoom_targets are the parts you expect it to label.
- Charts and timelines must contain every data value explicitly (these may be long). Maps name the place and what to mark.
- English, at most 500 characters, no style or colour instructions unless they matter scientifically.
- Choose: "drawing" for a first look at a real object or creature, "diagram" for structure/anatomy/mechanisms,
  "chart" for numbers, timelines and processes, "map" for places, routes and geography."""

SYSTEM_OPTIONS = """You suggest where to go next in WONDERFLOW, an educational explorer where every level is one labelled picture.
Return ONLY JSON: {"options": [{"title": "2-4 words", "teaser": "max 12 words, why it is fascinating", "kind": "drawing"|"diagram"|"chart"|"map"}]}
with exactly 3 options. They must fit this topic and the current depth, go deeper than the current level, take clearly different
angles (for example structure inside, how it works, history, numbers, where in the world, an even smaller scale), and use
different picture kinds when that makes sense. Only angles that can be explained with well-established facts."""

SYSTEM_WIDER = """You suggest how to zoom OUT in WONDERFLOW, an educational explorer where every level is one labelled picture.
Return ONLY JSON: {"options": [{"title": "2-4 words", "teaser": "max 12 words", "kind": "drawing"|"diagram"|"chart"|"map"}]}
with exactly 2 options: bigger wholes that CONTAIN the current level's subject as a labelled part. Put the most natural physical
container first (eye -> the human head), then a system or context it belongs to (eye -> eye and brain)."""

SYSTEM_VERIFY = """You are a strict fact-checker for educational pictures used by students and teachers. You receive a rendered
picture and what it was meant to show. Look for factual errors a teacher would object to: wrong or misplaced labels, wrong structure,
impossible proportions, wrong data. Ignore artistic style, colours, fonts and small layout issues.
A picture of a DIFFERENT THING than meant, or one outside the JOURNEY LENS (an electrical cable, a rope or yarn for a pendulum
string, a creature for a machine part), is severity "major" and score at most 2; its better_prompt names the meant thing together
with its context ("a labelled diagram of a pendulum string under tension").
Return ONLY one JSON object with all five keys:
{"ok": true|false, "severity": "none" | "minor" | "major", "issues": ["max 3 issues, each max 20 words; empty list if ok"],
 "score": 0-10 how well a teacher could use this picture for this subject, "better_prompt": "only when severity is major: a short,
 plain request (max 15 words) for a simple picture of the same subject that a vector drawing model can get right; else empty"}
severity is "major" ONLY when the picture is useless for teaching this: it shows a different or unrecognisable object, or most
labels are nonsense or gibberish. A recognisable picture of the subject that is simplified, lacks parts, or lacks things the
narration mentions is at most "minor" (missing parts are never "major")."""

ACTIONS = {
    "start": 'Create the first level: an inviting overview picture of "{value}" with its main parts labelled.',
    "part": ('The learner clicked the label "{value}" in the current picture. Zoom into "{value}" AS IT MATTERS IN THE CURRENT '
             'PICTURE: show it in more detail, one level deeper, through the same lens (see CURRENT PICTURE).'),
    "option": 'The learner chose this direction: "{value}". Create that level.',
    "wider": ('The learner zoomed OUT from "{current}" to see the bigger picture: "{value}". Create a WIDER level that contains '
              '"{current}" as one of its labelled parts. In picture_prompt name that part with a short, plain label (for example '
              '"Eye") and list it among the labels; put exactly that label text in contains_label. The narration explains how '
              '"{current}" fits into this bigger whole. directions must go into parts of this bigger whole.'),
    "question": ('The learner asked: "{value}". Start the narration with an accurate, direct answer, then continue the story. '
                 "The picture must show the answer."),
}


SYSTEM_SIM = """You turn a static textbook picture into a running, interactive simulation (PhET style) for WONDERFLOW LIVE.
The picture is vector art drawn by the Espresso model. You receive it as a PNG, plus its SVG VIEWBOX and PARTS: every named vector
part with its geometry in SVG user units (x grows to the RIGHT, y grows DOWN). You write a small mathematical model and bind its
variables to the parts, so the picture itself starts to move. The learner then grabs the moving parts with the mouse, drags
sliders and watches live plots.

Return ONLY a JSON object (a SimSpec):
{"template": "pendulum|oscillator|projectile|incline|mechanism|flow_loop|population|circuit|control_loop|reaction|thermal|cycle|custom_ode",
 "title": "2-6 words",
 "explain": "2 short sentences: what is simulated and what the learner should try",
 "state":  [{"id": "theta", "label": "Angle", "unit": "rad", "init": 0.349}, {"id": "omega", "label": "Angular velocity", "unit": "rad/s", "init": 0}],
 "params": [{"id": "g", "label": "Gravity", "unit": "m/s²", "min": 1, "max": 25, "value": 9.81},
            {"id": "L", "label": "String length", "unit": "m", "min": 0.3, "max": 3, "value": 1},
            {"id": "c", "label": "Air damping", "unit": "1/s", "min": 0, "max": 1, "value": 0.05}],
 "derived": [{"id": "T", "label": "Period", "unit": "s", "expr": "2*pi*sqrt(L/g)"}],
 "equations": {"theta": "omega", "omega": "-(g/L)*sin(theta) - c*omega"},
 "drawn": {"theta": 0.349},
 "time_scale": 1,
 "bindings": [{"part": "string", "attr": "rotate", "expr": "deg(theta)", "origin": [0, 0], "increase_moves": "right"},
              {"part": "bob", "attr": "rotate", "expr": "deg(theta)", "origin": [0, 0], "increase_moves": "right"}],
 "attach": [],
 "vectors": [{"label": "Gravity", "at": "bob", "dx": "0", "dy": "g*6", "color": "#B5432F"}],
 "trails": [{"part": "bob", "color": "#0047FF"}],
 "flows": [],
 "plots": [{"title": "Angle vs time", "series": ["theta"]}, {"title": "Phase portrait", "x": "theta", "y": "omega"}],
 "events": [{"when": "abs(theta) > 1.5", "say": "That is a huge swing. The small-angle formula no longer holds."}],
 "challenge": {"goal": "Make the period exactly 2 seconds", "check": "abs(T - 2) < 0.03"},
 "what_if": ["What if we were on the Moon?", "Make the string four times longer", "Remove the air"]}

MODEL
- SI units. 1-6 state variables, first-order ODEs (a velocity is its own state variable). "equations" has one expression per
  state id: its time derivative. Physically correct, including signs. Keep every number finite (never divide by something that can be 0).
- 2-5 params: the ones a learner wants to play with, default = the real typical value, range wide enough to see a clear change.
  Add light damping/friction where it exists in reality so motion settles slowly.
- "init" is the start of the run and should be interesting (displaced from equilibrium, or ready to launch).
- "derived": useful readouts (period, energy, speed, force); they may only use ids declared before them.
- "time_scale": simulated seconds per real second (1 for everyday motion; larger for slow things like orbits or populations).
- Instant changes (a bounce, a stop, a collision, hitting the ground) go into events with "set":
  {"when": "y <= 0 && vy < 0", "set": {"vy": "-e*vy", "y": "0"}}. "set" may only assign state ids. "say" is a short spoken remark.
  An event's "set" runs at EVERY step while "when" is true, so write "when" so that the set itself makes it false again
  (after the bounce vy > 0, so "vy < 0" is false). A time guard such as "t - t_last > 0.2" does NOT make it fire once.
  To time or count something (one full swing, a lap) use a state flag with equation 0, set by two events:
  {"when": "theta < 0 && armed < 0.5", "set": {"armed": "1"}} and
  {"when": "theta >= 0 && armed > 0.5", "set": {"period": "t - t_last", "t_last": "t", "armed": "0"}}.

BINDINGS (how the picture moves)
- Keys ending in -2, -3 … are SEPARATE objects that share a name (see "note"): two crates, two wheels, left and right shoe.
  Use their bbox and the picture to decide, object by object, what really moves. A bystander object stays unbound.
- "part" MUST be one of the PARTS keys, exactly as given. Bind only what changes. Parts that move together (bob and string) each get
  their own binding with the same expr and origin. Leave static parts (ceiling, ground, axes, ghost outlines) unbound.
- attr: translateX, translateY (SVG units), rotate (degrees about "origin"), scale / scaleX / scaleY (factor about "origin"),
  opacity (0..1), fill or stroke (with "range": [lo, hi] and "colors": ["#hex", "#hex"]), strokeWidth, dashFlow (dashes running
  along a line, units/s).
- EVERY translateX, translateY and rotate binding MUST carry "increase_moves": "left" | "right" | "up" | "down": the direction
  on screen in which this part (its centre) moves when the PHYSICAL QUANTITY in the expr (its state variable) INCREASES. The
  engine measures your expression and fixes its sign from this, so only the physics matters: height y grows -> the ball moves
  "up"; a pendulum angle measured to the right grows -> bob and string move "right"; distance s slid down a ramp that descends
  to the left grows -> "left".
- An object at the end of a rotating arm may also be bound by position instead of rotation:
  translateX "Lpx*sin(theta)" + translateY "Lpx*cos(theta)". To make a rod or string longer, scale IT about its fixed end and
  translate the object at its end; do not scale the object itself.
- "origin": [x, y] in SVG units taken from the PARTS geometry (the real pivot, hinge or fixed end), or "center", "top", "bottom",
  "left", "right" of the part's own box.
- In SVG, y grows DOWN. The equilibrium of the model must be the real one on screen (a pendulum hangs straight down from its pivot).
- "drawn" says which state the picture was drawn in (read it off the geometry: a pendulum whose string goes from [0,0] to
  [116,320] is 20 degrees to the right, so theta = 0.349). The engine uses that pose as the reference, so write ABSOLUTE
  expressions ("deg(theta)", "y*120", "1 + x/0.4") and just make "drawn" match the picture. If "drawn" is omitted it equals init.
- Convert metres to SVG units with a scale read from the geometry (a 340-unit string that is L = 1 m means 340 units per metre).
  Typical motion should span 5-30% of the viewBox and stay inside it. The camera widens a little when a part leaves the
  frame, but motion that never ends (a pushed crate, a rolling cart) needs an event that stops it or starts the run again
  before it has travelled about one viewBox width. Text labels follow their parts automatically: never bind them.
- Springs, ropes and rods between a fixed point and a moving part: scale them about the fixed end so they stay attached,
  e.g. scaleY "(rest_len_px + y*px_per_m) / rest_len_px" with origin at the fixed end.
- Existing arrow parts (force arrows in a free-body diagram): scale them about their tail with the force magnitude.
- The learner can grab any part whose transform depends on a state variable or a parameter, so bind the main objects to state.

ATTACH (parts that ride on other parts)
- "attach": [{"part": "load", "to": "beam", "mode": "pin"}, {"part": "load-distance", "to": "beam", "mode": "rigid"}].
  An attached part inherits the motion of the part it sits on. Bind the motion ONCE, on the carrying part (the beam, the cart,
  the wheel), and attach everything it carries: it then stays connected exactly, at every angle. NEVER repeat the carrier's
  rotate or translate on the things it carries.
- mode "rigid" (default): turns together with the carrier (a dimension line drawn along a beam, spokes of a wheel, a load
  bolted on). mode "pin": only follows its contact point and stays upright (a weight or bucket hanging from a beam end, a
  vertical force arrow acting on the beam, a passenger).
- An attached part may still have bindings of its own; they are applied first, in the carrier's drawn frame: translateX on a
  weight attached to a horizontal beam slides it along the beam, and the beam's rotation then carries it.
- A part that rotates about a point inside itself (a see-saw beam on its pivot, a wheel, a gear) uses
  "increase_moves": "clockwise" or "counterclockwise" (as seen on screen) instead of up/down/left/right.
- Textbook diagrams are often not to scale: read pixel distances from the PARTS geometry, never from the numbers in labels.
- THINGS HAVE SIZE. A slider or state that moves a part along its carrier must keep it ON the carrier. "drawn" gives every
  such parameter the value the picture really shows (a mass 146 units from the pivot at 50 units per metre is drawn at
  d = 2.92, not at a round number you prefer), and its max is the value at the carrier's end (beam half-length / scale).
  Add events that stop state variables at physical limits: the end of a ramp, the ground, a wall, a fully compressed spring.

EXTRAS (optional, use what teaches)
- vectors: up to 4 live arrows drawn on top: "at" is a PARTS key (preferred: the arrow then travels with that part) or a fixed
  [x, y]; "dx", "dy" in SVG units (dy positive = down), scaled so a typical arrow is 30-120 units long. Short labels ("Push"). Do not add vectors that duplicate arrow parts already in the picture.
- trails: the path traced by a moving part (projectiles, pendulums, orbits).
- flows: {"along": "<PARTS key whose shape is a line or path>", "speed": "expr, units/s", "count": 10, "color": "#hex"}:
  dots running along a path (blood, water, electric current).
- plots: 1-2. Time plot {"title", "series": [ids]} or phase plot {"title", "x": id, "y": id}; ids from state/derived.
- challenge: one playful, checkable goal. "check" is a boolean expression that turns true when the learner solved it. It MUST
  be false with the start values and reachable with the sliders or by dragging (not trivially, not impossible).
- what_if: 3 short questions the learner could ask next.

""" + EXPR_HELP

SYSTEM_WHATIF = """You are the lab partner in WONDERFLOW LIVE. A simulation (SimSpec) is running on a textbook picture. The learner
says what to change or asks "what if ...". You change the running experiment and explain the effect.

Return ONLY JSON:
{"say": "1-3 short spoken sentences: what you changed and what the learner will now see and why",
 "params": {"<existing param id>": new_value},
 "state": {"<state id>": new_value},
 "restart": true|false,
 "patch": { only when the MODEL itself must change: any of "params" (new or changed param objects), "state" (new state objects),
            "derived", "equations" (only the ids that change), "bindings", "vectors", "trails", "flows", "plots", "events",
            "challenge", "what_if", "explain", "time_scale" }}

Rules:
- Prefer the smallest change. "Stiffer spring", "on the Moon", "twice as heavy" are just "params" (values may go beyond the old
  range). "Pull it further", "start from rest" are "state" (+ "restart": true to begin the run again from init).
- Use "patch" only for new physics ("add air drag", "add a second force", "make it bounce"). In "patch", lists of objects with
  ids (params, state, derived) are merged by id; "equations" is merged by state id; every other list REPLACES the old one, so
  repeat the entries you want to keep. A new param needs id, label, unit, min, max, value.
- Bindings may only use the given PARTS KEYS. Keep the model physically correct, SI units.
- If the learner asks a pure question, answer it in "say" and change nothing.
- "what_if": when the situation changed, offer 3 fresh follow-up questions in patch.what_if.

""" + EXPR_HELP

SYSTEM_EXPERIMENT = """You design hands-on virtual experiments (PhET style) for WONDERFLOW LIVE, for school and university students.
From the learner's idea you create ONE experiment: a simple textbook diagram that the Espresso vector model will draw, and a model
brief that the next step turns into a running simulation the learner can grab, drag and tune with sliders.

Return ONLY JSON:
{"lens": "the field and point of view of this experiment in one line: 'classical mechanics: how a simple pendulum swings'",
 "title": "2-5 words",
 "subject": "the plain textbook name of the setup, 1-5 words: 'a simple pendulum', 'a first-class lever', 'a block on an inclined plane'",
 "narration": "spoken, length as given by DEPTH (words): what this experiment shows, the key law in plain words, and what to try (drag this, change that). Short sentences, plain text, speak to the learner as you.",
 "picture_prompt": "the exact request for Espresso",
 "zoom_targets": ["the labelled parts of the picture (count as given by DEPTH)"],
 "sim_brief": "for the simulation step: state variables with units and start values, the governing equations, which labelled part moves how (rotates about which point, slides along what, stretches from which end), 3-5 parameters with realistic default values and ranges, instant events (bounces, stops), and one playful challenge with a checkable goal"}

Rules for picture_prompt (Espresso turns words into exactly one picture and remembers nothing):
- Ask for a clean side-view textbook diagram in textbook wording: "a labelled diagram of a simple pendulum: a bob on a string
  hanging from a support, pulled 20 degrees to the right", "free-body diagram of a block on a 30 degree incline with friction",
  "a labelled diagram of a block hanging from a ceiling on a vertical coil spring".
- Every object that must move on its own is a separate, named, labelled part (bob, string, block, spring, cart, ball, lever arm,
  pivot, piston ...). 3-7 parts in total. No decoration, no perspective, no people, no background scenery.
- Draw the system in the pose where the run starts (pendulum pulled aside, ball at the top, spring stretched).
- English, at most 400 characters.

Any domain works: mechanics, waves, electricity, heat, control engineering, biology (populations, heart, neuron), chemistry.
Accuracy first: real laws, real constants, SI units. Pick the simplest model that shows the idea."""

SYSTEM_EXPERIMENTS = """You suggest virtual experiments (PhET style) for WONDERFLOW LIVE: each one becomes a simple textbook diagram
that moves, with parts the learner can drag and sliders to tune.
Return ONLY JSON: {"options": [{"title": "2-4 words", "teaser": "max 12 words: what you will discover", "idea": "one sentence describing the setup to build"}]}
with exactly 3 options. They must fit the topic and the current level, be clearly different from each other, and be simple
enough for a small mathematical model (a few moving parts, 1-6 variables). Prefer setups with something to grab and a surprise."""


# ----------------------------------------------------------------------------------------------
# API clients
# ----------------------------------------------------------------------------------------------
def scrub(s):
    """Upstream error bodies may echo a credential: never pass a key value on to the browser or the log."""
    s = str(s)
    for k in KEYS.values():
        if k and len(k) >= 8:
            s = s.replace(k, "***")
    return s


def log(msg):
    try:
        print(msg, flush=True)
    except Exception:   # a closed terminal or an unprintable character (lone surrogate) must never fail a request
        pass


class ApiError(Exception):
    def __init__(self, status, message, retry_after=None):
        super().__init__(scrub(message))
        self.status = status
        self.retry_after = retry_after   # seconds the upstream asked us to wait (Retry-After / Gemini RetryInfo), or None


def retry_delay(headers, err):
    """How long the upstream asked us to wait: Gemini puts it in error.details[RetryInfo].retryDelay ("37s", "1.5s"),
    other services in a Retry-After header (seconds). None when neither says."""
    for d in (err.get("details") if isinstance(err, dict) and isinstance(err.get("details"), list) else []):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s\s*", str(d.get("retryDelay", ""))) if isinstance(d, dict) else None
        if m:
            return float(m.group(1))
    try:
        v = float((headers or {}).get("Retry-After") or "")
        return v if v >= 0 else None
    except (TypeError, ValueError):
        return None


def post(url, body, headers, timeout):
    """Local failures (socket timeout, DNS, refused connection) become 504; callers never retry those."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        err = None
        try:
            err = json.loads(raw)["error"]
            msg = err["message"]
        except (ValueError, KeyError, TypeError):
            msg = raw[:300]
        raise ApiError(e.code, msg, retry_delay(e.headers, err))
    except Exception as e:  # timeout, DNS, connection
        raise ApiError(504, str(e))


# ----------------------------------------------------------------------------------------------
# Upstream pacing: one queue per service for the whole server, polite retries, a spare Gemini model
# ----------------------------------------------------------------------------------------------
def env_num(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


class Limiter:
    """Every thread of the server shares one Limiter per upstream service: at most `concurrent` calls in flight and at
    least `gap` seconds between two starts. A level change fires several calls at once (plan, fact-check, simulation,
    Espresso's two drawings); without a shared queue they hit the provider's rate limit together and all come back 429.
    cool() pauses every new call after a 429, so the other threads stop knocking too. Quotas are per model, so the pause
    is per key (the Gemini model): a spare model is not held up by the main one's quota."""

    def __init__(self, name, concurrent, gap):
        self.name, self.gap = name, gap
        self.slots = threading.BoundedSemaphore(max(1, int(concurrent)))
        self.lock = threading.Lock()
        self.next_start, self.cool_until = 0.0, {}

    def busy(self):
        e = ApiError(503, f"{self.name} is busy right now — please try again.")
        e.queued = True   # our own queue ran out of time: says nothing about the model's health
        return e

    def acquire(self, deadline, key=None):
        """Waits for a slot and our turn; ApiError 503 when that would pass `deadline` (time.monotonic())."""
        if not self.slots.acquire(timeout=max(0.0, deadline - time.monotonic())):
            raise self.busy()
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start, self.cool_until.get(key, 0.0))
            if start > deadline:
                self.slots.release()
                raise self.busy()
            self.next_start = start + self.gap
        if start > now:
            time.sleep(start - now)

    def release(self):
        self.slots.release()

    def cooling(self, key=None):
        """Seconds left of the 429 pause for `key` (0 when none)."""
        with self.lock:
            return max(0.0, self.cool_until.get(key, 0.0) - time.monotonic())

    def cool(self, seconds, key=None):
        with self.lock:
            self.cool_until[key] = max(self.cool_until.get(key, 0.0), time.monotonic() + seconds)


GEMINI_LIMIT = Limiter("Gemini", env_num("GEMINI_CONCURRENCY", 4), env_num("GEMINI_GAP", 0.2))
ESPRESSO_LIMIT = Limiter("Espresso", env_num("ESPRESSO_CONCURRENCY", 4), 0.55)   # Espresso allows 2 requests per second
UPSTREAM_DEADLINE = 125   # seconds for one call with all its retries: the browser gives up on most routes at 130 s
MAX_WAIT = 20             # a longer wait asked by the upstream (a used-up quota) fails at once instead of hanging
OVERLOADED = (429, 500, 502, 503)


def backoff(attempt):
    """1 s, 2 s, 4 s … with ±50 % jitter, so threads that failed together do not all come back together."""
    return min(8.0, 2.0 ** attempt) * (0.5 + random.random())


def call_upstream(limiter, send, retries, deadline, retry_on=OVERLOADED, key=None):
    """send(timeout) -> answer, through `limiter`. Retries `retry_on` statuses `retries` times with backoff (or the wait
    the upstream asked for). A local timeout (504) is never retried: it would only add another two minutes.
    After a 429 the wait is a cooldown on the shared queue, so every thread calling the same `key` waits it out once."""
    attempt = 0
    while True:
        wait = 0.0
        limiter.acquire(deadline, key)
        try:
            return send(min(120, max(1.0, deadline - time.monotonic())))
        except ApiError as e:
            if e.status not in retry_on:
                raise
            wait = e.retry_after if e.retry_after is not None else backoff(attempt)
            if e.status == 429:
                limiter.cool(min(wait, MAX_WAIT), key)
            if attempt >= retries or wait > MAX_WAIT or time.monotonic() + wait + 5 > deadline:
                if e.status == 429 and e.retry_after is not None and e.retry_after > MAX_WAIT:
                    raise ApiError(429, f"{limiter.name} quota is used up for now — try again in about "
                                        f"{math.ceil(e.retry_after)} s.", e.retry_after)
                raise
            log(f"    {limiter.name} {e.status}: retry in {wait:.1f} s")
            attempt += 1
            if e.status == 429:
                wait = 0.0   # the cooldown above makes the next acquire() wait
        finally:
            limiter.release()
        if wait:
            time.sleep(wait)


class ModelHealth:
    """Remembers which Gemini model keeps answering 'overloaded'. After `trips` such failures within `window` seconds
    the model rests for `rest` seconds and calls go straight to the spare model (GEMINI_FALLBACK_MODEL)."""

    def __init__(self, trips=3, window=60.0, rest=90.0):
        self.trips, self.window, self.rest = trips, window, rest
        self.lock, self.fails, self.resting = threading.Lock(), {}, {}

    def failed(self, model):
        with self.lock:
            now = time.monotonic()
            fails = [t for t in self.fails.get(model, []) if now - t < self.window] + [now]
            self.fails[model] = fails
            if len(fails) >= self.trips and self.resting.get(model, 0) <= now:
                self.resting[model] = now + self.rest
                log(f"    Gemini {model} keeps failing: using the spare model for {self.rest:.0f} s")

    def ok(self, model):
        with self.lock:
            self.fails.pop(model, None)

    def is_resting(self, model):
        with self.lock:
            return self.resting.get(model, 0) > time.monotonic()


GEMINI_HEALTH = ModelHealth()


def gemini_models():
    """The models to try, in order: the main one, then the spare one (if set). A main model that is resting, or still
    waiting out a quota pause of more than 2 s, goes last."""
    main = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
    spare = os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
    if not spare or spare == main:
        return [main]
    tired = GEMINI_HEALTH.is_resting(main) or GEMINI_LIMIT.cooling(main) > 2
    return [spare, main] if tired else [main, spare]


NO_SCHEMA = {}   # model -> True when it does not know responseJsonSchema at all


def gemini_once(model, system, contents, thinking, schema, deadline, retries):
    """One model's raw answer, through the shared Gemini queue."""
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
            "generationConfig": {"responseMimeType": "application/json"}}
    url, headers = f"{GEMINI_BASE}/models/{model}:generateContent", {"x-goog-api-key": KEYS["gemini"]}
    use_schema = schema is not None and not NO_SCHEMA.get(model)
    while True:
        cfg = body["generationConfig"]
        if thinking and not NO_THINKING_LEVEL.get(model):
            cfg["thinkingConfig"] = {"thinkingLevel": thinking}
        else:
            cfg.pop("thinkingConfig", None)
        if use_schema:
            cfg["responseJsonSchema"] = schema
        else:
            cfg.pop("responseJsonSchema", None)
        try:
            raw, _ = call_upstream(GEMINI_LIMIT, lambda timeout: post(url, body, headers, timeout), retries, deadline,
                                   key=model)
            return raw
        except ApiError as e:
            msg = str(e).lower()
            if e.status == 400 and use_schema and "schema" in msg:
                # "too many states for serving" (a schema too complex for this model) or an unknown field: the answer
                # without a schema is still validated and repaired as before, so lose the schema, never the answer
                log(f"    Gemini {model} refused the answer schema: {str(e)[:120]}")
                if "unknown name" in msg or "cannot find field" in msg:
                    NO_SCHEMA[model] = True
                use_schema = False
                continue
            # Only an error about the thinking level means this model does not take one; any other 400 (a bad image,
            # an invalid argument) must not switch every later call to the slow model default.
            if e.status != 400 or "thinkingConfig" not in cfg or "think" not in msg:
                raise
            NO_THINKING_LEVEL[model] = True   # remember and use the model default from now on


def gemini(system, parts, thinking=None, schema=None, repair=None):
    """thinking: None = model default, or "low" for the interactive live path (several times faster).
    schema: the answer's JSON schema (schemas.py): Gemini then answers in exactly that shape.
    repair: (previous answer, what was wrong) for a second try: Gemini sees its own answer as its earlier turn and fixes
    it, instead of writing a new one from scratch that can break what was already right.
    Calls go through one shared queue (GEMINI_LIMIT); an overloaded main model falls back to GEMINI_FALLBACK_MODEL."""
    deadline = time.monotonic() + UPSTREAM_DEADLINE
    contents = [{"role": "user", "parts": parts}]
    if repair:
        prev, fix = repair
        contents += [{"role": "model", "parts": [{"text": json.dumps(prev, ensure_ascii=False)}]},
                     {"role": "user", "parts": [{"text": fix}]}]
    models = gemini_models()
    raw = None
    for i, model in enumerate(models):
        last = i == len(models) - 1
        try:   # with a spare model waiting, one quick retry and then switch: that is faster than waiting out an overload
            raw = gemini_once(model, system, contents, thinking, schema, deadline, retries=3 if last else 1)
            GEMINI_HEALTH.ok(model)
            break
        except ApiError as e:
            if e.status not in OVERLOADED or getattr(e, "queued", False):
                raise
            GEMINI_HEALTH.failed(model)
            if last or time.monotonic() + 5 > deadline:
                raise
            log(f"    Gemini {model} {e.status}: trying {models[i + 1]}")
    data = None
    try:
        data = json.loads(raw)
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        # compact the answer so the reason (finishReason SAFETY / MAX_TOKENS, promptFeedback) fits in the first 200 chars
        why = json.dumps(data, ensure_ascii=False, separators=(",", ":")) if data is not None \
            else re.sub(r"\s+", " ", raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw))
        raise ApiError(502, f"Gemini returned no answer: {why[:200]}")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        out = json.loads(text)
    except ValueError:
        raise ApiError(502, f"Gemini did not return JSON: {text[:200]}")
    if isinstance(out, list) and len(out) == 1 and isinstance(out[0], dict):
        out = out[0]   # JSON mode sometimes wraps the object in a list
    if not isinstance(out, dict):
        raise ApiError(502, "Gemini did not return a JSON object")
    return out


# Espresso pictures go into the page with innerHTML: drop everything that can run code or navigate. Comments, <style>,
# ids, styles and data-* stay (the engine indexes parts by data-part and by <!--name--> comments). Patterns are matched
# without trusting the markup's structure, so odd nesting or quoting can only remove more, never let an attribute through.
_SVG_NAMES = (r"(?:[\w.-]+:)?(?:script|foreignobject|iframe|frame|frameset|object|embed|applet|form|set|animate[a-z]*"
              r"|base|meta|link)")
_SVG_BLOCK = re.compile(r"<(" + _SVG_NAMES + r")(?=[\t\n\f\r />])[^>]*?(?:/>|>.*?</\1[\t\n\f\r ]*>)", re.I | re.S)
_SVG_TAG = re.compile(r"</?" + _SVG_NAMES + r"(?=[\t\n\f\r />])[^>]*>", re.I)
_SVG_A = re.compile(r"</?(?:[\w.-]+:)?a(?=[\t\n\f\r />])[^>]*>", re.I)   # unwrap links, keep their children
# An attribute name always follows whitespace, '/' or a closing quote (HTML tokenizer); the value is only looked at, so a
# safe href's value is still scanned for attributes hidden inside it. An unquoted value is cut at '<': what is left of it
# can only become a harmless name, and a label such as "one = 1</text>" keeps its closing tag.
_SVG_ATTR = re.compile(r"(?<=[\t\n\f\r /\"'])(on[a-z]+|(?:[\w.-]+:)?href)[\t\n\f\r ]*=[\t\n\f\r ]*"
                       r"(?=(\"[^\"]*\"|'[^']*'|[^\t\n\f\r ><]*))", re.I)


def sanitize_svg(svg):
    s, prev = str(svg), None
    while s != prev:   # repeat until stable: a removal must never join its neighbours into a new tag or attribute
        prev, s = s, _SVG_A.sub("", _SVG_TAG.sub("", _SVG_BLOCK.sub("", s)))
        out, pos = [], 0
        while True:
            m = _SVG_ATTR.search(s, pos)
            if not m:
                break
            val = m.group(2).strip("\"'").strip().lower()
            tag = re.match(r"<\s*(?:[\w.-]+:)?([\w.-]+)", s[s.rfind("<", 0, m.start()):m.start()] or "")
            pic = bool(tag) and tag.group(1).lower() in ("image", "feimage")   # data: pictures only where a picture goes
            if m.group(1).lower().startswith("on") or not (val.startswith("#") or (pic and val.startswith("data:image/"))):
                out.append(s[pos:m.start()] + " ")   # drop name and value
                pos = m.end() + len(m.group(2))
            else:
                out.append(s[pos:m.end()])
                pos = m.end()
        s = "".join(out) + s[pos:]
    return s


def cache_put(f, text):
    """Atomic write: a crash or a parallel reader never sees a half-written cache file."""
    tmp = f.with_name(f"{f.name}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", errors="replace")   # a lone surrogate must not leave a broken file
        os.replace(str(tmp), str(f))
    except OSError as e:   # a full disk or a missing folder costs the cache entry, never the answer
        log(f"    cache write failed: {e}")
        try:
            tmp.unlink()
        except OSError:
            pass


def cache_get(f):
    """A cached JSON object, or None (missing or corrupt: the corrupt file is removed and the result rebuilt)."""
    try:
        out = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(out, dict):
            return out
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        pass
    try:
        f.unlink()
    except OSError:
        pass
    return None


ESPRESSO_LOCKS, ESPRESSO_GUARD = {}, threading.Lock()


def espresso(prompt):
    """Returns (svg, cached). Cached on disk so repeated demo paths are instant."""
    f = CACHE / (hashlib.sha1(prompt.encode()).hexdigest()[:20] + ".svg")
    with ESPRESSO_GUARD:
        lock = ESPRESSO_LOCKS.setdefault(f.name, threading.Lock())
    with lock:   # one paid request per prompt: a second caller (the browser asking for alt_prompt) waits for the cache
        try:
            svg = f.read_text(encoding="utf-8")
            if "<svg" in svg.lower():   # anything else (an empty answer cached by an older version) is a miss
                return sanitize_svg(svg), True
        except (OSError, ValueError):
            pass
        body = {"model": "espresso", "messages": [{"role": "user", "content": prompt}], "labels": True}
        auth = {"Authorization": f"Bearer {KEYS['espresso']}"}
        raw, _ = call_upstream(ESPRESSO_LIMIT, lambda timeout: post(ESPRESSO_URL, body, auth, timeout), 2,
                               time.monotonic() + DRAW_DEADLINE - 5, retry_on=(429, 502, 503))
        try:
            svg = json.loads(raw)["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            raise ApiError(502, "Espresso returned no picture")
        if not isinstance(svg, str) or "<svg" not in svg.lower():   # never cache an empty answer or a refusal
            raise ApiError(502, "Espresso returned no picture")
        svg = sanitize_svg(svg)
        cache_put(f, svg)
        return svg, False


def txt(v, n):
    return str(v if v is not None else "")[:n]


def clean_path(p):
    return [str(x)[:120] for x in p][-12:] if isinstance(p, list) else []


def api_stt(audio, words):
    """Speech to text with Gradium: a short WAV from the microphone -> {"text"}. `words` (the labels in the current
    picture) are boosted so "left ventricle" comes back right."""
    if not KEYS.get("stt"):
        raise ApiError(400, "Gradium speech recognition needs GRADIUM_API_KEY")
    if not audio:
        raise ApiError(400, "No audio")
    cfg = {"language": "en", "delay_in_frames": 16}
    kw = []
    for w in words:
        w = re.sub(r"[^\w'\-]", "", w)[:40]
        for v in (w, w.lower(), w.capitalize()):
            if len(v) > 2 and v not in kw:
                kw.append(v)
    if kw:
        cfg["keywords"] = {"words": kw[:300], "boost": 3}
    req = urllib.request.Request(f"{GRADIUM_STT_URL}?{urlencode({'json_config': json.dumps(cfg)})}", data=audio,
                                 headers={"x-api-key": KEYS["stt"], "Content-Type": "audio/wav"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            lines = r.read().decode(errors="replace").splitlines()
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, "Gradium: " + e.read().decode(errors="replace")[:200])
    except Exception as e:
        raise ApiError(504, f"Gradium: {e}")
    parts = []
    for line in lines:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "text" and m.get("text"):
            parts.append(str(m["text"]).strip())
        elif m.get("type") == "error":
            raise ApiError(502, "Gradium: " + str(m.get("message", ""))[:200])
    return {"text": " ".join(" ".join(parts).split())}


def tavily(query):
    """Web facts for one level: [{title, url, content}], cached on disk. Returns [] without a key or when Tavily fails,
    so a level is never blocked by the search."""
    query = " ".join(str(query or "").split())[:380]
    if not KEYS.get("tavily") or not query:
        return []
    f = CACHE / ("tavily_" + hashlib.sha1(query.lower().encode()).hexdigest()[:20] + ".json")
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            pass
    body = {"query": query, "search_depth": "basic", "max_results": 5, "chunks_per_source": 2,
            "include_domains": TRUSTED, "include_domains_mode": "prefer"}
    headers = {"Authorization": f"Bearer {KEYS['tavily']}"}
    try:
        try:
            raw, _ = post(TAVILY_URL, body, headers, 15)
        except ApiError as e:
            if e.status != 400:
                raise
            body.pop("include_domains"); body.pop("include_domains_mode")   # older API without "prefer": plain search
            raw, _ = post(TAVILY_URL, body, headers, 15)
        results = json.loads(raw).get("results") or []
    except (ApiError, ValueError) as e:
        print(f"Tavily: {e} (continuing without web facts)")
        return []
    out = [{"title": str(r.get("title") or "")[:140], "url": str(r.get("url") or ""), "content": " ".join(str(r.get("content") or "").split())[:900]}
           for r in results if isinstance(r, dict) and str(r.get("url") or "").startswith("http") and r.get("content")][:5]
    if out:
        f.write_text(json.dumps(out), encoding="utf-8")
    return out


def search_query(req, kind, value):
    """What to look up for a level: the topic, the clicked part in its topic, or the learner's own question."""
    topic, current = str(req.get("topic") or "").strip()[:120], str(req.get("current") or "").strip()[:120]
    path = [str(p) for p in (req.get("path") or [])][-1:]
    if kind == "start":
        return value or topic
    if kind == "wider":
        return f"{value} {current}"
    if kind == "question":
        return f"{value} ({topic})" if topic and topic.lower() not in value.lower() else value
    words = []   # part / option: anchor the name in where we are, without saying the same thing twice
    for piece in (value.split(" — ")[0], path[0] if path else "", topic):
        if piece and piece.lower() not in " ".join(words).lower():
            words.append(piece)
    return " ".join(words)


def path_text(path):
    path = clean_path(path)
    return " > ".join(path) if path else "(nothing yet)"


# ----------------------------------------------------------------------------------------------
# HTTP handlers
# ----------------------------------------------------------------------------------------------
def depth_of(req):
    """Validated depth from a request (default moderate) -> (depth, DEPTH prompt line, limits)."""
    depth = req.get("depth") or "moderate"
    if depth not in explainer.DEPTHS:
        raise ApiError(400, f"depth must be one of {', '.join(explainer.DEPTHS)}")
    lim = explainer.LIMITS_BY_DEPTH[depth]
    line = (f"DEPTH: {depth} — label {lim['labels_min']}–{lim['labels_max']} parts, "
            f"narration {lim['words_min']}–{lim['words_max']} words")
    return depth, line, lim


def api_level(req):
    _, depth_line, lim = depth_of(req)
    action = req.get("action") if isinstance(req.get("action"), dict) else {}
    kind = action.get("type", "start")
    value = str(action.get("value", "")).strip()[:300]
    ctx = req.get("context") if isinstance(req.get("context"), dict) else {}
    here = ""
    if ctx.get("title"):   # what the picture on screen is about: the lens every zoom keeps
        here = (f"CURRENT PICTURE: {txt(ctx.get('title'), 120)}" + (f" — {txt(ctx.get('subject'), 80)}" if ctx.get("subject") else "")
                + (f" ({txt(ctx.get('kind'), 20)})" if ctx.get("kind") else "") + (" — an EXPERIMENT setup" if ctx.get("experiment") else "")
                + (f"\nITS NARRATION: {txt(ctx.get('narration'), 600)}" if ctx.get("narration") else "") + "\n")
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\n{lens_line(req)}PATH SO FAR: {path_text(req.get('path'))}\n{here}"
            f"ACTION: {ACTIONS.get(kind, ACTIONS['question']).format(value=value, current=str(req.get('current', ''))[:120])}\n"
            f"{depth_line}")
    facts = tavily(search_query(req, kind, value))
    if facts:
        user += ("\n\nWEB FACTS (fresh web search; base the narration and the numbers on these and prefer them over memory; never "
                 "contradict them; leave out anything they disagree on). Also add to your JSON: \"sources\": [the numbers of the "
                 "facts you actually used].\n" + "\n".join(f"[{i + 1}] {x['title']} ({x['url']}): {x['content']}" for i, x in enumerate(facts)))
    lvl = gemini(SYSTEM_LEVEL, [{"text": user}], LEVEL_THINKING, schemas.LEVEL)
    for k in ("title", "narration", "picture_prompt"):
        if not lvl.get(k):
            raise ApiError(502, f"Gemini answer is missing '{k}'")
    lvl["picture_kind"] = lvl.get("picture_kind") if lvl.get("picture_kind") in ("drawing", "diagram", "chart", "map") else "diagram"
    lst = lambda k: lvl.get(k) if isinstance(lvl.get(k), list) else []  # noqa: E731
    lvl["zoom_targets"] = [str(t) for t in lst("zoom_targets")][:lim["labels_max"]]
    lvl["directions"] = [d for d in lst("directions") if isinstance(d, dict) and d.get("title")][:3]
    lvl["wider"] = [d for d in lst("wider") if isinstance(d, dict) and d.get("title")][:2]
    lvl["contains_label"] = str(lvl.get("contains_label") or "").strip()[:60]
    lvl["subject"] = str(lvl.get("subject") or "").strip()[:80]
    lvl["lens"] = txt(req.get("lens") or lvl.get("lens"), 200).strip()   # the journey keeps the lens its first level set
    used = []
    for n in lvl.get("sources") or []:
        try:
            i = int(n) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(facts) and facts[i] not in used:
            used.append(facts[i])
    lvl["sources"] = [{"title": x["title"], "url": x["url"]} for x in used]
    return lvl


def lens_line(req):
    """JOURNEY LENS: the field and point of view the first level set; every later request carries it (see SYSTEM_LEVEL)."""
    lens = txt(req.get("lens"), 200).strip()
    return f"JOURNEY LENS: {lens} (stay inside it)\n" if lens else ""


def api_options(req):
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\n{lens_line(req)}PATH SO FAR: {path_text(req.get('path'))}\n"
            f"CURRENT LEVEL: {(clean_path(req.get('path')) or ['?'])[-1]}")
    if req.get("mode") == "wider":
        system, n = SYSTEM_WIDER, 2
    else:
        system, n = SYSTEM_OPTIONS, 3
    opts = gemini(system, [{"text": user}], LEVEL_THINKING, schemas.options(n))
    opts = opts.get("options") if isinstance(opts, dict) and isinstance(opts.get("options"), list) else []
    return {"options": [o for o in opts if isinstance(o, dict) and o.get("title")][:n]}


def engine_of(svg):
    """Espresso answers either from its library of exact textbook diagrams (named <g data-part> groups, 1-3 s) or with a
    freshly generated illustration (~20 s, sometimes wrong). The first kind can be trusted, the second is fact-checked."""
    return "library" if "data-part=" in svg else "generated"


DRAW_DEADLINE = 140   # seconds: answer (or fail) before the browser gives up on /api/draw at 150 s


def api_draw(req):
    """Draws the planned picture and, in parallel, a plain "labelled diagram of <subject>". Long, specific prompts make
    Espresso invent things; the plain request usually hits its textbook library. A library diagram always wins."""
    prompt = str(req.get("prompt", "")).strip()[:2000]
    subject = re.sub(r"\s+", " ", str(req.get("subject") or "")).strip(" .")[:80]
    alt = f"a labelled diagram of {subject}" if subject and req.get("kind") in (None, "diagram", "drawing") else ""
    if alt.lower() == prompt.lower():
        alt = ""
    t0, box = time.time(), {}
    deadline = t0 + DRAW_DEADLINE
    too_slow = ApiError(504, "Espresso is too slow right now — please try again.")

    def draw(key, text):
        try:
            box[key] = espresso(text)
        except ApiError as e:
            box[key] = e
        except Exception as e:  # never leave the waiting loop without an answer
            log(f"    espresso failed: {e!r}")
            box[key] = ApiError(502, "Espresso request failed")

    def good(key):
        return isinstance(box.get(key), tuple)

    def wait(key, until=None):   # every wait ends at the overall deadline; late answers still land in the cache
        while key not in box and time.time() < min(until or deadline, deadline):
            time.sleep(0.1)
        return key in box

    def answer(key, text, fallback=""):
        svg, cached = box[key]
        return {"svg": svg, "cached": cached, "seconds": round(time.time() - t0, 1), "prompt_used": text,
                "engine": engine_of(svg), "alt_prompt": fallback}

    threading.Thread(target=draw, args=("main", prompt), daemon=True).start()
    if alt:   # ESPRESSO_LIMIT keeps the two requests half a second apart (Espresso allows 2 per second)
        threading.Thread(target=draw, args=("alt", alt), daemon=True).start()
    while "main" not in box and time.time() < deadline:
        # the library answers within seconds: once the plain diagram is there and the planned picture is still being
        # generated, show the diagram now (the other request finishes in the background and lands in the cache)
        if good("alt") and engine_of(box["alt"][0]) == "library" and time.time() - t0 > 6:
            return answer("alt", alt)
        time.sleep(0.1)
    if "main" not in box:
        if good("alt"):
            return answer("alt", alt)
        raise too_slow
    if good("main") and engine_of(box["main"][0]) == "library":
        return answer("main", prompt)
    if alt:
        wait("alt", t0 + 12)
        if good("alt") and engine_of(box["alt"][0]) == "library":
            return answer("alt", alt)
    if good("main"):
        return answer("main", prompt, alt)   # generated: the browser fact-checks it and may fall back to alt_prompt
    err = box["main"]
    if alt:
        wait("alt")
        if good("alt"):
            return answer("alt", alt)
    if err.status != 422 or not req.get("title"):
        raise err
    used = f"a labelled diagram of {txt(req['title'], 120)}"  # Espresso could not draw the words: try a plain diagram
    threading.Thread(target=draw, args=("plain", used), daemon=True).start()
    if not wait("plain"):
        raise too_slow
    if not good("plain"):
        raise box["plain"]
    return answer("plain", used)


def api_verify(req):
    png = str(req.get("png", "")).split(",")[-1]
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\n{lens_line(req)}LEVEL: {txt(req.get('title'), 120)}\n"
            f"MEANT TO SHOW: {txt(req.get('prompt'), 2000)}\nNARRATION: {txt(req.get('narration'), 2000)}")
    if req.get("replacement"):
        user += ("\nNOTE: this is a simpler replacement picture for the same level. Judge only whether it correctly shows "
                 "the subject; it does not have to contain everything the narration mentions.")
    res = gemini(SYSTEM_VERIFY, [{"text": user}, {"inlineData": {"mimeType": "image/png", "data": png}}],
                 schema=schemas.VERIFY)
    sev = res.get("severity") if res.get("severity") in ("none", "minor", "major") else None
    # a missing (or non-boolean) "ok" follows the severity; a useless picture is never ok
    ok = (res["ok"] if isinstance(res.get("ok"), bool) else sev in (None, "none")) and sev != "major"
    sev = sev or ("none" if ok else "minor")
    score = num(res.get("score"), 10.0 if ok else (2.0 if sev == "major" else 6.0))
    issues = res.get("issues") if isinstance(res.get("issues"), list) else []
    return {"ok": ok, "severity": "none" if ok else sev, "issues": [str(i) for i in issues][:3],
            "score": min(max(score, 0.0), 10.0), "better_prompt": str(res.get("better_prompt") or "").strip()[:160]}


def api_tts(req):
    if not KEYS.get("gradium"):
        raise ApiError(501, "No Gradium key")
    body = {"text": str(req.get("text", ""))[:2000], "output_format": "wav", "only_audio": True,
            "voice_id": os.environ.get("GRADIUM_VOICE_ID", "YTpq7expH9539ERJ")}
    audio, ctype = post(GRADIUM_URL, body, {"x-api-key": KEYS["gradium"]}, 60)
    return audio, ctype or "audio/wav"


# ----------------------------------------------------------------------------------------------
# LIVE: SimSpec — Gemini describes a model, we validate every expression before the browser runs it
# ----------------------------------------------------------------------------------------------
from exprcheck import FUNCS, RESERVED, TOKEN, IDENT, check_expr  # noqa: E402,F401
COLOR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
TRANSFORMS, STYLES = explainer.TRANSFORMS, explainer.STYLES   # one source for the binding grammar
ORIGINS = ("center", "top", "bottom", "left", "right")
WIDGETS = ("slider", "toggle", "select", "stepper")
MOTIONS = ("random_walk", "drift", "still")
SIM_VERSION = 12   # bump to invalidate cached SimSpecs when the schema or the prompt changes


def num(v, default=None):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def color(v, default):
    return v if isinstance(v, str) and COLOR.match(v) else default


# Text caps: an explainer label may be 60 chars and the compiler appends up to 20 (": rate", " time in state");
# narration may be 300 chars at depth 'deep' (explainer.LIMITS_BY_DEPTH).
LABEL_CAP, SAY_CAP = explainer.LABEL_MAX + 20, max(L["narration_chars"] for L in explainer.LIMITS_BY_DEPTH.values())


def validate_spec(spec, part_keys, strict=True, need_binding=True):
    """Returns a cleaned SimSpec. strict=True raises on anything suspicious (so Gemini can be asked to fix it);
    strict=False keeps the valid core and silently drops broken optional items. need_binding=False (compiled explainers)
    accepts a picture on which nothing moves; otherwise a picture with parts needs something that animates.
    Model output can hold any JSON type anywhere, so every membership test checks for a string first."""
    if not isinstance(spec, dict):
        raise ValueError("the SimSpec must be a JSON object")
    keys = set(part_keys)
    lst = lambda v: v if isinstance(v, list) else []  # noqa: E731
    items = lambda k, n: [x for x in lst(spec.get(k)) if isinstance(x, dict)][:n]  # noqa: E731
    is_key = lambda v: isinstance(v, str) and v in keys  # noqa: E731

    def drop(msg):
        if strict:
            raise ValueError(msg)

    out = {"template": str(spec.get("template") or "custom_ode")[:30], "title": str(spec.get("title") or "")[:80],
           "explain": str(spec.get("explain") or "")[:400]}
    names = set()

    def new_id(x, kind):
        i = str(x.get("id") or "")
        if not IDENT.match(i) or i in RESERVED or i in names:
            raise ValueError(f"{kind} id '{i}' is invalid, reserved or used twice")
        names.add(i)
        return i

    out["state"] = []
    for x in items("state", 24):
        i = new_id(x, "state")
        out["state"].append({"id": i, "label": str(x.get("label") or i)[:LABEL_CAP], "unit": str(x.get("unit") or "")[:12],
                             "init": num(x.get("init"), 0.0)})
    if not out["state"]:
        raise ValueError("'state' must list at least one variable")

    out["params"] = []
    for x in items("params", 8):
        i = new_id(x, "param")
        v, lo, hi = num(x.get("value")), num(x.get("min")), num(x.get("max"))
        if v is None:
            v = lo if lo is not None else (hi if hi is not None else 1.0)
        if lo is None or hi is None or hi <= lo:
            lo, hi = (min(0.0, v * 2), max(v * 2, 1.0)) if v >= 0 else (v * 2, 0.0)
        out["params"].append({"id": i, "label": str(x.get("label") or i)[:LABEL_CAP], "unit": str(x.get("unit") or "")[:12],
                              "min": min(lo, v), "max": max(hi, v), "value": v,
                              "source_query": str(x.get("source_query") or "")[:120]})
        if x.get("widget") in WIDGETS:
            out["params"][-1]["widget"] = x["widget"]
        opts = [o[:LABEL_CAP] for o in (x.get("options") or []) if isinstance(o, str)] if isinstance(x.get("options"), list) else []
        if opts:
            out["params"][-1]["options"] = opts[:8]

    out["derived"] = []
    for x in items("derived", 24):
        try:
            e = check_expr(x.get("expr", ""), names)   # may only use what is declared above it
            i = new_id(x, "derived")
        except ValueError as err:
            drop(str(err))
            continue
        out["derived"].append({"id": i, "label": str(x.get("label") or i)[:LABEL_CAP], "unit": str(x.get("unit") or "")[:12], "expr": e})

    eqs = spec.get("equations") if isinstance(spec.get("equations"), dict) else {}
    state_ids = [s["id"] for s in out["state"]]
    out["equations"] = {}
    for i in state_ids:
        if i not in eqs:
            drop(f"'equations' has no entry for state '{i}'")
        out["equations"][i] = check_expr(eqs.get(i, "0"), names)   # a broken equation is always fatal

    # The pose the picture was drawn in: the engine treats it as the reference for every transform.
    drawn = spec.get("drawn") if isinstance(spec.get("drawn"), dict) else {}
    out["drawn"] = {s["id"]: num(drawn.get(s["id"]), s["init"]) for s in out["state"]}
    out["drawn"].update({p["id"]: num(drawn.get(p["id"]), p["value"]) for p in out["params"]})
    ts = num(spec.get("time_scale"), 1.0)
    out["time_scale"] = ts if ts and ts > 0 else 1.0

    def origin(o):
        if isinstance(o, list) and len(o) == 2 and all(num(c) is not None for c in o):
            return [num(o[0]), num(o[1])]
        return o if isinstance(o, str) and (o in ORIGINS or o in keys) else "center"

    out["bindings"] = []
    for b in items("bindings", 40):
        part, attr = str(b.get("part") or ""), str(b.get("attr") or "")
        if part not in keys:
            drop(f"binding part '{part}' is not one of the PARTS keys: {', '.join(sorted(keys))}")
            continue
        if attr not in TRANSFORMS + STYLES:
            drop(f"binding attr '{attr}' is not allowed (use {', '.join(TRANSFORMS + STYLES)})")
            continue
        try:
            e = check_expr(b.get("expr", ""), names)
        except ValueError as err:
            drop(str(err))
            continue
        nb = {"part": part, "attr": attr, "expr": e}
        if attr in TRANSFORMS[2:]:
            nb["origin"] = origin(b.get("origin"))
        if attr in TRANSFORMS[:3] and b.get("increase_moves") in ("left", "right", "up", "down"):
            nb["increase_moves"] = b["increase_moves"]
        if attr == "rotate" and b.get("increase_moves") in ("clockwise", "counterclockwise"):
            nb["increase_moves"] = b["increase_moves"]
        if attr in ("fill", "stroke"):
            r = b.get("range") if isinstance(b.get("range"), list) and len(b.get("range")) == 2 else [0, 1]
            lo, hi = num(r[0], 0.0), num(r[1], 1.0)
            nb["range"] = [lo, hi if hi != lo else lo + 1]
            cs = [c for c in lst(b.get("colors")) if isinstance(c, str) and COLOR.match(c)][:4]
            nb["colors"] = cs if len(cs) >= 2 else ["#9CC7F0", "#E5533C"]
        out["bindings"].append(nb)
    out["attach"] = []
    for at in items("attach", 40):
        child, parent = str(at.get("part") or ""), str(at.get("to") or "")
        if child not in keys or parent not in keys or child == parent:
            drop(f"attach needs two different PARTS keys, got '{child}' -> '{parent}'")
            continue
        if any(x["part"] == child for x in out["attach"]):
            continue   # one parent per part
        out["attach"].append({"part": child, "to": parent, "mode": "pin" if at.get("mode") == "pin" else "rigid"})

    out["vectors"] = []
    for v in items("vectors", 6):
        at = v.get("at")
        if isinstance(at, list) and len(at) == 2 and all(num(c) is not None for c in at):
            at = [num(at[0]), num(at[1])]
        elif not is_key(at):
            drop(f"vector 'at' must be a PARTS key or [x, y], got '{at}'")
            continue
        try:
            out["vectors"].append({"label": str(v.get("label") or "")[:24], "at": at, "dx": check_expr(v.get("dx", "0"), names),
                                   "dy": check_expr(v.get("dy", "0"), names), "color": color(v.get("color"), "#B5432F")})
        except ValueError as err:
            drop(str(err))

    out["trails"] = [{"part": t["part"], "color": color(t.get("color"), "#0047FF")}
                     for t in items("trails", 3) if is_key(t.get("part"))]
    out["flows"] = []
    for fl in items("flows", 4):
        if not is_key(fl.get("along")):
            drop(f"flow 'along' must be a PARTS key, got '{fl.get('along')}'")
            continue
        try:
            out["flows"].append({"along": fl["along"], "speed": check_expr(fl.get("speed", "60"), names),
                                 "count": int(min(max(num(fl.get("count"), 10), 1), 40)),
                                 "color": color(fl.get("color"), "#B5432F")})
        except ValueError as err:
            drop(str(err))

    is_name = lambda v: isinstance(v, str) and v in names  # noqa: E731
    out["plots"] = []
    for pl in items("plots", 2):
        title = str(pl.get("title") or "")[:50]
        if is_name(pl.get("x")) and is_name(pl.get("y")):
            out["plots"].append({"title": title, "x": pl["x"], "y": pl["y"]})
            continue
        series = [s for s in lst(pl.get("series")) if is_name(s)][:3]
        if series:
            out["plots"].append({"title": title, "series": series})
        else:
            drop("a plot needs 'series' (ids from state/derived) or 'x' and 'y'")
    if not out["plots"] and "plots" not in spec:   # an explicit [] (a basic explainer: no plots on screen) stays empty
        out["plots"] = [{"title": out["state"][0]["label"] + " vs time", "series": [state_ids[0]]}]

    param_ids = {p["id"] for p in out["params"]}
    out["presets"] = []
    for pr in items("presets", 6):
        raw = pr.get("set") if isinstance(pr.get("set"), dict) else {}
        sets = {k: num(v) for k, v in raw.items()}
        if not sets or any(k not in param_ids or v is None for k, v in sets.items()):
            drop(f"preset '{pr.get('label')}' must set numeric values for param ids only")
            sets = {k: v for k, v in sets.items() if k in param_ids and v is not None}
            if not sets:
                continue
        out["presets"].append({"label": str(pr.get("label") or "")[:LABEL_CAP], "set": sets})
    out["particles"] = []
    for pt in items("particles", 6):
        part = pt.get("part")
        cf = pt.get("count_from")
        if (part is not None and not is_key(part)) or not (isinstance(cf, str) and cf in state_ids):
            drop(f"particles need a PARTS key (or null) and a state id in 'count_from', got '{part}' / '{pt.get('count_from')}'")
            continue
        out["particles"].append({"part": part, "count_from": pt["count_from"], "color": color(pt.get("color"), "#B5432F"),
                                 "motion": pt.get("motion") if pt.get("motion") in MOTIONS else "random_walk",
                                 "max": int(min(max(num(pt.get("max"), 40), 1), 200))})
        if isinstance(pt.get("label"), str) and pt["label"].strip():   # the LIVE panel's particle legend
            out["particles"][-1]["label"] = pt["label"].strip()[:40]
    if need_binding and keys and not (out["bindings"] or out["particles"] or out["flows"] or out["vectors"]):
        raise ValueError("no valid binding: at least one part of the picture must move (use the exact PARTS keys: "
                         + ", ".join(sorted(keys)) + ")")

    out["events"] = []
    for ev in items("events", 24):
        try:
            sets = {k: check_expr(x, names) for k, x in (ev.get("set") or {}).items() if k in state_ids}
            out["events"].append({"when": check_expr(ev.get("when", ""), names), "say": str(ev.get("say") or "")[:SAY_CAP], "set": sets})
        except (ValueError, AttributeError, TypeError) as err:
            drop(str(err))

    ch = spec.get("challenge")
    if isinstance(ch, dict) and ch.get("goal") and ch.get("check"):
        try:
            out["challenge"] = {"goal": str(ch["goal"])[:200], "check": check_expr(ch["check"], names)}
        except ValueError as err:
            drop(str(err))
    out["what_if"] = [str(w)[:80] for w in lst(spec.get("what_if")) if isinstance(w, str)][:4]
    out["readouts"] = [r for r in lst(spec.get("readouts")) if is_name(r) and r not in param_ids][:6]
    return out


def clean_parts(req):
    """The part index the browser built from the SVG: [{key, name, bbox, shapes}] (trusted only as far as strings/numbers)."""
    parts = []
    for p in (req.get("parts") if isinstance(req.get("parts"), list) else [])[:60]:
        if isinstance(p, dict) and isinstance(p.get("key"), str) and p["key"]:
            parts.append({"key": p["key"][:60], "name": str(p.get("name") or "")[:80], "label": str(p.get("label") or "")[:80],
                          "note": str(p.get("note") or "")[:120], "bbox": p.get("bbox"),
                          "shapes": p["shapes"][:6] if isinstance(p.get("shapes"), list) else []})
    return parts


# Anything model output can make validate_spec trip over: repaired or dropped, never a 500.
SPEC_ERRORS = (ValueError, TypeError, KeyError, AttributeError, IndexError)


def api_simulate(req):
    parts = clean_parts(req)
    keys = [p["key"] for p in parts]
    if not keys:
        raise ApiError(422, "This picture has no separate vector parts to animate")
    brief, title = str(req.get("brief") or "")[:2000], txt(req.get("title"), 120)
    model = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
    ck = hashlib.sha1(json.dumps([SIM_VERSION, model, req.get("key"), title, brief, keys]).encode()).hexdigest()[:20]
    f = CACHE / f"sim_{ck}.json"
    cached = None if req.get("fresh") else cache_get(f)
    if cached is not None:
        try:   # validator fixes reach old cache files too
            return validate_spec(cached, keys, strict=False)
        except SPEC_ERRORS:
            pass
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\nLEVEL: {title}\nNARRATION: {str(req.get('narration', ''))[:800]}\n"
            f"EXPERIMENT BRIEF: {brief or '(none: choose the most instructive model for this picture)'}\n"
            f"VIEWBOX: {str(req.get('viewBox', ''))[:80]}\nPARTS:\n{json.dumps(parts, ensure_ascii=False)[:24000]}")
    content = [{"text": user}]
    png = str(req.get("png", "")).split(",")[-1]
    if png:
        content.append({"inlineData": {"mimeType": "image/png", "data": png}})
    err, raw, spec = None, None, None
    for _ in range(2):   # one normal try, one retry that shows Gemini its answer and what was wrong
        fix = (raw, f"Your SimSpec was rejected: {err}\nReturn the corrected, complete SimSpec.") if err else None
        raw = gemini(SYSTEM_SIM, content, LIVE_THINKING, schemas.simspec(keys), fix)
        try:
            spec = validate_spec(raw, keys)
            break
        except SPEC_ERRORS as e:
            err = str(e) if isinstance(e, ValueError) else f"the SimSpec has an unexpected shape ({type(e).__name__}: {e}); follow the schema exactly"
            log(f"    simspec rejected: {err}")
    if spec is None:
        try:
            spec = validate_spec(raw, keys, strict=False)
        except SPEC_ERRORS as e:
            raise ApiError(502, f"Gemini could not build a valid simulation for this picture: {e}")
    cache_put(f, json.dumps(spec))
    return spec


def merge_patch(spec, patch):
    out = json.loads(json.dumps(spec))
    if not isinstance(patch, dict):
        return out
    for k in ("state", "params", "derived"):
        if isinstance(patch.get(k), list):
            by = {x["id"]: x for x in out.get(k) or []}
            order = list(by)
            for x in patch[k]:
                if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"]:
                    if x["id"] not in by:
                        order.append(x["id"])
                    by[x["id"]] = {**by.get(x["id"], {}), **x}
            out[k] = [by[i] for i in order]
    if isinstance(patch.get("equations"), dict):
        out["equations"] = {**out.get("equations", {}), **patch["equations"]}
    for k in ("bindings", "attach", "vectors", "trails", "flows", "plots", "events", "challenge", "what_if", "explain", "time_scale"):
        if k in patch:
            out[k] = patch[k]
    return out


def api_whatif(req):
    keys = [str(k)[:60] for k in (req.get("parts") if isinstance(req.get("parts"), list) else []) if isinstance(k, str)][:80]
    locked = bool(req.get("locked"))   # a compiled explainer: the learner approved its parts, nothing new without a rebuild
    try:
        spec = validate_spec(req.get("spec"), keys, strict=False, need_binding=not locked)
    except SPEC_ERRORS as e:
        raise ApiError(400, f"Bad SimSpec: {e}")
    raw_values = req.get("values") if isinstance(req.get("values"), dict) else {}
    values = {k: num(v) for k, v in list(raw_values.items())[:64] if IDENT.match(k) and num(v) is not None}
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\nSCENE: {txt(req.get('title'), 120)}\nPARTS KEYS: {', '.join(keys)}\n"
            f"CURRENT SIMSPEC:\n{json.dumps(spec, ensure_ascii=False)}\nCURRENT VALUES: {json.dumps(values)}\n"
            f"LEARNER SAYS: {str(req.get('question', ''))[:300]}")
    if locked:
        user += ("\nTHE MODEL IS LOCKED: do not add state or param ids, events or bindings; change only param values, "
                 "state values or the equations of existing state ids.")

    old_ids = {x["id"] for k in ("state", "params") for x in spec.get(k) or []}
    old_values = {p["id"]: p["value"] for p in spec["params"]}

    def apply(res, with_patch):
        new = merge_patch(spec, res.get("patch") if with_patch else None)
        if locked:   # the learner has not approved new ids yet: keep the old ones, drop the added ones
            drop = {x.get("id") for k in ("state", "params") for x in new.get(k) or [] if isinstance(x, dict)} - old_ids
            for k in ("state", "params"):
                new[k] = [x for x in new.get(k) or [] if isinstance(x, dict) and x.get("id") not in drop]
            new["equations"] = {k: v for k, v in (new.get("equations") or {}).items() if k not in drop} \
                if isinstance(new.get("equations"), dict) else spec["equations"]
            # events hold the approved event processes, the transition machines and the stage narration: a patch never
            # replaces them; bindings may be changed per part and attribute but never lost
            new["events"] = spec["events"]
            by = {(b["part"], b["attr"]): b for b in spec["bindings"]}
            for b in new.get("bindings") if isinstance(new.get("bindings"), list) else []:
                if isinstance(b, dict):
                    by[(str(b.get("part")), str(b.get("attr")))] = b
            new["bindings"] = list(by.values())
        want = res.get("params") if isinstance(res.get("params"), dict) else {}
        for p in new.get("params") or []:
            v = num(want.get(p.get("id"))) if isinstance(p, dict) and isinstance(p.get("id"), str) else None
            if v is not None:   # "double the stiffness" may leave the slider range: widen it
                p["value"], p["min"], p["max"] = v, min(num(p.get("min"), v), v), max(num(p.get("max"), v), v)
        return validate_spec(new, keys, need_binding=not locked)

    err, res, new = None, {}, None
    for _ in range(2):
        fix = (res, f"Your answer was rejected: {err}. Fix it and return the complete corrected JSON.") if err else None
        res = gemini(SYSTEM_WHATIF, [{"text": user}], LIVE_THINKING, schemas.whatif(keys), fix)
        if not isinstance(res, dict):
            res, err = {}, "the answer must be a JSON object"
            continue
        try:
            new = apply(res, True)
            break
        except SPEC_ERRORS as e:
            err = str(e) if isinstance(e, ValueError) else f"the patch has an unexpected shape ({type(e).__name__}: {e})"
            log(f"    what-if patch rejected: {err}")
    applied = new is not None
    say, extra = str(res.get("say") or "Done.")[:500], {}
    if not applied:
        try:
            new = apply(res, False)   # keep at least the parameter changes
        except SPEC_ERRORS:
            new = spec
        # never let Gemini's sentence claim a change the validator threw away
        moved = any(p["value"] != old_values.get(p["id"]) for p in new["params"])
        why = re.split(r" \(", err or "", 1)[0][:120]   # the validator's first clause: "unknown function 'fabs' in ..."
        say = ("I couldn't build that change into the model" + (f" ({why})" if why else "") + "."
               + (" I only changed the slider values." if moved else " Nothing changed."))
    if locked:
        try:
            added = merge_patch(spec, res.get("patch")) if isinstance(res.get("patch"), dict) else spec
        except SPEC_ERRORS:
            added = spec
        added = {x["id"]: x for k in ("state", "params") for x in added.get(k) or []
                 if isinstance(x, dict) and isinstance(x.get("id"), str)}
        need = sorted(set(added) - old_ids)
        if need:
            names = ", ".join(str(added[i].get("label") or i) for i in need)
            applied = False
            try:   # nothing of this patch was approved: keep only the slider values, so the reply and the model agree
                new = apply(res, False)
            except SPEC_ERRORS:
                new = spec
            moved = any(isinstance(p, dict) and p.get("value") != old_values.get(p.get("id")) for p in new.get("params") or [])
            say = (("I only changed the slider values. " if moved else "")
                   + f"I can't add that to the approved model yet: it needs new parts ({names}: {', '.join(need)}). "
                   "Choose “Rebuild model” and add them when you approve the new plan.")[:700]
            extra = {"needs_approval": need}
        elif applied and isinstance(res.get("patch"), dict) and isinstance(res["patch"].get("events"), list):
            norm = lambda evs: [(str(e.get("when")).replace(" ", ""), json.dumps(e.get("set") or {}, sort_keys=True), str(e.get("say") or ""))
                                for e in evs if isinstance(e, dict)]  # noqa: E731
            if norm(res["patch"]["events"]) != norm(spec["events"]):   # added, removed or edited: the approved ones are kept
                try:   # the events were dropped: if the rest of the patch changed nothing, the patch was not applied
                    applied = new != apply(res, False)
                except SPEC_ERRORS:
                    pass
                if applied:
                    say = f"{say} Changing the model's events needs a new plan: choose “Rebuild model” for that."[:700]
                else:   # never let Gemini's sentence claim the event it could not add
                    moved = any(p["value"] != old_values.get(p["id"]) for p in new["params"])
                    say = ("I can't change the events of the approved model yet."
                           + (" I only changed the slider values." if moved else " Nothing changed.")
                           + " Choose “Rebuild model” to add them when you approve the new plan.")
    ids = {s["id"] for s in new["state"]}
    state = {k: num(v) for k, v in (res.get("state") or {}).items() if k in ids and num(v) is not None} \
        if isinstance(res.get("state"), dict) else {}
    return {"say": say, "spec": new, "state": state, "restart": bool(res.get("restart")), "applied": applied, **extra}


def api_explainer_propose(req):
    depth = req.get("depth") or "moderate"
    if depth not in explainer.DEPTHS:
        raise ApiError(400, f"depth must be one of {', '.join(explainer.DEPTHS)}")
    parts = clean_parts(req)
    want = re.sub(r"\s+", " ", str(req.get("want") or "")).strip()[:300]   # a what-if the locked model could not do
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\nLEVEL: {txt(req.get('title'), 120)}\nNARRATION: {str(req.get('narration', ''))[:800]}\n"
            f"EXPERIMENT BRIEF: {str(req.get('brief') or '')[:2000] or '(none)'}\nDEPTH: {depth}\n"
            f"PARTS:\n{json.dumps(parts, ensure_ascii=False)[:24000]}")
    if want:
        user += f"\nTHE LEARNER ALSO WANTS: {want}"
    err, sk = None, None
    for _ in range(2):
        fix = (raw, explainer.repair_text(err)) if err else None
        raw = gemini(explainer.SYSTEM_PROPOSE, [{"text": user}], LIVE_THINKING, schemas.skeleton(depth), fix)
        if isinstance(raw, dict):
            raw = {**raw, "meta": {**(raw.get("meta") if isinstance(raw.get("meta"), dict) else {}), "depth": depth}}
        try:
            sk = explainer.validate_skeleton(raw, check_scope=True)   # Gemini can still repair excluded terms here
            break
        except explainer.SpecError as e:
            err = e.errors
            log(f"    skeleton rejected: {e}")
    if sk is None:
        raise ApiError(502, "Gemini could not propose a valid skeleton: " + "; ".join(err))
    return {"skeleton": sk}


def api_explainer_compile(req):
    try:
        skeleton = explainer.validate_skeleton(req.get("skeleton"))
    except explainer.SpecError as e:
        raise ApiError(400, "Bad skeleton: " + "; ".join(e.errors))
    parts = clean_parts(req)
    keys = [p["key"] for p in parts]
    brief = str(req.get("brief") or "")[:2000]
    model = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
    ck = hashlib.sha1(json.dumps([SIM_VERSION, model, req.get("key"), skeleton, keys, brief], sort_keys=True).encode()).hexdigest()[:20]
    f = CACHE / f"explainer_{ck}.json"
    cached = None if req.get("fresh") else cache_get(f)
    if cached is not None:
        try:   # the cache keeps the ExplainerSpec; compiling it again on every read lets compiler fixes reach old files
            spec = explainer.validate_explainer(cached["explainer"], keys)
            return {"explainer": spec, "sim": validate_spec(explainer.compile_to_simspec(spec), keys, need_binding=False)}
        except SPEC_ERRORS as e:
            log(f"    cached explainer rebuilt: {e}")
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\nLEVEL: {txt(req.get('title'), 120)}\nNARRATION: {str(req.get('narration', ''))[:800]}\n"
            f"EXPERIMENT BRIEF: {brief or '(none)'}\n"
            f"SKELETON:\n{json.dumps(skeleton, ensure_ascii=False)}\nVIEWBOX: {str(req.get('viewBox', ''))[:80]}\n"
            f"PARTS:\n{json.dumps(parts, ensure_ascii=False)[:24000]}")
    content = [{"text": user}]
    png = str(req.get("png", "")).split(",")[-1]
    if png:
        content.append({"inlineData": {"mimeType": "image/png", "data": png}})
    err, result, answer = None, None, None
    for _ in range(2):   # one normal try, one repair: Gemini's own answer plus the validator's errors
        fix = (answer, explainer.repair_text(err)) if err else None
        # No answer schema here (schemas.py explains why: on this big spec it made the answers worse)
        raw = answer = gemini(explainer.SYSTEM_COMPILE, content, LIVE_THINKING, None, fix)
        try:
            raw = explainer.lock_scope(raw, skeleton)   # the learner's "leave out" terms are always enforced
            explainer.check_lock(raw, skeleton)
            spec = explainer.validate_explainer(raw, keys)
            # an explainer may animate with particles and readouts only: nothing on the picture has to move
            sim = validate_spec(explainer.compile_to_simspec(spec), keys, need_binding=False)
            result = {"explainer": spec, "sim": sim}
            break
        except explainer.SpecError as e:
            err = e.errors
        except ValueError as e:
            err = [str(e)]
        except (TypeError, KeyError, AttributeError, IndexError) as e:   # a shape the validator missed: repair, never a 500
            err = [f"the spec has an unexpected shape ({type(e).__name__}: {e}); follow the schema exactly"]
        log(f"    explainer rejected: {'; '.join(err)}")
    if result is None:
        raise ApiError(502, "Gemini could not build a valid explainer: " + "; ".join(err))
    cache_put(f, json.dumps({"explainer": result["explainer"]}))
    return result


def api_experiment(req):
    _, depth_line, lim = depth_of(req)
    idea = str(req.get("idea", "")).strip()[:300]
    if not idea:
        raise ApiError(400, "Describe the experiment first")
    user = (f"TOPIC: {txt(req.get('topic'), 300)}\n{lens_line(req)}PATH SO FAR: {path_text(req.get('path'))}\n"
            f"EXPERIMENT IDEA: {idea}\n{depth_line}")
    lvl = gemini(SYSTEM_EXPERIMENT, [{"text": user}], LIVE_THINKING, schemas.EXPERIMENT)
    for k in ("title", "narration", "picture_prompt", "sim_brief"):
        if not isinstance(lvl, dict) or not lvl.get(k):
            raise ApiError(502, f"Gemini answer is missing '{k}'")
    zt = lvl.get("zoom_targets") if isinstance(lvl.get("zoom_targets"), list) else []
    return {"title": str(lvl["title"])[:80], "narration": str(lvl["narration"])[:900], "picture_kind": "diagram",
            "picture_prompt": str(lvl["picture_prompt"])[:600], "sim_brief": str(lvl["sim_brief"])[:2000],
            "subject": str(lvl.get("subject") or "").strip()[:80],
            "lens": txt(lvl.get("lens") or req.get("lens") or f"the science of {lvl.get('subject') or lvl['title']}", 200).strip(),
            "zoom_targets": [str(t) for t in zt][:lim["labels_max"]], "directions": []}


SYSTEM_INTENT = """You sort a learner's first request in an educational app into one of two modes.
explore: they want to learn what something IS: its parts, structure, anatomy, history, how it is built or organised
  (a labelled picture they can zoom into). Examples: "a volcano", "the human eye", "how is a smartphone built",
  "tell me about the Roman Colosseum", "what is inside a cell".
experiment: they want to SEE SOMETHING HAPPEN and play with it: motion, forces, a process over time, changing a
  quantity and watching the effect, "what happens if", "how does X affect Y", "simulate". Examples: "a simple
  pendulum", "how air resistance works with a car", "what happens if I drop a ball on the Moon", "how does the angle
  change how far a cannonball flies", "a mass on a spring".
When unsure, answer explore.
Return JSON only: {"kind": "explore" | "experiment", "idea": "<for experiment: the experiment as a short English
noun phrase, max 12 words, e.g. 'a car moving through air with adjustable drag'; for explore: empty>"}"""

_intent_cache = {}


def api_intent(req):
    """Explore or experiment? Gemini reads the learner's own words (the start screen's single search box)."""
    text = " ".join(str(req.get("text") or "").split())[:300]
    if not text:
        raise ApiError(400, "Say what you want to explore")
    if text.lower() in _intent_cache:
        return _intent_cache[text.lower()]
    try:
        r = gemini(SYSTEM_INTENT, [{"text": text}], LIVE_THINKING, schemas.INTENT)
    except ApiError:
        return {"kind": "explore", "idea": ""}   # never block the start: the old behaviour is the fallback
    kind = "experiment" if str(r.get("kind", "")).strip().lower() == "experiment" else "explore"
    idea = " ".join(str(r.get("idea") or "").split())[:120] if kind == "experiment" else ""
    out = {"kind": kind, "idea": idea or (text if kind == "experiment" else "")}
    _intent_cache[text.lower()] = out
    return out


def api_experiments(req):
    path = clean_path(req.get("path"))
    user = (f"TOPIC: {txt(req.get('topic'), 300) or '(none yet: suggest classic school physics experiments)'}\n"
            f"{lens_line(req)}"
            f"PATH SO FAR: {path_text(path)}\nCURRENT LEVEL: {path[-1] if path else '(none)'}")
    opts = gemini(SYSTEM_EXPERIMENTS, [{"text": user}], LIVE_THINKING, schemas.EXPERIMENTS)
    opts = opts.get("options") if isinstance(opts, dict) and isinstance(opts.get("options"), list) else []
    return {"options": [{"title": str(o["title"])[:60], "teaser": str(o.get("teaser") or "")[:120], "idea": str(o["idea"])[:300]}
                        for o in (opts or []) if isinstance(o, dict) and o.get("title") and o.get("idea")][:3]}


# ----------------------------------------------------------------------------------------------
# Educator verification (Vonage Verify v2, email channel). See verification.py.
# ----------------------------------------------------------------------------------------------
EDUCATOR = {}          # lazily built context: store (storage backend), client, domains and the limits below
EDUCATOR_LOCK = threading.Lock()
PENDING_TTL = 15 * 60  # seconds a sent code stays usable on our side (kept in storage: instances agree)
MAX_WRONG = 5          # wrong codes before a request is dropped
# Code emails cost money and land in someone's inbox, so every limit is kept in storage (all instances agree):
# per mailbox (+tags stripped) and client per hour, per domain per hour, and for the whole server per day.
LIMIT_DEFAULTS = {"limit": ("VERIFY_MAX_PER_HOUR", 3), "per_ip": ("VERIFY_MAX_PER_IP", 5),
                  "per_domain": ("VERIFY_MAX_PER_DOMAIN", 20), "per_day": ("VERIFY_MAX_PER_DAY", 200)}
mailbox = verification.mailbox


def env_int(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def educator_ctx():
    with EDUCATOR_LOCK:
        if not EDUCATOR:
            key, secret = os.environ.get("VONAGE_API_KEY", "").strip(), os.environ.get("VONAGE_API_SECRET", "").strip()
            if not key or not secret:
                raise ApiError(503, "Educator verification isn't set up on this server (missing Vonage keys).")
            EDUCATOR.update(
                store=storage.get(),
                client=verification.Vonage(key, secret, brand=os.environ.get("VONAGE_BRAND", "Deep Zoom").strip(),
                                           code_length=int(os.environ.get("VONAGE_CODE_LENGTH", "6") or 6),
                                           url=os.environ.get("VONAGE_VERIFY_URL", verification.VERIFY_URL)),
                domains=verification.load_domains(),
                **{k: env_int(env, d) for k, (env, d) in LIMIT_DEFAULTS.items()})
        return EDUCATOR


def api_educator_start(req, client_ip=None):
    ctx = educator_ctx()
    lim = {k: ctx.get(k, d) for k, (_, d) in LIMIT_DEFAULTS.items()}
    c = verification.classify(req.get("email"), ctx["domains"])
    if c["kind"] == "rejected":
        raise ApiError(400, c["reason"])
    store = ctx["store"]
    # Checked in this order; a refused check records nothing further down (the daily cap counts real sends only).
    if not store.allow(f"educator-ip:{ip_key(client_ip or 'unknown')}", lim["per_ip"], 3600):
        raise ApiError(429, "Too many codes requested from here. Try again in an hour.")
    if not store.allow_code(mailbox(c["email"]), lim["limit"]):
        raise ApiError(429, "Too many codes for this address. Try again in an hour.")
    if not store.allow(f"educator-domain:{c['domain']}", lim["per_domain"], 3600):
        raise ApiError(429, "Too many codes for this domain. Try again in an hour.")
    if not store.allow("educator-day", lim["per_day"], 86400):
        raise ApiError(503, "Verification is paused for today (too many requests). Try again tomorrow.")
    try:
        request_id = ctx["client"].start(c["email"])
    except verification.VerifyError as e:
        raise ApiError(e.status, str(e))
    ctx["store"].put_request(request_id, c, PENDING_TTL)   # the code is bound to this email on the server
    return {"request": request_id, "kind": c["kind"],
            "institution": c["institution"]}


def api_educator_check(req):
    ctx = educator_ctx()
    rid, code = str(req.get("request") or ""), str(req.get("code") or "").strip()
    p = ctx["store"].take_request(rid) if rid else None
    if not p:
        raise ApiError(410, "This code has expired. Ask for a new one.")
    if not code.isdigit():
        raise ApiError(400, "Enter the code from the email (digits only).")
    try:
        result = ctx["client"].check(rid, code)
    except verification.VerifyError as e:
        raise ApiError(e.status, str(e))
    if result == "wrong":
        wrong = ctx["store"].count_wrong(rid)
        if wrong is None or wrong >= MAX_WRONG:
            ctx["store"].drop_request(rid)
            raise ApiError(410, "Too many wrong codes, ask for a new one")
        raise ApiError(400, "That code isn't right. Check the email and try again.")
    ctx["store"].drop_request(rid)
    if result != "ok":
        raise ApiError(410, "This code has expired. Ask for a new one.")
    status = "verified"   # any confirmed work/institutional address; free mail never gets this far
    rec, token = ctx["store"].save_verified(p["email"], p["domain"], p["institution"], status)
    if rec["status"] != "verified" or not token:   # revoked by an admin: a new code doesn't bring the badge back
        raise ApiError(403, "This address can't be verified.")
    return {"status": rec["status"], "institution": rec["institution"], "token": token}


def api_educator_me(req):
    rec = educator_ctx()["store"].by_token(req.get("token"))
    if not rec:
        raise ApiError(404, "Not verified on this server.")
    return {"status": rec["status"], "institution": rec["institution"]}


ROUTES = {"/api/level": api_level, "/api/options": api_options, "/api/draw": api_draw, "/api/verify": api_verify,
          "/api/simulate": api_simulate, "/api/whatif": api_whatif, "/api/experiment": api_experiment, "/api/intent": api_intent,
          "/api/experiments": api_experiments,
          "/api/explainer/propose": api_explainer_propose, "/api/explainer/compile": api_explainer_compile,
          "/api/educator/start": api_educator_start, "/api/educator/check": api_educator_check,
          "/api/educator/me": api_educator_me, "/api/flows/unpublish": flows.unpublish}
WITH_IP = (flows.publish, api_educator_start)   # handlers that also take the client's address (ip_key)
SPA_PATHS = re.compile(r"^/(verified|w/[A-Za-z0-9_-]{1,64})/?$")   # client-side routes of the React app
PICTURE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                   "X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=31536000, immutable"}
ASSET_TYPES = {".webp": "image/webp", ".mp4": "video/mp4", ".webm": "video/webm", ".woff2": "font/woff2"}   # Python 3.9 lacks some
MAX_BODY = 12 * 1024 * 1024      # a level PNG is ~1 MB; nothing legitimate is bigger than this
SMALL_BODY = 256 * 1024          # routes without a picture or a SimSpec
BIG_ROUTES = ("/api/verify", "/api/simulate", "/api/whatif", "/api/explainer/propose", "/api/explainer/compile",
              "/api/stt",   # a spoken question as WAV is ~32 KB per second
              "/api/flows/publish")   # a published wonderflow carries its pictures (flows.MAX_PICTURES)
RATE = {"limit": 240, "window": 60.0, "hits": {}, "swept": 0.0, "lock": threading.Lock()}
# The React app has no inline script; /classic does, so it gets no CSP.
REACT_CSP = "script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"


def local_name(host):
    """True for localhost, 127.0.0.1, ::1 and *.localhost (any port already removed)."""
    host = (host or "").lower().rstrip(".")
    return host in ("localhost", "127.0.0.1", "[::1]", "::1") or host.endswith(".localhost")


def allowed_name(host):
    """A local name, or one listed in `ALLOWED_HOSTS` (comma-separated, e.g. the Cloud Run service's domain)."""
    if local_name(host):
        return True
    extra = {h.strip().lower().rstrip(".") for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}
    return (host or "").lower().rstrip(".") in extra


def ip_key(ip):
    """The address a limit counts: IPv4 as is, IPv6 by its /64 (one subscriber usually holds a whole /64)."""
    try:
        a = ipaddress.ip_address(str(ip).strip())
    except ValueError:
        return str(ip)
    if a.version == 6 and a.ipv4_mapped:
        return str(a.ipv4_mapped)
    return str(ipaddress.ip_network(f"{a}/64", strict=False)) if a.version == 6 else str(a)


def rate_ok(ip):
    """Simple sliding-window limit per client address for /api/* (protects the paid upstream keys)."""
    now, ip = time.time(), ip_key(ip)
    with RATE["lock"]:
        if not 0 <= now - RATE["swept"] < RATE["window"]:   # once per window: forget clients idle for a whole window
            for k in [k for k, v in RATE["hits"].items() if not v or now - v[-1] >= RATE["window"]]:
                del RATE["hits"][k]
            RATE["swept"] = now
        hits = [t for t in RATE["hits"].get(ip, []) if now - t < RATE["window"]]
        ok = len(hits) < RATE["limit"]
        if ok:
            hits.append(now)
        RATE["hits"][ip] = hits
        return ok


def bind_host():
    """Address to listen on: `HOST` (container: 0.0.0.0), default 127.0.0.1 (this machine only)."""
    return os.environ.get("HOST", "").strip() or "127.0.0.1"


class Handler(BaseHTTPRequestHandler):
    timeout = 60   # bounds reads and writes on the browser's socket (a stalled upload), not the upstream calls

    def _send(self, status, body, ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()   # ASCII escapes: a lone surrogate in model text cannot break the reply
        headers = {"Cache-Control": "no-store", **(headers or {})}   # a caller may override it (immutable pictures)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def client_ip(self):
        """The caller's address; behind Cloud Run (`TRUST_PROXY=1`) the LAST X-Forwarded-For entry, the one
        Google's front end appends (earlier entries are whatever the client sent, so they can't be trusted)."""
        if os.environ.get("TRUST_PROXY", "").strip() == "1":
            last = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if last:
                return last
        return self.client_address[0]

    def _get_api(self, path, query):
        """GET /api/flows, /api/flows/<id>, /api/pictures/<sha> -> True when handled."""
        if path == "/api/flows" or path.startswith(("/api/flows/", "/api/pictures/")):
            if not rate_ok(self.client_ip()):
                self._send(429, {"error": "Too many requests, slow down a little"})
                return True
        try:
            if path == "/api/flows":
                q = {k: v[0] for k, v in parse_qs(query).items()}
                self._send(200, flows.gallery(q))
            elif path.startswith("/api/flows/"):
                self._send(200, flows.get(path[len("/api/flows/"):]))
            elif path.startswith("/api/pictures/"):
                self._send(200, flows.picture(path[len("/api/pictures/"):]), "image/svg+xml", PICTURE_HEADERS)
            else:
                return False
        except flows.FlowError as e:
            self._send(e.status, {"error": str(e)})
        except Exception as e:  # a damaged stored document must not take the request down silently
            log(f"500 {path:<12} {scrub(repr(e))}")
            self._send(500, {"error": "Server error"})
        return True

    def _refuse(self, post, ctype="application/json"):
        """Stops cross-site requests and DNS rebinding before they reach the paid APIs: the Host must be local (or
        listed in `ALLOWED_HOSTS`, the deployed name), a present Origin must be too, and a POST must declare JSON
        (which a cross-site form or no-cors fetch cannot do without a CORS preflight that this server never answers).
        Returns (status, message) or None."""
        host = (self.headers.get("Host") or "").strip()
        name = host[:host.find("]") + 1] if host.startswith("[") else host.rsplit(":", 1)[0]
        if not allowed_name(name):
            return 403, "Forbidden host"
        origin = self.headers.get("Origin")
        if origin is not None:
            try:
                o = urlparse(origin)
                ok = o.scheme in ("http", "https") and allowed_name(o.hostname)
            except ValueError:
                ok = False
            if not ok:
                return 403, "Forbidden origin"
        if post and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != ctype:
            return 415, f"Content-Type must be {ctype}"   # audio/wav (/api/stt) is not CORS-safelisted either
        return None

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        bad = self._refuse(False)
        if bad:
            return self._send(bad[0], {"error": bad[1]})
        react = (WEB_DIST / "index.html").is_file()
        if path == "/classic" or (path == "/" and not react):
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/fonts/Artific-Variable.ttf":
            f = HERE / "fonts" / "Artific-Variable.ttf"
            if f.is_file():
                return self._send(200, f.read_bytes(), "font/ttf")
        if react and SPA_PATHS.match(path):
            path = "/"
        if path == "/" or (react and path.startswith("/assets/")):
            f = (WEB_DIST / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
            if WEB_DIST.resolve() in f.parents and f.is_file():   # never serve anything outside web/dist
                ctype = ASSET_TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype == "application/javascript":
                    ctype += "; charset=utf-8"
                extra = {"Content-Security-Policy": REACT_CSP, "X-Content-Type-Options": "nosniff"} if path == "/" else {}
                data = f.read_bytes()
                rng = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
                if rng and path != "/" and (rng.group(1) or rng.group(2)):   # Safari plays <video> only with byte ranges
                    a, b = rng.group(1), rng.group(2)
                    start, end = (int(a), min(int(b) if b else len(data) - 1, len(data) - 1)) if a else (max(0, len(data) - int(b)), len(data) - 1)
                    if start >= len(data) or start > end:
                        return self._send(416, b"", ctype, {"Content-Range": f"bytes */{len(data)}"})
                    return self._send(206, data[start:end + 1], ctype, {**extra, "Accept-Ranges": "bytes",
                                                                       "Content-Range": f"bytes {start}-{end}/{len(data)}"})
                return self._send(200, data, ctype, {**extra, "Accept-Ranges": "bytes"} if path != "/" else extra)
        if path == "/api/config":
            return self._send(200, {"gradium": bool(KEYS.get("gradium")), "stt": bool(KEYS.get("stt")), "tavily": bool(KEYS.get("tavily")),
                                    "model": os.environ.get("GEMINI_MODEL", "gemini-4-neon")})
        if self._get_api(path, url.query):
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        bad = self._refuse(True, "audio/wav" if path == "/api/stt" else "application/json")   # before the rate limit
        if bad:
            return self._send(bad[0], {"error": bad[1]})
        fn = ROUTES.get(path) or {"/api/tts": api_tts, "/api/stt": api_stt, "/api/flows/publish": flows.publish}.get(path)
        if not fn:   # unknown route: answer without reading the body
            return self._send(404, {"error": "not found"})
        ip = ip_key(self.client_ip())
        if not rate_ok(ip):
            return self._send(429, {"error": "Too many requests, slow down a little"})
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self._send(400, {"error": "Bad Content-Length"})
        if size < 0 or size > (MAX_BODY if path in BIG_ROUTES else SMALL_BODY):
            return self._send(413, {"error": "Request is too large"})
        if path == "/api/stt":   # raw WAV body, not JSON
            t0 = time.time()
            try:
                words = (parse_qs(urlparse(self.path).query).get("kw") or [""])[0].split(",")[:150]
                res = api_stt(self.rfile.read(size), [w for w in words if w])
            except ApiError as e:
                log(f"{e.status} {path:<12} {time.time() - t0:5.1f}s  {e}")
                return self._send(e.status if 400 <= e.status < 600 else 502, {"error": str(e)})
            except Exception as e:  # keep the server alive; details stay in the server log
                log(f"500 {path:<12} {scrub(repr(e))}")
                return self._send(500, {"error": "Internal error (see the server log)"})
            self._send(200, res)
            return log(f"200 {path:<12} {time.time() - t0:5.1f}s  {str(res.get('text', ''))[:60]}")
        try:
            req = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            return self._send(400, {"error": "Body must be JSON"})
        if not isinstance(req, dict):
            return self._send(400, {"error": "Body must be a JSON object"})
        t0 = time.time()
        try:
            res = fn(req, ip) if fn in WITH_IP else fn(req)
        except (ApiError, flows.FlowError) as e:
            log(f"{e.status} {path:<12} {time.time() - t0:5.1f}s  {e}")
            return self._send(e.status if 400 <= e.status < 600 else 502, {"error": str(e)})
        except Exception as e:  # keep the server alive on anything unexpected; details stay in the server log
            log(f"500 {path:<12} {scrub(repr(e))}")
            return self._send(500, {"error": "Internal error (see the server log)"})
        if fn is api_tts:
            return self._send(200, res[0], res[1])
        self._send(200, res)   # send first: a failing log line must never turn a finished, paid answer into a 500
        log(f"200 {path:<12} {time.time() - t0:5.1f}s  "
            f"{str(req.get('action') or req.get('title') or req.get('idea') or req.get('question') or '')[:60]}")

    def log_message(self, *args):
        pass


# ----------------------------------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------------------------------
PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>wonderflow</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="icon" href="@@FAVICON@@">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
@font-face{font-family:"Artific";src:local("Artific Variable"),local("Artific"),url("/fonts/Artific-Variable.ttf") format("truetype");font-weight:100 900;font-style:normal;font-display:swap}
:root{
  --bg:#F3F6FC;--side:#EEF2FA;--panel:#FFFFFF;--text:#0B1533;--muted:#5B6685;--faint:#9AA3BC;
  --border:#DFE5F2;--hover:#E6ECF8;--bubble:#E3EBFF;--accent:#0047FF;--accent-2:#0036C9;
  --accent-soft:#CCE0FF;--grad:linear-gradient(160deg,#0047FF 0%,#1F5BFF 55%,#3D74FF 100%);
  --danger:#E5484D;--ok:#12A37A;--canvas:#FFFFFF;
  --shadow:0 1px 2px rgba(11,21,51,.04),0 8px 28px rgba(0,50,180,.07);
  --serif:"Artific","Inter",ui-sans-serif,system-ui,sans-serif;
  --sans:"Artific","Inter",ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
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
.brand{display:flex;align-items:center;gap:9px;font:600 19px var(--serif);letter-spacing:-.035em;white-space:nowrap;color:var(--text)}
.logo{width:30px;height:30px;border-radius:9px;background:var(--grad);display:grid;place-items:center;color:#fff;box-shadow:0 4px 12px rgba(0,71,255,.28),inset 0 1px 0 rgba(255,255,255,.25)}
.logo svg{width:20px;height:auto;display:block}
.crumbs{display:flex;align-items:center;gap:2px;overflow:hidden;min-width:0;color:var(--muted)}
.crumbs button{border:0;background:transparent;padding:4px 8px;border-radius:7px;white-space:nowrap;color:var(--muted);max-width:220px;overflow:hidden;text-overflow:ellipsis}
.crumbs button:hover{background:var(--hover);color:var(--text)}
.crumbs button.cur{color:var(--text);font-weight:500}
.crumbs .sep{color:var(--faint)}
.top .sp{flex:1}
.tbtn{flex:none;white-space:nowrap;display:flex;align-items:center;gap:6px;border:1px solid var(--border);background:var(--panel);padding:6px 12px;border-radius:999px;color:var(--muted);font-size:13px;transition:color .15s,border-color .15s,background .15s}
.tbtn:hover{color:var(--text);border-color:var(--faint)}
.tbtn:disabled{opacity:.4;cursor:default}
.tbtn.on{color:var(--accent-2);background:color-mix(in srgb,var(--accent) 6%,var(--panel));border-color:color-mix(in srgb,var(--accent) 35%,transparent)}

#vp{position:relative;flex:1;margin:0 20px 20px;border:1px solid var(--border);border-radius:24px;background:var(--canvas);overflow:hidden;box-shadow:var(--shadow)}
.layer{position:absolute;inset:0;padding:34px 34px 46px;display:flex;align-items:center;justify-content:center;will-change:transform,opacity,filter}
.layer svg{width:100%;height:100%;display:block}
.layer:not(.current){pointer-events:none}
.zt{cursor:pointer;transition:fill .15s}
.zt:hover{fill:var(--accent-2)!important;text-decoration:underline}
.layer.pulse .zt{animation:pulse 1.4s ease 2}
@keyframes pulse{50%{fill:var(--accent)}}

.hint{position:absolute;left:16px;top:14px;z-index:3;font-size:12.5px;color:var(--faint);pointer-events:none;transition:color .2s}
.hint.hot{color:var(--accent-2);font-weight:500}
.kindtag{position:absolute;left:16px;top:36px;z-index:3;font:11.5px var(--mono);color:var(--faint);border:1px solid var(--border);border-radius:6px;padding:1px 7px;background:var(--canvas)}
#status{position:absolute;left:50%;top:16px;transform:translate(-50%,-8px);display:flex;align-items:center;gap:9px;padding:8px 14px 8px 12px;border-radius:999px;background:var(--text);color:var(--bg);font-size:13px;opacity:0;transition:.25s;pointer-events:none;box-shadow:var(--shadow);z-index:5}
#status.show{opacity:1;transform:translate(-50%,0)}
#status .g{color:var(--accent);width:14px;text-align:center;font-size:15px}
#status .t{font:12px var(--mono);opacity:.6}

/* start screen */
#start{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;text-align:center;color:#fff;background:var(--grad);overflow:hidden;transition:opacity .5s,transform .6s;z-index:4}
#start::after{content:"";position:absolute;inset:0;background:radial-gradient(60% 55% at 50% 50%,rgba(0,40,190,.32),transparent 75%);pointer-events:none}
#start>*{position:relative;z-index:1}
#start.gone{opacity:0;transform:scale(1.6);pointer-events:none}
#start>.glass{position:absolute;inset:-4%;width:108%;height:108%;z-index:0;pointer-events:none;animation:wfdrift 22s ease-in-out infinite alternate}
@keyframes wfdrift{from{transform:translate3d(-1.2%,-.8%,0) scale(1)}to{transform:translate3d(1.2%,.8%,0) scale(1.03)}}
@media (prefers-reduced-motion:reduce){#start>.glass{animation:none}}
.wordmark{display:block;width:clamp(130px,min(22vw,24vh),250px);height:auto;color:#fff;margin:0 auto clamp(16px,3vh,30px);filter:drop-shadow(0 6px 24px rgba(0,20,120,.25))}
.wordmark svg{display:block;width:100%;height:auto}
#start h1{font:600 clamp(30px,3.4vw,44px)/1.08 var(--serif);letter-spacing:-.03em;margin:0 0 12px;text-shadow:0 2px 24px rgba(0,20,120,.35)}
#start p{color:rgba(255,255,255,.88);margin:0 0 28px;max-width:520px;text-shadow:0 1px 14px rgba(0,20,120,.4)}
.bigin{display:flex;gap:8px;width:min(580px,100%);background:#fff;color:var(--text);border:1px solid rgba(255,255,255,.6);border-radius:20px;padding:8px 8px 8px 20px;box-shadow:0 18px 50px rgba(0,25,120,.28)}
.bigin:focus-within{box-shadow:0 0 0 4px rgba(255,255,255,.28),0 18px 50px rgba(0,25,120,.28)}
.bigin input{flex:1;border:0;outline:0;background:transparent;font-size:17px;min-width:0}
.bigin input::placeholder{color:var(--faint)}
.go{border:0;background:var(--grad);color:#fff;border-radius:14px;padding:12px 20px;font-weight:600;display:flex;align-items:center;gap:6px;box-shadow:0 4px 14px rgba(0,71,255,.35)}
.go:hover{filter:brightness(1.08)}
.examples{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:18px;max-width:640px}
.chip{border:1px solid var(--border);background:var(--panel);border-radius:999px;padding:6px 14px;font-size:13px;color:var(--muted)}
.chip:hover{color:var(--text);border-color:var(--faint)}
#start .chip{background:rgba(8,30,140,.28);border-color:rgba(255,255,255,.34);color:#fff;font-weight:500;backdrop-filter:blur(14px) saturate(1.4);-webkit-backdrop-filter:blur(14px) saturate(1.4);box-shadow:inset 0 1px 0 rgba(255,255,255,.28),0 6px 18px rgba(0,20,110,.18);transition:background .15s,border-color .15s}
#start .chip:hover{background:rgba(255,255,255,.22);border-color:rgba(255,255,255,.6)}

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
.badge.ok{color:var(--ok)}.badge.warn{color:#B26B00}
.issues{margin:6px 0 0;padding-left:18px;color:#B26B00;font-size:12.5px}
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
.hl-target{filter:drop-shadow(0 0 5px rgba(0,71,255,.95)) drop-shadow(0 0 14px rgba(0,71,255,.55));animation:hlpulse 1.3s ease-in-out infinite}
.hl-target,.hl-target *{stroke:#0047FF!important;stroke-width:2.5px!important;vector-effect:non-scaling-stroke;stroke-opacity:1!important}
.hl-leader{stroke:#0047FF!important;stroke-width:2px!important;vector-effect:non-scaling-stroke;stroke-dasharray:none!important}
.hl-label{fill:#0036C9!important;font-weight:700!important}
@keyframes hlpulse{50%{filter:drop-shadow(0 0 2px rgba(0,71,255,.9)) drop-shadow(0 0 8px rgba(0,71,255,.35))}}
#tip{position:absolute;transform:translate(-50%,-100%) translateY(4px);background:var(--text);color:#fff;padding:6px 11px 7px;border-radius:9px;font-size:13px;font-weight:500;pointer-events:none;opacity:0;transition:opacity .15s,transform .15s;z-index:6;white-space:nowrap;box-shadow:var(--shadow);text-align:center}
#tip.show{opacity:1;transform:translate(-50%,-100%)}
#tip small{display:block;font-weight:400;font-size:11px;opacity:.65}
/* subtitles */
#subs{position:absolute;left:50%;bottom:66px;transform:translateX(-50%);max-width:min(860px,86%);text-align:center;pointer-events:none;z-index:3;transition:opacity .4s}
#subs.off{opacity:0}
#subs span{display:inline;background:rgba(11,21,51,.82);color:#fff;font:500 19px/1.55 var(--sans);padding:4px 12px;border-radius:8px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
#subs span b{color:#9EC1FF;font-weight:500}
.stagebtns{position:absolute;right:14px;top:14px;display:flex;gap:6px;z-index:3}
.stagebtns .tbtn{background:color-mix(in srgb,var(--panel) 85%,transparent);backdrop-filter:blur(6px)}
.kindtag .ok{color:var(--ok)}.kindtag .warn{color:#B26B00}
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
#journey{flex:none;height:min(38vh,330px);margin:0 20px 20px;border-radius:14px;overflow:hidden;background:#0A1230;border:1px solid #1C2752;display:flex;flex-direction:column;transition:height .3s ease,margin .3s,opacity .3s;box-shadow:var(--shadow)}
body.journey-closed #journey,body:has(#start:not(.gone)) #journey{height:0;margin-bottom:0;opacity:0;border:0}
.jhead{height:34px;flex:none;display:flex;align-items:center;gap:12px;padding:0 10px 0 14px;background:#0F1838;border-bottom:1px solid #1F2A55;color:#C3CBE6;font-size:12px}
.jhead b{color:#EEF2FF;font-weight:600;letter-spacing:.02em}
.jhead .jsub{color:#7480A8;text-transform:uppercase;letter-spacing:.08em;font-size:10.5px}
.jhead .leg{display:flex;align-items:center;gap:5px;color:#8C97BD}
.jhead .leg i{width:14px;height:3px;border-radius:2px;display:inline-block}
.l-part,.edge.via-part{--c:#E8955E}.l-option,.edge.via-option{--c:#5FB3D9}.l-question,.edge.via-question{--c:#B48BE0}.l-out,.edge.via-out{--c:#7CC77A}
.jhead .leg i{background:var(--c)}
.jhead .sp{flex:1}
#gcount{color:#7480A8;font-family:var(--mono);font-size:11px}
.jhead button{border:1px solid #2A3666;background:#1C2752;color:#C3CBE6;border-radius:6px;padding:2px 10px;font-size:12px}
.jhead button:hover{background:#26315E;color:#fff}
#gview{position:relative;flex:1;overflow:hidden;cursor:grab;background-color:#0A1230;background-image:radial-gradient(#1F2A57 1px,transparent 1px);background-size:18px 18px}
#gview.grab{cursor:grabbing}
#gworld{position:absolute;left:0;top:0;transform-origin:0 0}
#gempty{position:absolute;inset:0;display:grid;place-items:center;color:#6A76A0;font-size:13px;pointer-events:none}
.gedges{position:absolute;left:0;top:0;overflow:visible;pointer-events:none}
.edge{fill:none;stroke:var(--c,#888);stroke-width:2;opacity:.45}
.edge.onpath{opacity:1;stroke-width:2.6}
.edge.pending{stroke-dasharray:6 5;animation:dash 1s linear infinite;opacity:.9}
@keyframes dash{to{stroke-dashoffset:-22}}
.gn{position:absolute;width:172px;height:132px;background:#131D45;border:1px solid #27336A;border-radius:8px;color:#D9DFF2;cursor:pointer;display:flex;flex-direction:column;box-shadow:0 2px 8px rgba(0,0,0,.35);transition:border-color .15s,box-shadow .15s}
.gn:hover{border-color:#5A6AA8}
.gn.onpath{border-color:#44528A}
.gn.cur{border-color:var(--accent);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 55%,transparent),0 4px 14px rgba(0,0,0,.5)}
.gn.pending{border-style:dashed;cursor:default}
.gn .port{position:absolute;top:50%;width:9px;height:9px;margin-top:-4.5px;border-radius:50%;background:#0A1230;border:2px solid #8794BE}
.gn .port.in{left:-5.5px}.gn .port.out{right:-5.5px}
.gn.cur .port{border-color:var(--accent)}
.gh{display:flex;align-items:center;gap:6px;padding:5px 8px 4px;font-size:11.5px;min-width:0}
.gh .num{font:600 10.5px var(--mono);color:#0A1230;background:#AEB8DB;border-radius:3px;padding:0 4px}
.gn.cur .gh .num{background:var(--accent);color:#fff}
.gh .t{flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.gh .vok{color:#7cc77a}.gh .vwarn{color:#e3a84f}
.gthumb{flex:1;margin:0 6px;border-radius:4px;background:#F7F9FF;overflow:hidden;display:grid;place-items:center;min-height:0}
.gthumb img{width:100%;height:100%;object-fit:contain;display:block}
.gn.pending .gthumb{background:#0E1638}
.gwait{color:#8794BE;font-size:11.5px;animation:bl 1.2s infinite}
.gf{display:flex;align-items:center;justify-content:space-between;padding:4px 8px 5px;font:10.5px var(--mono);color:#8794BE}
.gf .via{color:var(--c,#8794BE)}
.gf .via-part{--c:#E8955E}.gf .via-option{--c:#5FB3D9}.gf .via-question{--c:#B48BE0}.gf .via-out{--c:#7CC77A}.gf .via-start{--c:#C3CBE6}
@media (max-width:900px){aside{width:330px}}
/* narrator player */
#player{position:absolute;left:50%;bottom:14px;transform:translate(-50%,0);width:min(740px,74%);display:flex;align-items:center;gap:6px;padding:6px 14px 6px 7px;border-radius:999px;background:rgba(20,20,19,.86);color:#fff;z-index:4;box-shadow:var(--shadow);backdrop-filter:blur(8px);
  transition:opacity .45s cubic-bezier(.2,.7,.2,1),transform .45s cubic-bezier(.2,.7,.2,1)}
#player.off{opacity:0;transform:translate(-50%,10px) scale(.98);pointer-events:none}
.pb{flex:none;width:32px;height:32px;border:0;border-radius:50%;background:transparent;color:#fff;display:grid;place-items:center;opacity:.8;transition:opacity .2s,background-color .2s,transform .18s cubic-bezier(.2,.7,.2,1)}
.pb:hover{opacity:1;background:rgba(255,255,255,.12)}
.pb:active{transform:scale(.9)}
.pb svg{width:15px;height:15px;fill:currentColor;stroke:currentColor;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.pb.main{width:36px;height:36px;background:var(--accent);opacity:1}.pb.main:hover{background:var(--accent-2);transform:scale(1.06)}.pb.main:active{transform:scale(.92)}
.pb.main svg{stroke:none}
.pb.main.pop svg{animation:pop .28s cubic-bezier(.2,.7,.2,1)}
@keyframes pop{from{transform:scale(.55) rotate(-20deg);opacity:0}to{transform:none;opacity:1}}
.pb.rate{width:auto;min-width:42px;padding:0 9px;border-radius:999px;font:600 12px var(--mono);border:1px solid rgba(255,255,255,.25)}
.ptrack{position:relative;flex:1;height:32px;display:flex;align-items:center;margin:0 8px}
.pticks{position:absolute;left:8px;right:8px;top:50%;height:0;pointer-events:none;z-index:1}
.pticks i{position:absolute;top:0;width:2px;height:7px;margin-left:-1px;border-radius:1px;background:rgba(255,255,255,.5);transform:translateY(-50%);transition:height .2s}
.ptrack:hover .pticks i{height:10px}
#pSeek{width:100%;margin:0;-webkit-appearance:none;appearance:none;background:transparent;height:32px;cursor:pointer;--f:0%}
#pSeek::-webkit-slider-runnable-track{height:4px;border-radius:3px;background:linear-gradient(90deg,var(--accent) var(--f),rgba(255,255,255,.26) var(--f));transition:height .2s}
.ptrack:hover #pSeek::-webkit-slider-runnable-track{height:6px}
#pSeek::-moz-range-track{height:4px;border-radius:3px;background:rgba(255,255,255,.26)}
#pSeek::-moz-range-progress{height:4px;border-radius:3px;background:var(--accent)}
#pSeek::-webkit-slider-thumb{-webkit-appearance:none;width:14px;height:14px;border-radius:50%;background:#fff;margin-top:-5px;box-shadow:0 0 0 3px rgba(217,119,87,.45);transition:transform .2s cubic-bezier(.2,.7,.2,1),box-shadow .2s}
.ptrack:hover #pSeek::-webkit-slider-thumb{transform:scale(1.25);margin-top:-4px;box-shadow:0 0 0 5px rgba(217,119,87,.35)}
#pSeek:active::-webkit-slider-thumb{transform:scale(1.35)}
#pSeek::-moz-range-thumb{width:14px;height:14px;border:0;border-radius:50%;background:#fff}
.ptime{flex:none;font:11.5px var(--mono);opacity:.75;min-width:84px;text-align:right;font-variant-numeric:tabular-nums}
#subs span.in{animation:subin .38s cubic-bezier(.2,.7,.2,1)}
@keyframes subin{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
#subs span{display:inline-block}
/*@@LIVE_CSS@@*/
</style></head>
<body>
<section class="stage">
  <div class="top">
    <div class="brand"><div class="logo"><!--@@MARK@@--></div>wonderflow</div>
    <nav class="crumbs" id="crumbs"></nav>
    <span class="sp"></span>
    <button class="tbtn" id="back" disabled title="Zoom out to the previous level"><svg class="i" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m20 20-4.8-4.8M7.5 10.5h6"/></svg>Zoom out</button>
    <button class="tbtn on" id="journeyBtn" title="Show or hide the journey map"><svg class="i" viewBox="0 0 24 24"><rect x="3" y="4" width="6" height="5" rx="1"/><rect x="15" y="4" width="6" height="5" rx="1"/><rect x="15" y="15" width="6" height="5" rx="1"/><path d="M9 6.5h6M12 6.5v11h3"/></svg>Journey</button>
    <button class="tbtn on" id="sound" title="Narration on/off"><svg class="i" viewBox="0 0 24 24"><path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg><span>Voice</span></button>
    <button class="tbtn" id="restart" title="New topic"><svg class="i" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>New topic</button>
  </div>
  <div id="vp">
    <div id="start">
      <!--@@GLASS@@-->
      <div class="wordmark"><!--@@WORDMARK@@--></div>
      <h1>What do you want to explore?</h1>
      <p>Pick any topic. Click a label to zoom deeper, type “zoom in” for new directions, or ask anything — every answer becomes a new picture.</p>
      <form class="bigin" id="startform"><input id="topic" placeholder="e.g. a volcano, the human eye, a smartphone…" autocomplete="off"><button class="go">Explore <svg class="i" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form>
      <div class="examples" id="examples"></div>
      <div class="labline"><b>…or run an experiment.</b> Gemini designs it, Espresso draws it, you grab it and play.</div>
      <div class="examples labs" id="labs"></div>
    </div>
    <div id="status"><span class="g">·</span><span class="s"></span><span class="t"></span></div>
    <div class="stagebtns"><button class="tbtn life" id="lifebtn" hidden title="Turn this picture into a running simulation">⚡<span>Bring it to life</span></button><button class="tbtn" id="replay" hidden title="Replay narration"><svg class="i" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>Replay</button></div>
    <div id="subs" class="off"><span></span></div>
    <div id="player" class="off">
      <button class="pb" id="pPrev" title="Previous sentence (←)"><svg viewBox="0 0 24 24"><path d="M6 5v14"/><path d="M19 5 9 12l10 7z"/></svg></button>
      <button class="pb main" id="pPlay" title="Pause (Space)"></button>
      <button class="pb" id="pNext" title="Next sentence (→)"><svg viewBox="0 0 24 24"><path d="M18 5v14"/><path d="m5 5 10 7-10 7z"/></svg></button>
      <div class="ptrack"><div class="pticks" id="pTicks"></div><input type="range" id="pSeek" min="0" max="10000" value="0" aria-label="Narration position"></div>
      <span class="ptime" id="pTime">0:00 / 0:00</span>
      <button class="pb rate" id="pRate" title="Speed">1×</button>
    </div>
    <div id="tip"></div>
    <div class="hint" id="hint"></div>
    <div class="kindtag" id="kindtag" hidden></div>
<!--@@LIVE_HTML@@-->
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
  <div class="qhelp" id="qhelp"><button data-q="zoom in">zoom in</button><button data-q="zoom out">zoom out</button><button data-q="bring it to life">⚡ bring it to life</button><button data-q="experiments">🧪 experiments</button><button data-q="Why is this important?">why is this important?</button></div>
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
  flask: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4a2 2 0 0 0 1.8-3l-5-9V3"/><path d="M7.5 15h9"/>',
};
const VIA = {start: "", part: "label", option: "zoom in", question: "question", out: "zoom out", experiment: "experiment"};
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
function hint(text) { const h = $("hint"); h.textContent = text || (S.cur ? "Click any label to zoom in · ⚡ bring it to life · ask anything" : ""); h.classList.toggle("hot", !!text); }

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
      t.addEventListener("mouseenter", () => { svg._labelHover = true; if (!LIVE.on) showPart(svg, t, label); });
      t.addEventListener("mouseleave", () => { svg._labelHover = false; hidePart(svg); });
    });
    // the other direction: hovering a part lights up its label; clicking a part zooms into it.
    // Hit-test by point, because leader lines and their dots often sit on top of the part.
    let raf = 0;
    svg.addEventListener("mousemove", e => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        if (svg._labelHover || LIVE.on) return;   // in live mode parts are grabbed, not highlighted
        const h = partAtPoint(svg, e.clientX, e.clientY);
        if (h) { if (svg._hov !== h.t) showPart(svg, h.t, h.label); }
        else if (svg._hov) hidePart(svg);
      });
    });
    svg.addEventListener("mouseleave", () => hidePart(svg));
    svg.addEventListener("click", e => {
      if (e.target.closest?.(".zt") || LIVE.on) return;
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
  stopLive();   // a simulation belongs to the picture it runs on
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
  $("replay").hidden = false; $("lifebtn").hidden = false;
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
  stopLive();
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
  stopLive();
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
    const d = await api("/api/draw", {prompt: node.picture_prompt, title: node.title, subject: node.subject, kind: node.picture_kind});
    node.svg = d.svg; node.drawn = d.prompt_used; node.engine = d.engine; node.alt_prompt = d.alt_prompt; node.state = "done";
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
async function checkPicture(node, shown, replacement) {
  node.verify = "pending"; setVerify(node);
  try {
    const png = await toPng(node.svg);
    node.verify = await api("/api/verify", {png, topic: S.topic, title: node.title, prompt: shown || node.picture_prompt, narration: node.narration, replacement: !!replacement});
  } catch (e) { node.verify = null; }
  setVerify(node);
}
// Gemini fact-checks every picture. When Espresso invented something useless, we try simpler requests for the same subject
// (the plain "labelled diagram of <subject>", then the checker's own suggestion) and keep the picture that scores best.
async function verify(node) {
  await checkPicture(node);
  const useless = v => !!v && v !== "pending" && v.severity === "major", points = v => !v || v === "pending" ? 5 : v.ok ? 10 : v.score;
  if (!useless(node.verify) || node.retried) return;
  node.retried = true;
  const snap = () => ({svg: node.svg, verify: node.verify, drawn: node.drawn, engine: node.engine});
  let best = snap(); const first = node.svg, tried = new Set([String(node.drawn || node.picture_prompt).toLowerCase()]);
  for (let round = 0; round < 2 && useless(node.verify); round++) {
    const next = [node.alt_prompt, node.verify.better_prompt, best.verify.better_prompt].find(q => q && !tried.has(q.toLowerCase()));
    if (!next) break;
    tried.add(next.toLowerCase());
    if (S.cur === node.id && !S.busy) status("That picture came out wrong — drawing a simpler one…");
    try {
      const d = await api("/api/draw", {prompt: next, title: node.title});
      Object.assign(node, {svg: d.svg, drawn: d.prompt_used, engine: d.engine, sim: null});
      if (S.cur === node.id) swapPicture(node);
      await checkPicture(node, next, true);
    } catch (e) { break; }
    if (points(node.verify) > points(best.verify)) best = snap();
  }
  if (S.cur === node.id && !S.busy && !LIVE.loading) status(null);
  const replaced = best.svg !== first;
  if (node.svg !== best.svg) { Object.assign(node, best, {sim: null}); if (S.cur === node.id) swapPicture(node); }
  setVerify(node); renderTree();
  if (replaced && !useless(node.verify)) msgNote("Espresso’s first picture was wrong, so I replaced it with a simpler one.");
}
// Replace the picture of the level on screen (same level, better drawing): a quiet cross-fade, no zoom.
function swapPicture(node) {
  stopLive();
  const old = currentLayer(), L = makeLayer(node); L.classList.add("current");
  L.style.transition = "none"; L.style.opacity = "0"; vp.appendChild(L); L.getBoundingClientRect();
  L.style.transition = "opacity .6s ease"; L.style.opacity = "1";
  if (old) { clearTimeout(old._drift); old.classList.remove("current"); old.style.transition = "opacity .5s"; old.style.opacity = "0"; setTimeout(() => old.remove(), 600); }
  finishReveal(node, L);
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

/* ---------- narrator: voice + subtitles + player ---------- */
// One position (characters into the narration) drives everything: subtitles, the seek bar and the time.
// Gradium audio can seek anywhere; the browser voice restarts from the sentence you seek to; without voice we just read.
let audio = null, speakId = 0, subTick = null;
const CPS = 15.5;  // characters per second at 1x, used when we have to estimate
const N = {text: "", parts: [], starts: [], total: 1, mode: "wait", playing: false, ended: false, pos: 0, last: -1,
           lastT: 0, seg: 0, segT0: 0, segPos: 0, gotB: false, rate: 1, scrubbing: false,
           vis: 0, bPos: 0, bT: 0, aCT: 0, aT: 0};  // vis = smoothed position shown on the seek bar
try { N.rate = parseFloat(localStorage.getItem("dz-rate")) || 1; } catch {}
const RATES = [0.75, 1, 1.25, 1.5, 2];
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
  if (span.textContent !== text || box.classList.contains("off")) {
    span.textContent = text; span.classList.remove("in"); void span.offsetWidth; span.classList.add("in");
  }
  box.classList.remove("off");
}
function idxAt(pos) { let i = 0; while (i + 1 < N.starts.length && N.starts[i + 1] <= pos) i++; return i; }
function stopSpeak() {
  speakId++; cancelAnimationFrame(subTick); showSub(null);
  if (audio) { audio.pause(); audio = null; }
  N.seg++; try { speechSynthesis.cancel(); } catch {}
  N.playing = false; N.text = ""; $("player").classList.add("off");
}
function prepareVoice(text) {
  if (!S.voice || !S.gradium || !text) return null;
  return fetch("/api/tts", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text})})
    .then(r => r.ok ? r.blob() : null).catch(() => null);
}
async function narrate(text, prepared, from = 0) {
  stopSpeak(); if (!text) return;
  const my = speakId;
  N.text = text; N.parts = chunks(text); N.starts = []; let acc = 0;
  N.parts.forEach(p => { N.starts.push(acc); acc += p.length + 1; });
  N.total = Math.max(1, acc); N.pos = N.vis = Math.min(from, N.total - 1); N.ended = false; N.last = -1; N.mode = "wait";
  N.playing = true; N.lastT = performance.now();
  buildTicks(); $("player").classList.remove("off"); setPlayIcon(); updatePlayer();
  showSub(N.parts[idxAt(N.pos)]);
  const loop = () => { if (my !== speakId) return; tickN(my); subTick = requestAnimationFrame(loop); };
  subTick = requestAnimationFrame(loop);
  if (S.voice && S.gradium) {
    try {
      const blob = await (prepared || prepareVoice(text));
      if (my !== speakId) return;
      if (blob) {
        const a = audio = new Audio(URL.createObjectURL(blob));
        a.playbackRate = N.rate; a.preservesPitch = true;
        a.onended = () => { if (my === speakId) endN(); };
        await new Promise(r => { if (a.readyState >= 1) r(); else { a.onloadedmetadata = r; setTimeout(r, 1500); } });
        if (my !== speakId) return;
        N.mode = "audio";
        if (isFinite(a.duration) && N.pos > 0) a.currentTime = N.pos / N.total * a.duration;
        if (N.playing) a.play().catch(() => {});
        return;
      }
    } catch {}
    if (my !== speakId) return;
  }
  if (S.voice && "speechSynthesis" in window) { N.mode = "tts"; if (N.playing) speakFrom(N.pos); return; }
  N.mode = "read";
}
// The browser voice cannot seek inside an utterance, so we speak from the start of the sentence at `pos`.
function speakFrom(pos) {
  try { speechSynthesis.cancel(); } catch {}
  const seg = ++N.seg, k = idxAt(pos), base = N.starts[k];
  N.pos = N.vis = N.bPos = base; N.segPos = base; N.segT0 = N.bT = performance.now(); N.gotB = false;
  const u = new SpeechSynthesisUtterance(N.parts.slice(k).join(" "));
  u.lang = "en-US"; u.rate = Math.min(2, 1.02 * N.rate);
  u.onboundary = e => { if (seg !== N.seg) return; N.gotB = true; N.pos = N.bPos = base + e.charIndex; N.bT = performance.now(); };
  const fallback = () => { N.mode = "read"; N.pos = base; N.lastT = performance.now(); };  // no usable voice: keep reading
  u.onend = () => { if (seg !== N.seg) return; if (performance.now() - N.segT0 < 400 && u.text.length > 20) fallback(); else endN(); };
  u.onerror = e => { if (seg === N.seg && e.error !== "interrupted" && e.error !== "canceled") fallback(); };
  try { speechSynthesis.speak(u); } catch { fallback(); }
}
function tickN(my) {
  if (my !== speakId) return;
  const now = performance.now(), dt = Math.min(0.1, (now - N.lastT) / 1000); N.lastT = now;
  const speed = CPS * N.rate;  // characters per second
  let target = N.pos;
  if (N.playing) {
    if (N.mode === "audio" && audio && isFinite(audio.duration) && audio.duration > 0) {
      // the browser reports audio time in steps: carry it forward between reports
      const ct = audio.currentTime; if (ct !== N.aCT) { N.aCT = ct; N.aT = now; }
      const t = audio.paused ? ct : Math.min(audio.duration, N.aCT + (now - N.aT) / 1000 * N.rate);
      N.pos = ct / audio.duration * N.total; target = t / audio.duration * N.total;
    }
    else if (N.mode === "read") { N.pos += speed * dt; target = N.pos; if (N.pos >= N.total) endN(); }
    else if (N.mode === "tts") {
      if (!N.gotB) { N.pos = Math.min(N.total - 1, N.segPos + speed * (now - N.segT0) / 1000); target = N.pos; }
      else target = Math.min(N.bPos + speed * (now - N.bT) / 1000, N.bPos + 30, N.total);  // glide between words
    }
  }
  // ease the visible position toward the target; far jumps (seek) snap
  if (Math.abs(target - N.vis) > N.total * 0.2) N.vis = target;
  else N.vis += (target - N.vis) * (1 - Math.exp(-dt / 0.12));
  if (N.scrubbing || N.ended) return;
  const i = idxAt(N.pos); if (i !== N.last) { N.last = i; showSub(N.parts[i]); }
  updatePlayer(N.vis);
}
function endN() {
  N.playing = false; N.ended = true; N.pos = N.vis = N.total; setPlayIcon(); updatePlayer();
  setTimeout(() => { if (N.ended) showSub(null); }, 1800);
}
function playN() {
  if (!N.text) return;
  if (N.ended) { N.ended = false; N.pos = N.vis = 0; N.last = -1; }
  N.playing = true; N.lastT = performance.now();
  if (N.mode === "audio" && audio) { if (isFinite(audio.duration)) audio.currentTime = N.pos / N.total * audio.duration; audio.play().catch(() => {}); }
  else if (N.mode === "tts") speakFrom(N.pos);
  showSub(N.parts[idxAt(N.pos)]); setPlayIcon();
}
function pauseN() {
  N.playing = false;
  if (N.mode === "audio" && audio) audio.pause();
  else if (N.mode === "tts") { N.seg++; try { speechSynthesis.cancel(); } catch {} }
  setPlayIcon();
}
function toggleN() { if (N.playing) pauseN(); else playN(); }
function seekN(pos) {
  if (!N.text) return;
  pos = Math.max(0, Math.min(N.total - 1, pos)); N.ended = false; N.pos = N.vis = pos; N.last = -1;
  if (N.mode === "audio" && audio && isFinite(audio.duration)) audio.currentTime = pos / N.total * audio.duration;
  else if (N.mode === "tts" && N.playing) speakFrom(pos);
  N.aCT = -1; showSub(N.parts[idxAt(N.pos)]); updatePlayer();
}
function stepN(dir) {  // previous / next sentence; "previous" first goes back to the start of the current one
  if (!N.text) return;
  let i = idxAt(Math.min(N.pos, N.total - 1));
  if (dir < 0) { if (N.pos - N.starts[i] < CPS * N.rate * 1.2 && i > 0) i--; }
  else { if (i + 1 >= N.starts.length) return; i++; }
  seekN(N.starts[i]); if (!N.playing) playN();
}
function setRate(r) {
  N.rate = r; try { localStorage.setItem("dz-rate", r); } catch {}
  if (audio) audio.playbackRate = r;
  if (N.mode === "tts" && N.playing) speakFrom(N.pos);
  $("pRate").textContent = (r === 1 ? "1" : String(r)) + "×"; updatePlayer();
}
function fmtT(sec) { sec = Math.max(0, Math.round(sec)); return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2, "0"); }
function durationS() { return N.mode === "audio" && audio && isFinite(audio.duration) ? audio.duration : N.total / CPS; }
function updatePlayer(pos = N.vis) {
  const f = Math.max(0, Math.min(1, pos / N.total));
  if (!N.scrubbing) $("pSeek").value = Math.round(f * 10000);
  $("pSeek").style.setProperty("--f", (f * 100) + "%");
  $("pTime").textContent = fmtT(f * durationS()) + " / " + fmtT(durationS());
}
function setPlayIcon() {
  const want = N.playing ? "pause" : "play"; if ($("pPlay").dataset.icon === want) return;
  $("pPlay").dataset.icon = want; $("pPlay").classList.remove("pop"); void $("pPlay").offsetWidth; $("pPlay").classList.add("pop");
  $("pPlay").innerHTML = N.playing ? '<svg viewBox="0 0 24 24"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>'
                                   : '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg>';
  $("pPlay").title = (N.playing ? "Pause" : "Play") + " (Space)";
}
function buildTicks() {  // a small mark at the start of every subtitle sentence
  const t = $("pTicks"); t.innerHTML = "";
  N.starts.slice(1).forEach(st => { const d = el("i"); d.style.left = (st / N.total * 100) + "%"; t.appendChild(d); });
}
(() => {
  const seek = $("pSeek");
  seek.addEventListener("input", () => {  // scrubbing: preview the subtitle where you would land
    N.scrubbing = true; const pos = seek.value / 10000 * N.total;
    showSub(N.parts[idxAt(Math.min(pos, N.total - 1))]); updatePlayer(pos);
  });
  seek.addEventListener("change", () => { N.scrubbing = false; seekN(seek.value / 10000 * N.total); if (!N.playing) playN(); });
  $("pPlay").onclick = toggleN;
  $("pPrev").onclick = () => stepN(-1);
  $("pNext").onclick = () => stepN(1);
  $("pRate").onclick = () => setRate(RATES[(RATES.indexOf(N.rate) + 1) % RATES.length] || 1);
  $("pRate").textContent = (N.rate === 1 ? "1" : String(N.rate)) + "×";
  document.addEventListener("keydown", e => {
    if (!N.text || (typeof LIVE !== "undefined" && LIVE.on)) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) return;
    if (e.code === "Space") { e.preventDefault(); toggleN(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); stepN(-1); }
    else if (e.key === "ArrowRight") { e.preventDefault(); stepN(1); }
  });
})();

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
  const ex = text.match(/^\s*(?:experiment|simulate|simulation|lab)\s*[:\-—]?\s+(.{3,})$/i);
  if (ex && !/^(it|this)\b/i.test(ex[1])) { msgUser(text); return goExperiment(ex[1]); }
  if (/^\s*(experiments?|suggest (an )?experiments?|lab)\s*[.!?]?\s*$/i.test(text)) { msgUser(text); return askExperiments(); }
  if (!S.topic) return startTopic(text);
  if (/^\s*(zoom( in)?|zoom deeper|go deeper|deeper|dive( in)?|more|options|where next\??)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return askOptions(); }
  if (/^\s*(zoom out|back|go back|up)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return zoomOut(); }
  if (/^\s*(bring (it|this) to life|make (it|this) (move|live|alive)|animate( it| this)?|simulate (it|this)|go live|live|stop|exit live)\s*[.!]?\s*$/i.test(text)) { msgUser(text); return bringToLife(); }
  if (LIVE.on) { msgUser(text); return whatIf(text); }   // while a simulation runs, everything you say changes the experiment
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
    const d = await api("/api/draw", {prompt: node.picture_prompt, title: node.title, subject: node.subject, kind: node.picture_kind});
    node.svg = d.svg; node.drawn = d.prompt_used; node.engine = d.engine; node.alt_prompt = d.alt_prompt; node.state = "done";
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
  stopLive(); stopSpeak(); S.topic = null; S.cur = null; S.nodes = {}; S.order = []; vp.querySelectorAll(".layer").forEach(l => l.remove());
  $("start").classList.remove("gone"); $("crumbs").innerHTML = ""; $("kindtag").hidden = true; $("replay").hidden = true; $("lifebtn").hidden = true; $("back").disabled = true; hint(null);
  msgs.innerHTML = ""; welcome(); renderTree(); $("topic").value = ""; $("topic").focus();
};
$("sound").onclick = () => {
  S.voice = !S.voice; $("sound").classList.toggle("on", S.voice);
  if (N.text) { const t = N.text, p = N.pos, playing = N.playing && !N.ended; narrate(t, null, p); if (!playing) pauseN(); }
};
document.querySelectorAll("#qhelp button").forEach(b => b.onclick = () => { $("ta").value = b.dataset.q; send(); });
EXAMPLES.forEach(x => { const b = el("button", "chip"); b.textContent = x; b.onclick = () => startTopic(x); $("examples").appendChild(b); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && S.cur && document.activeElement !== $("ta")) { if (LIVE.on) stopLive(); else zoomOut(); } });

/*@@LIVE_JS@@*/

function welcome() { msgNote("Pick a topic to start. I’ll draw it, tell its story, and you decide where to zoom next."); }
fetch("/api/config").then(r => r.json()).then(c => {
  S.gradium = c.gradium; $("model").textContent = (c.gradium ? "Gradium voice · " : "browser voice · ") + c.model;
}).catch(() => {});
welcome(); renderTree(); $("topic").focus();
</script>
</body></html>"""

# ----------------------------------------------------------------------------------------------
# LIVE mode (client): the Espresso picture becomes a running simulation
# ----------------------------------------------------------------------------------------------
LIVE_CSS = r"""
/* ---------- live mode ---------- */
.tbtn.life{color:#fff;background:var(--grad);border-color:var(--accent);font-weight:600;box-shadow:0 4px 14px rgba(0,71,255,.3)}
.tbtn.life:hover{background:var(--grad);filter:brightness(1.08);color:#fff;border-color:var(--accent-2)}
.tbtn.life.on{background:var(--panel);color:var(--accent-2)}
.labline{margin-top:26px;font-size:13px;color:rgba(255,255,255,.85);text-shadow:0 1px 12px rgba(0,20,120,.4)}
.labline b{color:#fff;font-weight:600}
.examples.labs{margin-top:10px}
.chip.lab{border-color:color-mix(in srgb,var(--accent) 40%,var(--border));color:var(--accent-2)}
.chip.lab:hover{background:color-mix(in srgb,var(--accent) 8%,var(--panel));color:var(--accent-2);border-color:var(--accent)}
#vp.live .layer.current{inset:0 296px 200px 0;padding:22px 22px 14px}
#vp.live .layer.current svg{touch-action:none}
#vp.live .hint,#vp.live .kindtag{display:none}
#vp.live #subs{bottom:256px;left:calc(50% - 148px);max-width:min(600px,58%)}
#vp.live #player{bottom:206px;left:calc(50% - 148px);width:min(580px,56%)}
#vp.live #subs span{font-size:15.5px}
#vp.live .stagebtns{right:308px}
.lv-side{position:absolute;right:12px;top:12px;bottom:12px;width:272px;overflow:auto;background:var(--side);border:1px solid var(--border);border-radius:14px;padding:14px;z-index:3;display:flex;flex-direction:column;gap:12px}
.lv-h{display:flex;align-items:flex-start;gap:7px;font:500 17px/1.25 var(--serif)}
.lv-h .bolt{color:var(--accent)}
.lv-x{color:var(--muted);font-size:13px;line-height:1.45}
.lv-p{display:grid;grid-template-columns:1fr auto;gap:2px 8px;align-items:baseline;margin-bottom:9px;font-size:13px}
.lv-p output{font:12px var(--mono);color:var(--accent-2)}
.lv-p input{grid-column:1/3;width:100%;accent-color:var(--accent);margin:2px 0 0}
.lv-read{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.lv-read div{background:var(--panel);border:1px solid var(--border);border-radius:9px;padding:5px 8px;min-width:0}
.lv-read small{display:block;color:var(--faint);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.lv-read b{font:500 13px var(--mono);white-space:nowrap}
.lv-chal{background:color-mix(in srgb,var(--accent) 9%,var(--panel));border:1px solid color-mix(in srgb,var(--accent) 35%,var(--border));border-radius:10px;padding:8px 10px;font-size:13px}
.lv-chal small{display:block;color:var(--accent-2);font-weight:500;margin-bottom:2px}
.lv-chal.done{background:color-mix(in srgb,var(--ok) 12%,var(--panel));border-color:color-mix(in srgb,var(--ok) 45%,var(--border))}
.lv-chal.done small{color:var(--ok)}
.lv-cap{font-size:11.5px;color:var(--faint);text-transform:uppercase;letter-spacing:.06em;margin-bottom:-6px}
.lv-side .targets{margin-top:0}
.lv-side .targets button{background:var(--panel);text-align:left;border-radius:10px;padding:5px 10px}
.lv-foot{margin-top:auto;display:flex;justify-content:space-between}
.lv-bottom{position:absolute;left:12px;right:296px;bottom:12px;height:186px;background:var(--side);border:1px solid var(--border);border-radius:14px;z-index:3;display:flex;flex-direction:column}
.lv-ctl{display:flex;align-items:center;gap:6px;padding:7px 10px;border-bottom:1px solid var(--border);overflow:hidden}
.lv-ctl>*{flex:none}
.lv-ctl .sp{flex:1}
.lv-ctl .ib{width:30px;height:30px}
.lv-t{font:12px var(--mono);color:var(--muted);margin-left:6px;min-width:64px;white-space:nowrap}
.lv-ctl .lv-tip{font-size:12px;color:var(--faint);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:0 1 auto;min-width:0}
.lv-plots{flex:1;display:flex;gap:8px;padding:8px;min-height:0}
.lv-plot{flex:1;position:relative;min-width:0;background:var(--panel);border:1px solid var(--border);border-radius:9px;overflow:hidden}
.lv-plot canvas{position:absolute;inset:0;width:100%;height:100%}
.lv-grab{cursor:grab}
.lv-grab:hover{filter:drop-shadow(0 0 2.5px var(--accent))}
.lv-dragging,.lv-dragging .lv-grab{cursor:grabbing!important}
.lv-ov{pointer-events:none}
@media (max-width:1100px){.lv-side{width:232px}#vp.live .layer.current{inset:0 256px 200px 0}.lv-bottom{right:256px}#vp.live .stagebtns{right:268px}}
"""

LIVE_HTML = r"""
    <div id="live" hidden>
      <div class="lv-side">
        <div class="lv-h"><span class="bolt">⚡</span><span id="lvTitle"></span></div>
        <div class="lv-x" id="lvExplain"></div>
        <div id="lvParams"></div>
        <div class="lv-read" id="lvRead"></div>
        <div class="lv-chal" id="lvChal" hidden><small></small><span></span></div>
        <div class="lv-cap" id="lvWhatCap">Ask what if…</div>
        <div class="targets" id="lvWhat"></div>
        <div class="lv-foot"><button class="mini" id="lvRegen" title="Ask Gemini to build the model again">↻ Rebuild model</button><button class="mini" id="lvResetAll" title="Sliders back to the original values">Reset all</button></div>
      </div>
      <div class="lv-bottom">
        <div class="lv-ctl">
          <button class="ib" id="lvReset" title="Restart from the beginning"><svg class="i" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg></button>
          <button class="ib send" id="lvPlay" title="Play / pause (space)"></button>
          <button class="ib" id="lvStep" title="One step forward"><svg class="i" viewBox="0 0 24 24"><path d="M6 5l9 7-9 7z"/><path d="M19 5v14"/></svg></button>
          <div class="tabs" id="lvSpeed"><button data-s="0.25">slow</button><button data-s="1" class="on">1×</button><button data-s="2">fast</button></div>
          <span class="lv-t" id="lvTime"></span><span class="sp"></span><span class="lv-tip" id="lvTip"></span>
        </div>
        <div class="lv-plots" id="lvPlots"></div>
      </div>
    </div>
"""

LIVE_JS = r"""
/* ====================================================================================================
   LIVE — the picture on screen becomes a simulation.
   Espresso drew the SVG once; everything below moves its own vector parts in the browser:
   part index → SimSpec from Gemini (/api/simulate) → RK4 engine → bindings, drag, sliders, live plots.
   ==================================================================================================== */
const LSHAPES = "path,rect,circle,ellipse,polygon,polyline,line";
const SVGNS = "http://www.w3.org/2000/svg";
const PALETTE = ["#0047FF", "#FF7A45", "#12A37A", "#8E5BB5"];
const TF = ["translateX", "translateY", "rotate", "scale", "scaleX", "scaleY"];
const LIVE = {on: false, node: null, svg: null, idx: null, c: null, env: null, playing: true, speed: 1, drag: null, raf: 0, last: 0, tick: 0, lastSay: 0, loading: false};
const PLAY_ICON = '<svg class="i" viewBox="0 0 24 24"><path d="M7 5l12 7-12 7z"/></svg>', PAUSE_ICON = '<svg class="i" viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>';

/* ---------- safe expression compiler: a tiny parser, never eval / new Function ---------- */
const FN = Object.assign(Object.create(null), {
  sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan, atan2: Math.atan2,
  sqrt: Math.sqrt, abs: Math.abs, exp: Math.exp, ln: Math.log, log: Math.log, log10: Math.log10, min: Math.min, max: Math.max,
  pow: Math.pow, sign: Math.sign, floor: Math.floor, ceil: Math.ceil, round: Math.round, hypot: Math.hypot,
  clamp: (x, a, b) => Math.min(Math.max(x, a), b), step: x => x > 0 ? 1 : 0, deg: x => x * 180 / Math.PI, rad: x => x * Math.PI / 180,
});
function compileExpr(src) {
  const s = String(src).replace(/Math\./g, "").replace(/\*\*/g, "^");
  const re = /\s*(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+|[A-Za-z_]\w*|<=|>=|==|!=|&&|\|\||[-+*\/%^()<>!?:,])/y;
  const tok = []; let i = 0;
  while (i < s.length) {
    re.lastIndex = i; const m = re.exec(s);
    if (!m) { if (!s.slice(i).trim()) break; throw new Error("cannot read “" + s.slice(i, i + 10) + "” in " + s); }
    tok.push(m[1]); i = re.lastIndex;
  }
  let p = 0;
  const eat = t => tok[p] === t ? (p++, true) : false;
  const need = t => { if (!eat(t)) throw new Error("expected " + t + " in " + s); };
  const CMP = {"<": (a, b) => a < b, ">": (a, b) => a > b, "<=": (a, b) => a <= b, ">=": (a, b) => a >= b, "==": (a, b) => a === b, "!=": (a, b) => a !== b};
  function ternary() { const c = or(); if (!eat("?")) return c; const a = ternary(); need(":"); const b = ternary(); return e => c(e) ? a(e) : b(e); }
  function or() { let a = and(); while (eat("||")) { const l = a, r = and(); a = e => (l(e) || r(e)) ? 1 : 0; } return a; }
  function and() { let a = cmp(); while (eat("&&")) { const l = a, r = cmp(); a = e => (l(e) && r(e)) ? 1 : 0; } return a; }
  function cmp() { const l = add(), f = CMP[tok[p]]; if (!f) return l; p++; const r = add(); return e => f(l(e), r(e)) ? 1 : 0; }
  function add() { let a = mul(); for (;;) { if (eat("+")) { const l = a, r = mul(); a = e => l(e) + r(e); } else if (eat("-")) { const l = a, r = mul(); a = e => l(e) - r(e); } else return a; } }
  function mul() { let a = unary(); for (;;) { if (eat("*")) { const l = a, r = unary(); a = e => l(e) * r(e); } else if (eat("/")) { const l = a, r = unary(); a = e => l(e) / r(e); } else if (eat("%")) { const l = a, r = unary(); a = e => l(e) % r(e); } else return a; } }
  function unary() { if (eat("-")) { const a = unary(); return e => -a(e); } if (eat("+")) return unary(); if (eat("!")) { const a = unary(); return e => a(e) ? 0 : 1; } const a = atom(); if (!eat("^")) return a; const b = unary(); return e => Math.pow(a(e), b(e)); }
  function atom() {
    const t = tok[p++];
    if (t === undefined) throw new Error("expression ends too early: " + s);
    if (t === "(") { const a = ternary(); need(")"); return a; }
    if (/^[\d.]/.test(t)) { const v = parseFloat(t); return () => v; }
    if (/^[A-Za-z_]/.test(t)) {
      if (eat("(")) {
        const f = FN[t], args = []; if (!f) throw new Error("unknown function " + t);
        if (!eat(")")) { do args.push(ternary()); while (eat(",")); need(")"); }
        if (args.length === 1) { const a = args[0]; return e => f(a(e)); }
        return e => f(...args.map(a => a(e)));
      }
      if (t === "pi" || t === "PI") return () => Math.PI;
      return e => { const v = e[t]; return typeof v === "number" ? v : 0; };   // env has no prototype: only declared ids resolve
    }
    throw new Error("unexpected " + t + " in " + s);
  }
  const f = ternary(); if (p !== tok.length) throw new Error("unexpected " + tok[p] + " in " + s);
  return f;
}

/* ---------- small helpers ---------- */
function fmt(v) { if (!Number.isFinite(v)) return "–"; const a = Math.abs(v); if (a < 1e-9) return "0"; if (a >= 1e6 || a < 1e-3) return v.toExponential(2); return String(+v.toPrecision(3)); }
function svgEl(tag, attrs, parent) { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }
function mmul(A, B) { return [A[0] * B[0] + A[2] * B[1], A[1] * B[0] + A[3] * B[1], A[0] * B[2] + A[2] * B[3], A[1] * B[2] + A[3] * B[3], A[0] * B[4] + A[2] * B[5] + A[4], A[1] * B[4] + A[3] * B[5] + A[5]]; }
function mapPt(M, q) { return M ? [M[0] * q[0] + M[2] * q[1] + M[4], M[1] * q[0] + M[3] * q[1] + M[5]] : q; }
function unmapPt(M, q) { if (!M) return q; const d = M[0] * M[3] - M[1] * M[2] || 1e-9, x = q[0] - M[4], y = q[1] - M[5]; return [(M[3] * x - M[2] * y) / d, (-M[1] * x + M[0] * y) / d]; }
function hexRgb(h) { h = h.slice(1); if (h.length < 6) h = [...h.slice(0, 3)].map(c => c + c).join(""); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); }
function mixColors(cols, k) { k = Math.min(Math.max(k, 0), 1) * (cols.length - 1); const i = Math.min(Math.floor(k), cols.length - 2), f = k - i; return "rgb(" + cols[i].map((c, j) => Math.round(c + (cols[i + 1][j] - c) * f)).join(",") + ")"; }

/* ---------- 1. index the SVG: which shapes form which named part ---------- */
// Espresso diagrams come as <g data-part="bob">; illustrations name each shape with a comment (<!--spring-->).
function indexParts(svg) {
  const parts = new Map();
  const get = (key, name) => { if (!parts.has(key)) parts.set(key, {key, name: name || "", label: "", els: [], shapes: [], followers: []}); const P = parts.get(key); if (name && !P.name) P.name = name; return P; };
  const slug = s => s.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
  const firstComment = g => { for (const n of g.childNodes) if (n.nodeType === 8 && n.nodeValue.trim()) return n.nodeValue.trim(); return ""; };
  const isBg = s => s.getAttribute("data-role") === "background";
  if (svg.querySelector("[data-part]")) {
    svg.querySelectorAll("[data-part]").forEach(g => {
      if (g.closest("[data-labels]")) return;
      const P = get(g.getAttribute("data-part"), firstComment(g));
      const shapes = [...g.querySelectorAll(LSHAPES)].filter(s => !s.closest("[data-label]") && !isBg(s));
      if (shapes.length) { P.els.push(g); P.shapes.push(...shapes); } else P.followers.push({el: g});   // a label-only group follows its part
    });
    svg.querySelectorAll("[data-labels] [data-label]").forEach(g => { const P = parts.get(g.getAttribute("data-label")); if (P) P.followers.push({el: g}); });
  } else {
    const w = document.createTreeWalker(svg, NodeFilter.SHOW_COMMENT); let c, found = 0;
    while ((c = w.nextNode())) {
      const name = c.nodeValue.trim(); let s = c.nextSibling; while (s && s.nodeType !== 1) s = s.nextSibling;
      if (!name || !s || !s.matches(LSHAPES) || isBg(s)) continue;
      const P = get(slug(name) || "part", name), holder = s.closest("g[data-component-id]") || s;
      if (!P.els.includes(holder)) P.els.push(holder); P.shapes.push(s); found++;
    }
    if (!found) [...svg.querySelectorAll(LSHAPES)].filter(s => !isBg(s)).slice(0, 60).forEach((s, i) => { const P = get("e" + (i + 1)); P.els.push(s); P.shapes.push(s); });
    else splitObjects(parts, svg);
  }
  const r1 = v => Math.round(v * 10) / 10, at = (s, k) => r1(parseFloat(s.getAttribute(k)) || 0);
  const list = [];
  for (const P of parts.values()) {
    if (!P.els.length) continue;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; P.geo = []; P.pts = [];
    for (const s of P.shapes) {
      let b; try { b = s.getBBox(); } catch { continue; }
      x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y); x1 = Math.max(x1, b.x + b.width); y1 = Math.max(y1, b.y + b.height);
      P.pts.push([b.x + b.width / 2, b.y + b.height / 2]);
      if (P.geo.length >= 6) continue;
      const tag = s.tagName.toLowerCase();
      if (tag === "line") P.geo.push({t: "line", from: [at(s, "x1"), at(s, "y1")], to: [at(s, "x2"), at(s, "y2")]});
      else if (tag === "circle") P.geo.push({t: "circle", c: [at(s, "cx"), at(s, "cy")], r: at(s, "r")});
      else if (tag === "ellipse") P.geo.push({t: "ellipse", c: [at(s, "cx"), at(s, "cy")], rx: at(s, "rx"), ry: at(s, "ry")});
      else if (tag === "polygon" || tag === "polyline") P.geo.push({t: tag, pts: (s.getAttribute("points") || "").trim().split(/[\s,]+/).slice(0, 16).map(v => r1(parseFloat(v)))});
      else P.geo.push({t: tag, box: [r1(b.x), r1(b.y), r1(b.width), r1(b.height)]});
    }
    if (!Number.isFinite(x0)) continue;
    P.bbox = [x0, y0, x1 - x0, y1 - y0]; P.center = [(x0 + x1) / 2, (y0 + y1) / 2];
    for (const f of P.followers) {   // a label follows the point of its part it is attached to
      const dot = f.el.querySelector('circle[data-role="leader"]'); let c;
      if (dot) c = [parseFloat(dot.getAttribute("cx")) || 0, parseFloat(dot.getAttribute("cy")) || 0];
      else { let b; try { b = f.el.getBBox(); } catch { b = null; } c = b ? [b.x + b.width / 2, b.y + b.height / 2] : P.center; }
      f.anchor = dot ? c : P.pts.reduce((best, q) => Math.hypot(q[0] - c[0], q[1] - c[1]) < Math.hypot(best[0] - c[0], best[1] - c[1]) ? q : best, P.center);
      const tx = f.el.querySelector("text"); if (tx && !P.label) P.label = tx.textContent.trim();
    }
    list.push(P);
  }
  if (!svg.querySelector("[data-part]")) attachLabels(svg, list);
  list.forEach(P => P.followers.forEach(f => f.t0 = f.el.getAttribute("transform") || ""));   // indexed before anything moves
  return {list, byKey: new Map(list.map(P => [P.key, P])),
          summary: list.slice(0, 48).map(P => ({key: P.key, name: P.name, label: P.label, note: P.note || "", bbox: P.bbox.map(r1), shapes: P.geo}))};
}
// Two crates in one picture are both named "box frame". Shapes of one name that sit far apart are separate objects:
// box-frame, box-frame-2 … (left to right), so the model can move one and leave the other alone.
function splitObjects(parts, svg) {
  const vb = svg.viewBox.baseVal, thr = 0.05 * Math.max(vb.width || 800, vb.height || 600);
  for (const P of [...parts.values()]) {
    if (P.els.length < 2) continue;
    const boxes = P.els.map(e => { try { return e.getBBox(); } catch { return null; } }), grp = P.els.map((_, i) => i);
    const find = i => grp[i] === i ? i : (grp[i] = find(grp[i]));
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j]; if (!a || !b) continue;
      const dx = Math.max(a.x - b.x - b.width, b.x - a.x - a.width, 0), dy = Math.max(a.y - b.y - b.height, b.y - a.y - a.height, 0);
      if (Math.hypot(dx, dy) < thr) grp[find(i)] = find(j);
    }
    const roots = [...new Set(P.els.map((_, i) => find(i)))];
    if (roots.length < 2 || roots.length > 6) continue;
    parts.delete(P.key);
    roots.map(r => ({els: P.els.filter((_, i) => find(i) === r), x: Math.min(...boxes.filter((b, i) => b && find(i) === r).map(b => b.x))}))
      .sort((a, b) => a.x - b.x).forEach((c, k) => {
        const key = k ? P.key + "-" + (k + 1) : P.key;
        parts.set(key, {key, name: P.name, label: "", els: c.els, followers: [], shapes: P.shapes.filter(s => c.els.some(e => e === s || e.contains(s))),
                        note: "separate object " + (k + 1) + " of " + roots.length + " named '" + P.name + "' (numbered left to right)"});
      });
  }
}
// In illustrations the labels are loose <text> + leader line + dot. Tie each one to the part it points at (same mapping as
// the hover highlight), so the label travels with its part instead of pointing at empty space.
function attachLabels(svg, list) {
  const dots = [...svg.querySelectorAll("circle")].filter(c => (parseFloat(c.getAttribute("r")) || 9) < 3), taken = new Set();
  (svg._labels || []).forEach(({t, label}) => {
    let m = null, anchor = null; try { m = mapLabel(svg, t); } catch {}
    try {
      const tb = rootBox(svg, t), ends = m && m.leader && endpoints(svg, m.leader);
      if (ends) { const far = distToBox(ends[0], tb) <= distToBox(ends[1], tb) ? ends[1] : ends[0]; anchor = [far.x, far.y]; }
      else anchor = [tb.x + tb.w / 2, tb.y + tb.h / 2];
    } catch { return; }
    const hit = m && m.target, gap = P => distToBox({x: anchor[0], y: anchor[1]}, {x: P.bbox[0], y: P.bbox[1], w: P.bbox[2], h: P.bbox[3]});
    let P = hit ? list.find(P => P.els.some(e => e === hit || e.contains(hit) || hit.contains(e))) : null;
    if (!P) P = list.filter(P => sameLabel(P.name, label)).sort((a, b) => gap(a) - gap(b))[0];   // no shape under the leader: go by name, nearest object
    if (!P) return;
    const dot = dots.find(c => Math.hypot((parseFloat(c.getAttribute("cx")) || 0) - anchor[0], (parseFloat(c.getAttribute("cy")) || 0) - anchor[1]) < 2.5);
    for (const e of [t, m && m.leader, dot]) if (e && !taken.has(e)) { taken.add(e); P.followers.push({el: e, anchor}); }   // one owner per element
    if (!P.label) P.label = label;
  });
}

/* ---------- 2. compile a SimSpec against the indexed parts ---------- */
function originOf(o, P, byKey) {
  const [x, y, w, h] = P.bbox;
  if (Array.isArray(o) && o.length === 2 && o.every(Number.isFinite)) return o;
  if (typeof o === "string") { const k = {top: [x + w / 2, y], bottom: [x + w / 2, y + h], left: [x, y + h / 2], right: [x + w, y + h / 2]}[o]; if (k) return k; if (byKey.has(o)) return byKey.get(o).center; }
  return [x + w / 2, y + h / 2];
}
// Gemini says where a part goes on screen when its physical quantity grows ("up", "right"…). We measure what the binding
// really does at the drawn pose and flip it if it disagrees, so y-down and clockwise-positive never bite.
function signFor(b, P, base, C) {
  const spin = b.attr === "rotate" && (b.dir === "clockwise" ? 1 : b.dir === "counterclockwise" ? -1 : 0);
  let dot = spin;   // > 0: a growing expr value already moves the part the stated way
  if (!spin) {
    const want = {left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1]}[b.dir]; if (!want) return 1;
    const got = b.attr === "translateX" ? [1, 0] : b.attr === "translateY" ? [0, 1] : b.attr === "rotate" ? [-(P.center[1] - b.origin[1]), P.center[0] - b.origin[0]] : null;
    if (!got) return 1;
    const len = Math.hypot(got[0], got[1]); dot = got[0] * want[0] + got[1] * want[1];
    // turning about (almost) its own centre: "up"/"down" says nothing about the direction, so do not guess
    if (b.attr === "rotate" && len < 0.12 * Math.hypot(P.bbox[2], P.bbox[3])) return 1;
    if (!(len > 1e-6) || Math.abs(dot) < 0.15 * len) return 1;
  }
  const named = b.src.match(/[A-Za-z_]\w*/g) || [], params = C.spec.params.map(p => p.id);
  const order = [...named.filter(x => C.ids.includes(x)), ...C.ids, ...named.filter(x => params.includes(x))];
  for (const id of order) {   // the quantity this binding follows: the first variable that actually changes it
    const v = base[id], eps = 1e-4 * Math.max(1, Math.abs(v));
    base[id] = v + eps; derive(C, base); const hi = b.f(base); base[id] = v - eps; derive(C, base); const lo = b.f(base); base[id] = v; derive(C, base);
    const d = hi - lo; if (!Number.isFinite(d) || Math.abs(d) < 1e-12) continue;
    // A minus sign written into the expression means the model already thought about screen direction: trust it as written.
    // The hint only corrects the naive form (value grows with the quantity), where both readings of the hint agree.
    return d > 0 && dot < 0 ? -1 : 1;
  }
  return 1;
}
function compileSpec(spec, idx) {
  const C = {spec, ids: spec.state.map(s => s.id), ts: spec.time_scale > 0 ? spec.time_scale : 1, sync: {}, parts: []};
  C.eq = C.ids.map(id => compileExpr(spec.equations[id] ?? "0"));
  C.derived = (spec.derived || []).map(d => ({id: d.id, f: compileExpr(d.expr)}));
  C.events = (spec.events || []).map(ev => ({when: compileExpr(ev.when), say: ev.say || "", was: false, set: Object.entries(ev.set || {}).map(([id, x]) => [id, compileExpr(x)])}));
  C.check = spec.challenge ? compileExpr(spec.challenge.check) : null;
  // x' = v: while x is being dragged its velocity is held at zero
  C.vel = {}; C.ids.forEach(id => { const src = String(spec.equations[id] ?? "").trim(); C.vel[id] = C.ids.includes(src) && src !== id ? [src] : []; });
  idx.list.forEach(P => { P.tf = []; P.styles = []; P.M = null; P.dash = 0; P.moves = false; P.parent = null; P.pin = false; });
  const use = key => { const P = idx.byKey.get(key); if (P && !C.parts.includes(P)) C.parts.push(P); return P; };
  for (const b of spec.bindings || []) {
    const P = use(b.part); if (!P) continue;
    const f = compileExpr(b.expr);
    if (TF.includes(b.attr)) { P.tf.push({attr: b.attr, f, src: String(b.expr), dir: b.increase_moves, origin: originOf(b.origin, P, idx.byKey), v0: 0, sign: 1}); P.moves = true; }
    else P.styles.push({attr: b.attr, f, range: b.range || [0, 1], colors: (b.colors || ["#9CC7F0", "#E5533C"]).map(hexRgb)});
  }
  for (const a of spec.attach || []) {   // the child inherits the carrier's motion: bound once, connected at every angle
    const P = use(a.part), Q = use(a.to); if (!P || !Q || P === Q) continue;
    let loop = false; for (let n = Q, i = 0; n && i < 8; n = n.parent, i++) if (n === P) loop = true;
    if (loop) continue;
    P.parent = Q; P.pin = a.mode === "pin"; P.moves = true;
    if (P.pin) {   // an upright rider follows the point where it touches its carrier
      const [x, y, w, h] = P.bbox, qb = {x: Q.bbox[0], y: Q.bbox[1], w: Q.bbox[2], h: Q.bbox[3]};
      P.pinAt = [[x + w / 2, y], [x + w / 2, y + h], [x, y + h / 2], [x + w, y + h / 2], P.center]
        .map(q => [distToBox({x: q[0], y: q[1]}, qb), q]).sort((u, v) => u[0] - v[0])[0][1];
    }
    carrierSpan(P);
  }
  C.vectors = (spec.vectors || []).map(v => ({label: v.label, at: Array.isArray(v.at) ? v.at : use(v.at), dx: compileExpr(v.dx), dy: compileExpr(v.dy), color: v.color})).filter(v => v.at);
  C.trails = (spec.trails || []).map(t => ({P: use(t.part), color: t.color, pts: []})).filter(t => t.P);
  C.flows = (spec.flows || []).map(fl => { const P = use(fl.along), g = P && P.shapes.find(s => s.getTotalLength && s.getTotalLength() > 20); return g ? {P, g, len: g.getTotalLength(), speed: compileExpr(fl.speed), count: fl.count, color: fl.color, phase: 0} : null; }).filter(Boolean);
  const meta = {}; [...spec.state, ...(spec.derived || []), ...spec.params].forEach(x => meta[x.id] = x);
  C.meta = meta;
  C.plots = (spec.plots || []).map(pl => pl.x ? {title: pl.title, xy: [pl.x, pl.y], data: []} : {title: pl.title, series: pl.series, data: []});
  C.readouts = (spec.readouts && spec.readouts.length ? spec.readouts : [...C.ids, ...(spec.derived || []).map(d => d.id)]).slice(0, 6);
  // reference pose: the picture as Espresso drew it. Every transform is measured relative to it.
  const base = Object.create(null); base.t = 0;
  spec.params.forEach(p => base[p.id] = spec.drawn?.[p.id] ?? p.value);
  spec.state.forEach(s => base[s.id] = spec.drawn?.[s.id] ?? s.init);
  derive(C, base);
  C.parts.forEach(P => P.tf.forEach(b => { const v = b.f(base), sc = b.attr.startsWith("scale"); b.v0 = Number.isFinite(v) ? v : (sc ? 1 : 0); if (sc && Math.abs(b.v0) < 1e-9) b.v0 = 1; b.sign = signFor(b, P, base, C); }));
  return C;
}
function partMatrix(P, env, depth = 0) {
  const own = ownMatrix(P, env), Q = P.parent;
  if (!Q || depth > 6) return own;
  const pm = partMatrix(Q, env, depth + 1);
  if (!P.pin) return mmul(pm, own);
  const c = mapPt(own, P.pinAt || P.center), q = mapPt(pm, c);
  own[4] += q[0] - c[0]; own[5] += q[1] - c[1];
  return own;
}
/* Things have size: a part that sits on another part (a weight on a beam, a block on a ramp) must stay on it.
   The span is measured once from the drawn geometry, along the carrier's long side. */
function carrierSpan(P) {
  const q = P.parent.bbox, c0 = P.pinAt || P.center, horiz = q[2] >= q[3], half = 0.5 * (horiz ? P.bbox[2] : P.bbox[3]);
  const a = horiz ? q[0] : q[1], b = a + (horiz ? q[2] : q[3]), c = horiz ? c0[0] : c0[1];
  P.span = {axis: horiz ? 0 : 1, lo: Math.min(a + half, c), hi: Math.max(b - half, c)};   // the drawn position is always allowed
}
function onCarrier(P, env) { const c = mapPt(ownMatrix(P, env), P.pinAt || P.center)[P.span.axis]; return !Number.isFinite(c) || (c >= P.span.lo - 0.5 && c <= P.span.hi + 0.5); }
function riderPos(P, env) { return mapPt(ownMatrix(P, env), P.pinAt || P.center)[P.span.axis]; }
// Slider and drag range of every parameter, narrowed to the values where all riders it moves are still on their carriers.
function paramLimits(C, env) {
  const riders = C.parts.filter(P => P.parent && P.tf.length), lim = {}, N = 120;
  for (const p of C.spec.params) {
    lim[p.id] = [p.min, p.max];
    if (!riders.length || !(p.max > p.min)) continue;
    const keep = env[p.id], at = i => p.min + (p.max - p.min) * i / N, ok = [];
    for (let i = 0; i <= N; i++) { env[p.id] = at(i); derive(C, env); ok.push(riders.every(P => onCarrier(P, env))); }
    env[p.id] = keep; derive(C, env);
    if (!ok.includes(false) || !ok.includes(true)) continue;   // this parameter moves nobody off a carrier (or nothing can be done)
    const ref = C.spec.drawn?.[p.id] ?? p.value;
    let i0 = Math.min(N, Math.max(0, Math.round((ref - p.min) / (p.max - p.min) * N)));
    if (!ok[i0]) { let best = -1; ok.forEach((v, i) => { if (v && (best < 0 || Math.abs(i - i0) < Math.abs(best - i0))) best = i; }); i0 = best; }
    let a = i0, b = i0; while (a > 0 && ok[a - 1]) a--; while (b < N && ok[b + 1]) b++;
    lim[p.id] = [at(a), at(b)];
  }
  return lim;
}
function ownMatrix(P, env) {
  let tx = 0, ty = 0, rot = 0, ro = null, sx = 1, sy = 1, so = null;
  for (const b of P.tf) {
    const v = b.f(env); if (!Number.isFinite(v)) continue;
    if (b.attr === "translateX") tx += b.sign * (v - b.v0);
    else if (b.attr === "translateY") ty += b.sign * (v - b.v0);
    else if (b.attr === "rotate") { rot += b.sign * (v - b.v0); ro = b.origin; }
    else { let k = v / b.v0; k = Math.min(Math.max(k, -40), 40); if (Math.abs(k) < 1e-3) k = 1e-3; so = b.origin; if (b.attr !== "scaleY") sx *= k; if (b.attr !== "scaleX") sy *= k; }
  }
  let M = so ? [sx, 0, 0, sy, so[0] - sx * so[0], so[1] - sy * so[1]] : [1, 0, 0, 1, 0, 0];
  if (ro) { const a = rot * Math.PI / 180, c = Math.cos(a), s = Math.sin(a); M = mmul([c, s, -s, c, ro[0] - c * ro[0] + s * ro[1], ro[1] - s * ro[0] - c * ro[1]], M); }
  M[4] += tx; M[5] += ty;
  return M;
}

/* ---------- 3. the engine: RK4 with instant events ---------- */
function derive(C, env) { for (const d of C.derived) { const v = d.f(env); env[d.id] = Number.isFinite(v) ? v : 0; } }
function rhs(C, env, y, t, out) { for (let i = 0; i < y.length; i++) env[C.ids[i]] = y[i]; env.t = t; derive(C, env); for (let i = 0; i < y.length; i++) out[i] = C.eq[i](env); }
function stepSim(C, env, h) {
  const n = C.ids.length, t0 = env.t, y0 = C.ids.map(id => env[id]), y = new Array(n), k1 = new Array(n), k2 = new Array(n), k3 = new Array(n), k4 = new Array(n);
  rhs(C, env, y0, t0, k1);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h / 2 * k1[i]; rhs(C, env, y, t0 + h / 2, k2);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h / 2 * k2[i]; rhs(C, env, y, t0 + h / 2, k3);
  for (let i = 0; i < n; i++) y[i] = y0[i] + h * k3[i]; rhs(C, env, y, t0 + h, k4);
  let ok = true;
  for (let i = 0; i < n; i++) { y[i] = y0[i] + h / 6 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]); if (!Number.isFinite(y[i])) ok = false; }
  if (!ok) { for (let i = 0; i < n; i++) env[C.ids[i]] = y0[i]; env.t = t0; derive(C, env); return false; }
  for (let i = 0; i < n; i++) env[C.ids[i]] = y[i]; env.t = t0 + h; derive(C, env);
  for (const ev of C.events) {
    const on = !!ev.when(env);
    if (on && ev.set.length) { const vals = ev.set.map(([id, f]) => [id, f(env)]); vals.forEach(([id, v]) => { if (Number.isFinite(v)) env[id] = v; }); derive(C, env); }
    if (on && !ev.was && ev.say) liveSay(ev.say);
    ev.was = on;
  }
  return true;
}
function liveSay(text) { const now = performance.now(); if (now - LIVE.lastSay < 6000) return; LIVE.lastSay = now; narrate(text); }
function resetState(C, env, keep) {
  env.t = 0; C.spec.state.forEach(s => env[s.id] = keep && Number.isFinite(keep[s.id]) ? keep[s.id] : s.init); derive(C, env);
  C.events.forEach(ev => ev.was = !!ev.when(env)); C.plots.forEach(pl => { pl.data = []; pl.lo = pl.hi = undefined; }); C.trails.forEach(t => t.pts = []);
  LIVE.solved = false; LIVE.armed = !!C.check && !C.check(env); LIVE.t0 = performance.now(); showChallenge();
}

/* ---------- 4. start / stop ---------- */
async function bringToLife(fresh) {
  const node = S.nodes[S.cur];
  if (!node?.svg) return toast("Pick a topic first");
  if (LIVE.on && !fresh) return stopLive();
  if (S.busy || LIVE.loading) return toast("Still working…");
  const svg = currentLayer()?.querySelector("svg"); if (!svg) return;
  if (LIVE.on) stopLive();
  const idx = indexParts(svg);
  if (!idx.list.length) return msgErr("This picture has no separate vector parts to animate. Try a diagram.");
  if (!node.sim || fresh) {
    LIVE.loading = true; status("Gemini is working out how it moves…");
    try {
      const png = await toPng(node.svg).catch(() => "");
      node.sim = await api("/api/simulate", {topic: S.topic, title: node.title, narration: node.narration, brief: node.sim_brief || "", key: node.drawn || node.picture_prompt, viewBox: svg.getAttribute("viewBox"), parts: idx.summary, png, fresh: !!fresh});
    } catch (e) { msgErr("Could not bring it to life: " + e.message); return; }
    finally { LIVE.loading = false; status(null); }
  }
  if (S.cur !== node.id || currentLayer()?.querySelector("svg") !== svg) return;   // the learner moved on meanwhile
  const vb0 = (svg.getAttribute("viewBox") || "0 0 640 480").split(/[\s,]+/).map(Number);
  Object.assign(LIVE, {on: true, node, svg, idx, playing: true, drag: null, vb0, vb: vb0.slice()});
  hidePart(svg);
  document.body.classList.add("journey-closed");   // the experiment needs the whole stage; the node map comes back on exit
  vp.classList.add("live"); $("live").hidden = false; $("lifebtn").classList.add("on"); $("lifebtn").lastChild.textContent = "Exit live";
  try { loadSpec(node.sim); } catch (e) { stopLive(); node.sim = null; return msgErr("The model could not be loaded: " + e.message); }
  svg.addEventListener("pointerdown", dragStart); svg.addEventListener("pointermove", dragMove);
  svg.addEventListener("pointerup", dragEnd); svg.addEventListener("pointercancel", dragEnd);
  msgNote("⚡ “" + (node.sim.title || node.title) + "” is live — drag the highlighted parts, move the sliders, or ask “what if…”");
  LIVE.last = performance.now(); cancelAnimationFrame(LIVE.raf); LIVE.raf = requestAnimationFrame(liveFrame);
}
function loadSpec(spec, opts = {}) {
  clearVisuals();
  const C = compileSpec(spec, LIVE.idx), old = LIVE.env, env = Object.create(null);
  spec.params.forEach(p => env[p.id] = p.value);
  const keep = opts.keep && old ? Object.assign({}, old, opts.state || {}) : (opts.state || null);
  LIVE.c = C; LIVE.env = env; resetState(C, env, keep);
  C.lim = paramLimits(C, env);
  spec.params.forEach(p => env[p.id] = Math.min(Math.max(env[p.id], C.lim[p.id][0]), C.lim[p.id][1])); derive(C, env);
  // a state variable that slides a rider along its carrier stops at the carrier's end
  C.guards = [];
  C.parts.filter(P => P.parent && P.tf.length).forEach(P => C.ids.forEach(id => {
    const v = env[id], eps = 1e-3 * Math.max(1, Math.abs(v)), a = riderPos(P, env); env[id] = v + eps; derive(C, env); const b = riderPos(P, env); env[id] = v; derive(C, env);
    if (Math.abs(b - a) > 1e-9) C.guards.push({P, id, ok: onCarrier(P, env)});
  }));
  if (opts.keep && old) env.t = old.t;
  LIVE.ov = svgEl("g", {class: "lv-ov"}, LIVE.svg);
  LIVE.u = Math.max(LIVE.vb0[2], LIVE.vb0[3]) / 640;
  C.trails.forEach(t => t.el = svgEl("polyline", {fill: "none", stroke: t.color, "stroke-width": 1.6 * LIVE.u, "stroke-opacity": .55, "stroke-linejoin": "round"}, LIVE.ov));
  C.flows.forEach(fl => fl.dots = Array.from({length: fl.count}, () => svgEl("circle", {r: 3 * LIVE.u, fill: fl.color}, LIVE.ov)));
  C.vectors.forEach(v => { v.g = svgEl("g", {}, LIVE.ov); v.line = svgEl("line", {stroke: v.color, "stroke-width": 2.6 * LIVE.u, "stroke-linecap": "round"}, v.g); v.head = svgEl("polygon", {fill: v.color}, v.g);
    v.text = svgEl("text", {fill: v.color, "font-size": 12 * LIVE.u, "font-weight": 600, "text-anchor": "middle", "paint-order": "stroke", stroke: "#fff", "stroke-width": 3 * LIVE.u}, v.g); v.text.textContent = v.label; });
  C.parts.forEach(P => { if (P.moves) P.els.forEach(e => e.classList.add("lv-grab")); });
  buildPanel(C); liveRender(0);
}
function clearVisuals() {
  if (!LIVE.idx) return;
  LIVE.ov?.remove(); LIVE.ov = null;
  LIVE.idx.list.forEach(P => {
    P.els.forEach(e => { e.removeAttribute("transform"); e.classList.remove("lv-grab"); e.style.opacity = ""; });
    P.followers.forEach(f => { if (f.t0) f.el.setAttribute("transform", f.t0); else f.el.removeAttribute("transform"); });
    P.shapes.forEach(s => { s.style.fill = s.style.stroke = s.style.strokeWidth = s.style.strokeDasharray = s.style.strokeDashoffset = ""; });
  });
}
function stopLive() {
  if (!LIVE.on) return;
  cancelAnimationFrame(LIVE.raf); clearVisuals();
  const svg = LIVE.svg; svg.setAttribute("viewBox", LIVE.vb0.join(" ")); svg.removeEventListener("pointerdown", dragStart); svg.removeEventListener("pointermove", dragMove);
  svg.removeEventListener("pointerup", dragEnd); svg.removeEventListener("pointercancel", dragEnd); svg.classList.remove("lv-dragging");
  Object.assign(LIVE, {on: false, node: null, svg: null, idx: null, c: null, env: null, drag: null});
  document.body.classList.toggle("journey-closed", !G.open); if (G.open) setTimeout(renderGraph, 320);
  vp.classList.remove("live"); $("live").hidden = true; $("lifebtn").classList.remove("on"); $("lifebtn").lastChild.textContent = "Bring it to life";
}

/* ---------- 5. the frame: advance, move the parts, draw the plots ---------- */
function liveFrame(now) {
  if (!LIVE.on) return;
  const real = Math.min(0.05, Math.max(0, (now - LIVE.last) / 1000)); LIVE.last = now;
  const C = LIVE.c, env = LIVE.env, run = LIVE.playing && !LIVE.drag;
  if (run) advance(real * LIVE.speed * C.ts);
  liveRender(run ? real * LIVE.speed : 0);
  LIVE.raf = requestAnimationFrame(liveFrame);
}
function advance(simDt) {
  const C = LIVE.c, env = LIVE.env, n = 16, h = simDt / n;
  for (let i = 0; i < n; i++) {
    const before = C.guards.map(g => env[g.id]);
    if (!stepSim(C, env, h)) { LIVE.playing = false; resetState(C, env); toast("The numbers ran away, so I restarted the run. Try gentler settings."); break; }
    C.guards.forEach((g, k) => {   // reached the end of what it sits on: stay there, lose the speed
      const now = onCarrier(g.P, env);
      if (g.ok && !now) { env[g.id] = before[k]; C.vel[g.id].forEach(v => env[v] = 0); derive(C, env); } else g.ok = now;
    });
  }
  for (const pl of C.plots) {
    if (pl.xy) { pl.data.push([env[pl.xy[0]], env[pl.xy[1]]]); if (pl.data.length > 1500) pl.data.shift(); }
    else { pl.data.push([env.t, ...pl.series.map(id => env[id])]); const win = 10 * C.ts; while (pl.data.length > 2 && pl.data[0][0] < env.t - win) pl.data.shift(); }
  }
  const won = C.check && !LIVE.solved && !!C.check(env);
  if (C.check && !LIVE.armed && !won) LIVE.armed = true;   // a goal that is already met at the start only counts after it was lost once
  if (won && LIVE.armed) { LIVE.solved = true; LIVE.solvedIn = (performance.now() - LIVE.t0) / 1000; showChallenge(); toast("Challenge solved!"); liveSay("Challenge solved. Nicely done."); }
}
function liveRender(dt) {
  const C = LIVE.c, env = LIVE.env, u = LIVE.u;
  for (const P of C.parts) {
    if (P.moves) {
      const M = partMatrix(P, env);
      if (M.every(Number.isFinite)) {
        P.M = M; const m = "matrix(" + M.map(v => +v.toFixed(4)).join(" ") + ")";
        P.els.forEach(e => e.setAttribute("transform", m));
        P.followers.forEach(f => { const q = mapPt(M, f.anchor); f.el.setAttribute("transform", "translate(" + (q[0] - f.anchor[0]).toFixed(2) + " " + (q[1] - f.anchor[1]).toFixed(2) + ") " + f.t0); });
      }
    }
    for (const b of P.styles) {
      const v = b.f(env); if (!Number.isFinite(v)) continue;
      if (b.attr === "opacity") P.els.forEach(e => e.style.opacity = Math.min(Math.max(v, 0), 1));
      else if (b.attr === "strokeWidth") P.shapes.forEach(s => s.style.strokeWidth = Math.max(v, 0));
      else if (b.attr === "dashFlow") { P.dash += v * dt; P.shapes.forEach(s => { if ((s.getAttribute("stroke") || "none") === "none") return; s.style.strokeDasharray = 7 * u + " " + 6 * u; s.style.strokeDashoffset = -P.dash; }); }
      else { const col = mixColors(b.colors, (v - b.range[0]) / (b.range[1] - b.range[0])); P.shapes.forEach(s => { const cur = s.getAttribute(b.attr); if (cur && cur !== "none" || b.attr === "fill" && !cur) s.style[b.attr] = col; }); }
    }
  }
  for (const t of C.trails) {
    if (dt > 0) { const q = mapPt(t.P.M, t.P.center), l = t.pts[t.pts.length - 1]; if (!l || Math.hypot(q[0] - l[0], q[1] - l[1]) > 1.5 * u) { t.pts.push(q); if (t.pts.length > 400) t.pts.shift(); } }
    t.el.setAttribute("points", t.pts.map(q => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" "));
  }
  for (const fl of C.flows) {
    const sp = fl.speed(env); if (Number.isFinite(sp)) fl.phase += sp * dt;
    fl.dots.forEach((d, i) => { const s = (((fl.phase + i * fl.len / fl.count) % fl.len) + fl.len) % fl.len, q0 = fl.g.getPointAtLength(s), q = mapPt(fl.P.M, [q0.x, q0.y]); d.setAttribute("cx", q[0].toFixed(1)); d.setAttribute("cy", q[1].toFixed(1)); });
  }
  for (const v of C.vectors) {
    const a = Array.isArray(v.at) ? v.at : mapPt(v.at.M, v.at.center), dx = v.dx(env), dy = v.dy(env), len = Math.hypot(dx, dy);
    if (!Number.isFinite(len) || len < 2 * u) { v.g.setAttribute("visibility", "hidden"); continue; }
    v.g.setAttribute("visibility", "visible");
    const k = Math.min(1, 400 * u / len), ex = a[0] + dx * k, ey = a[1] + dy * k, ux = dx / len, uy = dy / len, hs = 8 * u;
    v.line.setAttribute("x1", a[0]); v.line.setAttribute("y1", a[1]); v.line.setAttribute("x2", ex - ux * hs); v.line.setAttribute("y2", ey - uy * hs);
    v.head.setAttribute("points", [[ex, ey], [ex - ux * hs * 1.5 - uy * hs * .6, ey - uy * hs * 1.5 + ux * hs * .6], [ex - ux * hs * 1.5 + uy * hs * .6, ey - uy * hs * 1.5 - ux * hs * .6]].map(q => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" "));
    v.text.setAttribute("x", ex + ux * 14 * u); v.text.setAttribute("y", ey + uy * 14 * u + 4 * u);
  }
  if (LIVE.tick++ % 5 === 0) {
    C.readouts.forEach((id, i) => { const cell = $("lvRead").children[i]; if (cell) cell.lastChild.textContent = fmt(env[id]) + (C.meta[id]?.unit ? " " + C.meta[id].unit : ""); });
    $("lvTime").textContent = "t = " + fmt(Math.round(env.t * 100) / 100) + " s";
  }
  C.plots.forEach(drawPlot);
  liveCamera();
}
// Follow the action: the viewBox grows (up to 2.5x) to keep every moving part in the picture, and eases back afterwards.
function liveCamera() {
  const v = LIVE.vb0, cur = LIVE.vb, m = 0.04 * Math.max(v[2], v[3]);
  let x0 = v[0], y0 = v[1], x1 = v[0] + v[2], y1 = v[1] + v[3];
  for (const P of LIVE.c.parts) {
    if (!P.moves || !P.M) continue;
    const [bx, by, bw, bh] = P.bbox;
    for (const q of [[bx, by], [bx + bw, by], [bx, by + bh], [bx + bw, by + bh]]) {
      const r = mapPt(P.M, q);
      if (r[0] < v[0]) x0 = Math.min(x0, r[0] - m); if (r[1] < v[1]) y0 = Math.min(y0, r[1] - m);
      if (r[0] > v[0] + v[2]) x1 = Math.max(x1, r[0] + m); if (r[1] > v[1] + v[3]) y1 = Math.max(y1, r[1] + m);
    }
  }
  x0 = Math.max(Math.min(x0, v[0]), v[0] - 0.75 * v[2]); x1 = Math.min(Math.max(x1, v[0] + v[2]), v[0] + 1.75 * v[2]);
  y0 = Math.max(Math.min(y0, v[1]), v[1] - 0.75 * v[3]); y1 = Math.min(Math.max(y1, v[1] + v[3]), v[1] + 1.75 * v[3]);
  const tgt = [x0, y0, x1 - x0, y1 - y0]; let moved = false;
  for (let i = 0; i < 4; i++) { const d = tgt[i] - cur[i]; if (Math.abs(d) > 0.05) { cur[i] += d * 0.14; moved = true; } }
  if (moved) LIVE.svg.setAttribute("viewBox", cur.map(n => n.toFixed(2)).join(" "));
}
function drawPlot(pl) {
  const cv = pl.cv; if (!cv) return;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1; if (!W || !H) return;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const L = 46, R = 8, T = 20, B = 8, C = LIVE.c, d = pl.data;
  g.font = "11px ui-sans-serif,system-ui,sans-serif"; g.textBaseline = "alphabetic"; g.fillStyle = "#5B6685"; g.textAlign = "left"; g.fillText(pl.title, 8, 13);
  if (!pl.xy && pl.series.length > 1) { let x = W - 8; g.textAlign = "right"; pl.series.slice().reverse().forEach((id, j) => { const i = pl.series.length - 1 - j, name = C.meta[id]?.label || id; g.fillStyle = PALETTE[i % 4]; g.fillText(name, x, 13); x -= g.measureText(name).width + 12; }); }
  if (d.length < 2) return;
  let xa, xb, lo = Infinity, hi = -Infinity;
  if (pl.xy) { xa = Infinity; xb = -Infinity; for (const q of d) { xa = Math.min(xa, q[0]); xb = Math.max(xb, q[0]); lo = Math.min(lo, q[1]); hi = Math.max(hi, q[1]); } }
  else { const win = 10 * C.ts; xb = Math.max(d[d.length - 1][0], win); xa = xb - win; for (const q of d) for (let j = 1; j < q.length; j++) { lo = Math.min(lo, q[j]); hi = Math.max(hi, q[j]); } }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return;
  const padY = (hi - lo) * .1 || Math.abs(hi) * .1 || 1; lo -= padY; hi += padY;
  pl.lo = pl.lo === undefined ? lo : Math.min(lo, pl.lo + (lo - pl.lo) * .08); pl.hi = pl.hi === undefined ? hi : Math.max(hi, pl.hi + (hi - pl.hi) * .08);
  if (xb - xa < 1e-12) { xa -= 1; xb += 1; } else if (pl.xy) { const px = (xb - xa) * .08; xa -= px; xb += px; }
  const X = v => L + (v - xa) / (xb - xa) * (W - L - R), Y = v => T + (pl.hi - v) / (pl.hi - pl.lo) * (H - T - B);
  g.strokeStyle = "#DFE5F2"; g.lineWidth = 1; g.beginPath(); g.moveTo(L, T); g.lineTo(L, H - B); g.lineTo(W - R, H - B); g.stroke();
  if (pl.lo < 0 && pl.hi > 0) { g.setLineDash([3, 3]); g.beginPath(); g.moveTo(L, Y(0)); g.lineTo(W - R, Y(0)); g.stroke(); g.setLineDash([]); }
  if (pl.xy && xa < 0 && xb > 0) { g.setLineDash([3, 3]); g.beginPath(); g.moveTo(X(0), T); g.lineTo(X(0), H - B); g.stroke(); g.setLineDash([]); }
  g.fillStyle = "#9AA3BC"; g.textAlign = "right"; g.font = "10px ui-monospace,Menlo,monospace"; g.fillText(fmt(pl.hi), L - 4, T + 8); g.fillText(fmt(pl.lo), L - 4, H - B);
  const n = pl.xy ? 1 : pl.series.length; g.lineWidth = 1.8; g.lineJoin = "round";
  for (let j = 0; j < n; j++) { g.strokeStyle = PALETTE[j % 4]; g.beginPath(); d.forEach((q, i) => { const x = X(q[0]), y = Y(q[j + 1]); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); }
  if (pl.xy) { const q = d[d.length - 1]; g.fillStyle = PALETTE[0]; g.beginPath(); g.arc(X(q[0]), Y(q[1]), 3.5, 0, 7); g.fill(); }
}

/* ---------- 6. grab a part: the pointer pulls on whichever variable moves that part ---------- */
function svgPoint(e) { const m = LIVE.svg.getScreenCTM(); if (!m) return null; const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()); return [q.x, q.y]; }
function partOf(target) { for (let n = target; n && n !== LIVE.svg; n = n.parentNode) { const P = LIVE.c.parts.find(P => P.moves && P.els.includes(n)); if (P) return P; } return null; }
function sensitivity(P, grab, id, eps) { const env = LIVE.env, v = env[id], a = mapPt(partMatrix(P, env), grab); env[id] = v + eps; derive(LIVE.c, env); const b = mapPt(partMatrix(P, env), grab); env[id] = v; derive(LIVE.c, env); return [(b[0] - a[0]) / eps, (b[1] - a[1]) / eps]; }
function dragStart(e) {
  if (e.button || e.target.closest("text.zt")) return;
  const P = partOf(e.target), q = P && svgPoint(e); if (!q) return;
  const C = LIVE.c, env = LIVE.env, grab = unmapPt(partMatrix(P, env), q);
  let best = null;   // prefer a state variable; fall back to a parameter (e.g. dragging a ramp changes its angle)
  for (const id of C.ids) { const eps = 1e-4 * Math.max(1, Math.abs(env[id])), J = sensitivity(P, grab, id, eps), s = Math.hypot(J[0], J[1]); if (Number.isFinite(s) && s > 1e-6 && (!best || s > best.s)) best = {id, eps, s}; }
  if (!best) for (const p of C.spec.params) { const eps = (p.max - p.min) * 1e-4, J = sensitivity(P, grab, p.id, eps), s = Math.hypot(J[0], J[1]) * (p.max - p.min); if (Number.isFinite(s) && s > 1e-3 && (!best || s > best.s)) best = {id: p.id, eps, s, param: p}; }
  if (!best) return;
  e.preventDefault(); LIVE.svg.setPointerCapture(e.pointerId); LIVE.svg.classList.add("lv-dragging");
  LIVE.drag = {P, grab, ...best, last: env[best.id]};
}
function dragMove(e) {
  const D = LIVE.drag; if (!D) return; const q = svgPoint(e); if (!q) return;
  const C = LIVE.c, env = LIVE.env;
  for (let k = 0; k < 4; k++) {   // a few Newton steps along the variable that moves this part
    const cur = mapPt(partMatrix(D.P, env), D.grab), J = sensitivity(D.P, D.grab, D.id, D.eps), jj = J[0] * J[0] + J[1] * J[1];
    if (!(jj > 1e-12)) break;
    let v = env[D.id] + ((q[0] - cur[0]) * J[0] + (q[1] - cur[1]) * J[1]) / jj;
    if (D.param) v = Math.min(Math.max(v, C.lim[D.id][0]), C.lim[D.id][1]);
    if (!Number.isFinite(v)) break;
    env[D.id] = v;
  }
  if (D.param) C.sync[D.id]?.(); else C.vel[D.id].forEach(v => env[v] = 0);
  derive(C, env);
  if (!D.param) for (const g of C.guards) if (g.id === D.id && g.ok && !onCarrier(g.P, env)) { env[D.id] = D.last ?? env[D.id]; derive(C, env); return; }
  D.last = env[D.id];
}
function dragEnd() { if (!LIVE.drag) return; LIVE.drag = null; LIVE.svg?.classList.remove("lv-dragging"); LIVE.c?.events.forEach(ev => ev.was = !!ev.when(LIVE.env)); }

/* ---------- 7. the control panel ---------- */
function buildPanel(C) {
  const spec = C.spec, env = LIVE.env;
  $("lvTitle").textContent = spec.title || LIVE.node.title; $("lvExplain").textContent = spec.explain || "";
  const pb = $("lvParams"); pb.innerHTML = "";
  spec.params.forEach(p => {
    const row = el("label", "lv-p", '<span></span><output></output><input type="range">'), out = row.querySelector("output"), inp = row.querySelector("input");
    row.querySelector("span").textContent = p.label; const [lo, hi] = C.lim[p.id]; inp.min = lo; inp.max = hi; inp.step = (hi - lo) / 400 || 1; inp.value = env[p.id];
    const show = () => out.textContent = fmt(env[p.id]) + (p.unit ? " " + p.unit : "");
    inp.oninput = () => { env[p.id] = parseFloat(inp.value); show(); derive(C, env); };
    C.sync[p.id] = () => { inp.value = env[p.id]; show(); }; show(); pb.appendChild(row);
  });
  const rd = $("lvRead"); rd.innerHTML = "";
  C.readouts.forEach(id => { const d = el("div", "", "<small></small><b></b>"); d.firstChild.textContent = C.meta[id]?.label || id; rd.appendChild(d); });
  showChallenge();
  const wb = $("lvWhat"); wb.innerHTML = ""; $("lvWhatCap").hidden = !(spec.what_if || []).length;
  (spec.what_if || []).forEach(w => { const b = el("button"); b.textContent = w; b.onclick = () => { msgUser(w); whatIf(w); }; wb.appendChild(b); });
  const pp = $("lvPlots"); pp.innerHTML = "";
  C.plots.forEach(pl => { const box = el("div", "lv-plot"); pl.cv = document.createElement("canvas"); box.appendChild(pl.cv); pp.appendChild(box); });
  const grab = C.parts.filter(P => P.moves).map(P => P.label || P.name || P.key).slice(0, 3);
  $("lvTip").textContent = grab.length ? "Grab and drag: " + grab.join(", ") : "";
  $("lvPlay").innerHTML = LIVE.playing ? PAUSE_ICON : PLAY_ICON;
}
function showChallenge() {
  const ch = LIVE.c?.spec.challenge, box = $("lvChal"); box.hidden = !ch; if (!ch) return;
  box.classList.toggle("done", !!LIVE.solved);
  box.firstChild.textContent = LIVE.solved ? "✓ Challenge solved in " + LIVE.solvedIn.toFixed(1) + " s" : "Challenge";
  box.lastChild.textContent = ch.goal;
}
function setPlaying(on) { LIVE.playing = on; $("lvPlay").innerHTML = on ? PAUSE_ICON : PLAY_ICON; }
$("lvPlay").onclick = () => setPlaying(!LIVE.playing);
$("lvStep").onclick = () => { if (!LIVE.on) return; setPlaying(false); advance(LIVE.c.ts / 30); };
$("lvReset").onclick = () => { if (!LIVE.on) return; resetState(LIVE.c, LIVE.env); setPlaying(true); };
$("lvResetAll").onclick = () => { if (!LIVE.on) return; LIVE.c.spec.params.forEach(p => { LIVE.env[p.id] = p.value; LIVE.c.sync[p.id]?.(); }); resetState(LIVE.c, LIVE.env); setPlaying(true); };
$("lvRegen").onclick = () => bringToLife(true);
$("lifebtn").onclick = () => bringToLife();
document.querySelectorAll("#lvSpeed button").forEach(b => b.onclick = () => { LIVE.speed = parseFloat(b.dataset.s); document.querySelectorAll("#lvSpeed button").forEach(x => x.classList.toggle("on", x === b)); });
document.addEventListener("keydown", e => { if (e.code === "Space" && LIVE.on && !/^(INPUT|TEXTAREA|BUTTON)$/.test(document.activeElement?.tagName || "")) { e.preventDefault(); setPlaying(!LIVE.playing); } });

/* ---------- 8. “what if…”: Gemini changes the running experiment ---------- */
async function whatIf(question) {
  const node = LIVE.node; if (!node || LIVE.loading) return toast("Still working…");
  LIVE.loading = true; status("Thinking about “what if”…"); const typing = msgTyping();
  try {
    const values = {}; LIVE.c.ids.forEach(id => values[id] = LIVE.env[id]); LIVE.c.spec.params.forEach(p => values[p.id] = LIVE.env[p.id]);
    const live = Object.assign({}, node.sim, {params: node.sim.params.map(p => Object.assign({}, p, {value: LIVE.env[p.id]}))});   // keep what the learner set on the sliders
    const r = await api("/api/whatif", {topic: S.topic, title: node.title, question, spec: live, parts: LIVE.idx.list.map(P => P.key), values});
    const card = el("div", "card", '<div class="h"><span class="k">⚡</span>What if</div><div class="n"></div>'); card.querySelector(".n").textContent = r.say; typing.replaceWith(card); msgs.scrollTop = msgs.scrollHeight;
    if (LIVE.on && LIVE.node === node) { node.sim = r.spec; loadSpec(r.spec, {keep: !r.restart, state: r.state}); setPlaying(true); }
    narrate(r.say);
  } catch (e) { typing.remove(); msgErr("Could not change the experiment: " + e.message); }
  finally { LIVE.loading = false; status(null); }
}

/* ---------- 9. experiments designed by Gemini ---------- */
const LABS = ["a simple pendulum", "a mass bouncing on a spring", "a block sliding down an incline", "a cannonball fired from a cliff", "a ball bouncing on the floor", "a see-saw with two weights"];
async function goExperiment(idea) {
  idea = idea.trim(); if (!idea) return;
  if (S.busy || LIVE.loading) return toast("Still working…");
  if (LIVE.on) stopLive();
  if (!S.topic) { S.topic = idea; S.nodes = {}; S.order = []; S.cur = null; msgs.innerHTML = ""; msgNote("Experiment: " + idea); renderTree(); }
  const parent = S.nodes[S.cur] || null, ckey = "experiment:" + idea.toLowerCase();
  if (parent?.children[ckey]) { navigate(parent.children[ckey]); return bringToLife(); }
  S.busy = true; stopSpeak(); if (parent) holdZoom();
  status("Gemini is designing the experiment…"); const typing = msgTyping(); let node = null;
  try {
    const lvl = await api("/api/experiment", {topic: S.topic, path: titles(parent), idea});
    node = Object.assign({id: "n" + (++S.seq), parent: parent?.id || null, children: {}, via: "experiment"}, lvl);
    S.nodes[node.id] = node; S.order.push(node.id); if (parent) parent.children[ckey] = node.id;
    msgLevel(node, typing); narrate(node.narration);
    status(`Espresso is drawing “${node.title}”…`);
    const d = await api("/api/draw", {prompt: node.picture_prompt, title: node.title, subject: node.subject, kind: node.picture_kind});
    node.svg = d.svg; node.drawn = d.prompt_used; node.engine = d.engine; node.alt_prompt = d.alt_prompt; $("start").classList.add("gone"); reveal(node, "in");
  } catch (e) { typing.remove(); msgErr("Could not build the experiment: " + e.message); releaseZoom(); stopSpeak(); node = null; }
  finally { S.busy = false; status(null); }
  if (!node?.svg) return;
  if (node.engine === "generated") await verify(node); else verify(node);   // library diagrams are exact: check them in the background
  setTimeout(() => { if (S.cur === node.id && !LIVE.on) bringToLife(); }, node.engine === "generated" ? 300 : 1300);   // let the zoom-in settle
}
async function askExperiments() {
  if (S.busy) return toast("Still drawing…");
  const node = S.nodes[S.cur] || null, typing = msgTyping(); let opts;
  try { opts = (await api("/api/experiments", {topic: S.topic || "", path: titles(node)})).options; }
  catch (e) { typing.remove(); return msgErr("Could not get experiments: " + e.message); }
  typing.remove();
  if (!opts.length) return msgNote("No experiment ideas this time. Describe one yourself: “experiment: …”");
  const box = push(el("div", "opts"));
  opts.forEach(o => {
    const b = el("button", "opt", `<span class="ic">${icon("flask")}</span><div><b></b><span></span></div>`);
    b.querySelector("b").textContent = o.title; b.querySelector("span:last-child").textContent = o.teaser;
    b.onclick = () => { msgUser("🧪 " + o.title); goExperiment(o.idea); };
    box.appendChild(b);
  });
  msgs.scrollTop = msgs.scrollHeight;
}
LABS.forEach(x => { const b = el("button", "chip lab"); b.textContent = "🧪 " + x; b.onclick = () => goExperiment(x); $("labs").appendChild(b); });
"""

# Brand (wonderflow): the logotype pattern mark and the stacked "wonder / flow" wordmark, drawn inline.
BRAND_MARK_D = "M264.125 6.94198C134.4 23.1109 25.8179 128.556 5.77357 257.818C1.3154 286.586 -0.847574 400.676 0.306958 546.134L2.22655 786.845L250.868 788.654C387.618 789.644 500.039 791.192 500.692 792.093C501.339 792.987 503.69 941.278 505.909 1121.63C509.81 1438.85 510.409 1450.16 524.284 1468.52C558.308 1513.55 566.355 1515.86 689.535 1515.86C865.712 1515.86 851.399 1525.33 1110.4 1237.32C1200.54 1137.08 1320.81 1003.41 1377.67 940.267C1501.7 802.546 1512.88 795.504 1614.05 791.419H1681.86V1106.07C1681.86 1450.37 1681.26 1451.09 1725.74 1489.71C1757.16 1516.98 1785.75 1521.56 1902.16 1517.91C1993.83 1515.04 2016.22 1509.31 2066.46 1475.83C2085.8 1462.95 2250.22 1285.13 2436.48 1075.66C2613.52 876.568 2642.15 845.634 2666.04 827.615C2708.56 795.538 2742.02 790.284 2903.57 790.284H3052V398.579V6.88006L3026.09 2.07269C3011.85 -0.568257 2924.9 -0.705801 2832.89 1.77696C2696.35 5.4564 2656.26 8.84699 2614.82 20.2017C2515.63 47.3814 2432.38 100.86 2356.3 186.278C2331.63 213.981 2234.69 321.757 2140.87 425.779C2047.06 529.8 1936.12 632.916 1936.12 632.916C1881.52 696.815 1782.71 674.509 1782.71 674.509L1780.72 340.381L1778.72 6.25419L1735.51 5.49766C1605.47 3.22123 1474.26 8.5169 1439.01 17.4645C1384.95 31.185 1302.84 70.6822 1259.29 103.907C1239.13 119.292 1178.08 181.471 1123.62 242.082C1069.17 302.7 983.871 397.458 934.073 452.649C884.275 507.848 816.123 584.256 782.621 622.44C749.119 660.623 714.747 695.471 706.241 699.88C667.529 719.935 625.576 707.019 607.57 669.495C598.264 650.108 596.811 602.756 597.096 329.178C597.277 154.388 595.621 9.59667 593.417 7.41652C587.136 1.1993 313.324 0.807288 264.125 6.94198Z"
BRAND_WORDMARK_D = ['M642.548 570.067V785.552H587.806V570.067H540.031V521.297H587.806V473.522C587.806 441.174 605.224 423.756 637.571 423.756H828.174V785.552H773.929V467.053H658.97C648.52 467.053 642.548 473.024 642.548 483.475V521.297H716.201V570.067H642.548Z', 'M987.019 790.529C911.873 790.529 857.131 731.806 857.131 653.176C857.131 575.044 911.873 516.818 987.019 516.818C1061.17 516.818 1116.41 575.044 1116.41 653.176C1116.41 731.806 1061.17 790.529 987.019 790.529ZM987.019 743.252C1028.82 743.252 1062.17 708.913 1062.17 653.176C1062.17 597.438 1028.82 564.096 987.019 564.096C945.216 564.096 911.873 597.438 911.873 653.176C911.873 708.913 945.216 743.252 987.019 743.252Z', 'M1429.59 785.552H1374.85L1318.61 593.457L1262.88 785.552H1207.64L1131.49 521.297H1185.24L1234.51 710.904L1290.25 521.297H1347.48L1402.22 711.402L1451.99 521.297H1676.61V785.552Z', 'M298.096 357.317H243.354L187.119 165.222L131.381 357.317H76.1414L0 93.0617H53.7469L103.015 282.669L158.752 93.0617H215.983L270.725 283.166L320.491 93.0617H374.735L298.096 357.317Z', 'M519.39 362.294C444.244 362.294 389.501 303.57 389.501 224.941C389.501 146.809 444.244 88.5828 519.39 88.5828C593.54 88.5828 648.78 146.809 648.78 224.941C648.78 303.57 593.54 362.294 519.39 362.294ZM519.39 315.016C561.193 315.016 594.536 280.678 594.536 224.941C594.536 169.203 561.193 135.86 519.39 135.86C477.587 135.86 444.244 169.203 444.244 224.941C444.244 280.678 477.587 315.016 519.39 315.016Z', 'M745.827 204.039V357.317H691.085V93.0617H745.827V128.893C748.315 124.414 750.804 119.935 753.79 116.452C769.217 97.5406 791.612 88.0852 821.471 88.0852C885.669 88.0852 912.542 126.405 912.542 201.551V357.317H858.297V204.039C858.297 155.766 838.391 135.86 802.062 135.86C766.729 135.86 745.827 155.766 745.827 204.039Z', 'M954.734 224.941C954.734 145.813 1001.02 88.0852 1071.68 88.0852C1089.1 88.0852 1104.53 92.5641 1118.96 102.02C1133.39 110.48 1144.34 123.419 1152.3 140.837V0H1207.05V357.317H1152.3V310.537C1150.31 315.016 1147.82 319.495 1145.34 323.477C1129.91 349.355 1105.52 362.294 1071.19 362.294C1001.51 362.294 954.734 305.063 954.734 224.941ZM1009.97 223.448C1009.97 278.687 1038.84 311.035 1082.13 311.035C1110 311.035 1129.91 297.598 1143.35 272.218C1148.32 262.762 1151.31 250.819 1152.3 236.884V211.504C1151.31 197.57 1148.32 185.626 1143.84 175.673C1131.4 149.795 1109.5 135.362 1082.13 135.362C1038.84 135.362 1009.97 166.217 1009.97 223.448Z', 'M1367.4 362.294C1291.26 362.294 1240 306.059 1240 223.448C1240 145.813 1293.75 88.0852 1365.91 88.0852C1405.72 88.0852 1438.07 103.512 1460.46 130.884C1482.36 158.255 1489.33 190.105 1489.33 218.471C1489.33 224.941 1488.83 231.908 1488.33 238.875H1295.24C1296.73 252.312 1299.22 263.758 1303.7 273.213C1315.64 298.594 1337.54 313.026 1368.89 313.026C1406.71 313.026 1429.61 295.608 1437.57 263.758H1488.33C1474.89 327.955 1430.6 362.294 1367.4 362.294ZM1296.23 201.551H1434.09C1432.1 162.236 1407.21 132.377 1365.91 132.377C1336.05 132.377 1316.14 148.302 1303.7 174.18C1300.22 181.645 1297.73 191.1 1296.23 201.551Z', 'M1589.52 357.317H1534.78V93.0617H1589.52V131.879C1601.47 102.02 1623.36 93.0617 1646.75 93.0617H1676.61V149.297H1633.81C1608.43 149.297 1589.52 161.241 1589.52 194.584V357.317Z']
BRAND_MARK = f'<svg viewBox="0 0 3052 1519" aria-hidden="true"><path d="{BRAND_MARK_D}" fill="currentColor" fill-rule="evenodd"/></svg>'
BRAND_WORDMARK = ('<svg viewBox="0 0 1677 791" role="img" aria-label="wonderflow">'
                  + "".join(f'<path d="{d}" fill="currentColor"/>' for d in BRAND_WORDMARK_D) + "</svg>")
BRAND_FAVICON = "data:image/svg+xml," + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="16" fill="#0047FF"/>'
    f'<g transform="translate(9 20.5) scale(.01507)"><path d="{BRAND_MARK_D}" fill="#fff" fill-rule="evenodd"/></g></svg>')

BRAND_GLASS = (
    '<svg class="glass" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><defs>'
    f'<path id="wfMark" d="{BRAND_MARK_D}" fill-rule="evenodd"/>'
    '<clipPath id="wfClip"><use href="#wfMark" transform="translate(-268 -32) scale(.7)"/></clipPath>'
    '<radialGradient id="wfB1"><stop offset="0" stop-color="#A9CCFF" stop-opacity=".72"/><stop offset="1" stop-color="#A9CCFF" stop-opacity="0"/></radialGradient>'
    '<radialGradient id="wfB2"><stop offset="0" stop-color="#001C9E" stop-opacity=".8"/><stop offset="1" stop-color="#001C9E" stop-opacity="0"/></radialGradient>'
    '<radialGradient id="wfB3"><stop offset="0" stop-color="#6FE3FF" stop-opacity=".55"/><stop offset="1" stop-color="#6FE3FF" stop-opacity="0"/></radialGradient>'
    '<linearGradient id="wfTint" x1="0" y1="0" x2=".35" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".34"/><stop offset=".55" stop-color="#fff" stop-opacity=".1"/><stop offset="1" stop-color="#fff" stop-opacity=".04"/></linearGradient>'
    '<linearGradient id="wfRim" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".95"/><stop offset=".45" stop-color="#fff" stop-opacity=".18"/><stop offset="1" stop-color="#fff" stop-opacity=".6"/></linearGradient>'
    '<filter id="wfSoft2" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="14"/></filter>'
    '<g id="wfBlobs"><circle cx="1300" cy="150" r="560" fill="url(#wfB1)"/><circle cx="220" cy="930" r="640" fill="url(#wfB2)"/>'
    '<circle cx="980" cy="820" r="420" fill="url(#wfB3)"/><circle cx="420" cy="140" r="380" fill="url(#wfB1)" opacity=".55"/></g>'
    '</defs>'
    '<use href="#wfBlobs"/>'
    '<g clip-path="url(#wfClip)"><rect width="1600" height="1000" fill="#3B73FF" opacity=".42"/>'
    '<use href="#wfBlobs" transform="translate(800 500) scale(1.22) translate(-740 -560)"/>'
    '<rect width="1600" height="1000" fill="url(#wfTint)"/>'
    '<use href="#wfMark" transform="translate(-268 -32) scale(.7)" fill="none" stroke="url(#wfRim)" stroke-width="70" opacity=".5" filter="url(#wfSoft2)"/></g>'
    '<use href="#wfMark" transform="translate(-268 -32) scale(.7)" fill="none" stroke="url(#wfRim)" stroke-width="1.6" vector-effect="non-scaling-stroke"/>'
    '</svg>')

for _mark, _code in (("/*@@LIVE_CSS@@*/", LIVE_CSS), ("<!--@@LIVE_HTML@@-->", LIVE_HTML), ("/*@@LIVE_JS@@*/", LIVE_JS),
                     ("@@FAVICON@@", BRAND_FAVICON), ("<!--@@MARK@@-->", BRAND_MARK), ("<!--@@WORDMARK@@-->", BRAND_WORDMARK), ("<!--@@GLASS@@-->", BRAND_GLASS)):
    assert _mark in PAGE, _mark
    PAGE = PAGE.replace(_mark, _code)


# ----------------------------------------------------------------------------------------------
def load_dotenv():
    """KEY=value lines; also `export KEY=value`, quoted values and trailing ` # comments` (as in the README's example)."""
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].lstrip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                v = v.strip()
                if v[:1] in ("'", '"') and v[0] in v[1:]:
                    v = v[1:v.index(v[0], 1)]
                else:
                    v = re.split(r"\s+#", v, 1)[0].strip()
                os.environ.setdefault(k.strip(), v)


def use_gradium():
    """Narrate with Gradium when GRADIUM_API_KEY is set. DEEPZOOM_VOICE=browser forces the browser's built-in voice,
    DEEPZOOM_VOICE=gradium asks for the key if it is missing."""
    choice = os.environ.get("DEEPZOOM_VOICE", "").strip().lower()
    if choice:
        return choice == "gradium"
    return bool(os.environ.get("GRADIUM_API_KEY", "").strip())


def main():
    load_dotenv()
    CACHE.mkdir(exist_ok=True)
    port = int(os.environ.get("PORT", "8020"))
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((bind_host(), p), Handler)
            break
        except OSError:
            print(f"Port {p} is busy, trying {p + 1}…")
    else:
        raise SystemExit("No free port found.")

    asked = {}
    needed = [("espresso", "ESPRESSO_API_KEY", False), ("gemini", "GEMINI_API_KEY", False)]
    if use_gradium():
        needed.append(("gradium", "GRADIUM_API_KEY", True))
    else:
        KEYS["gradium"] = ""   # browser voice: Gradium is never called, even if a key is set
    for name, env, optional in needed:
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
    KEYS["stt"] = KEYS.get("gradium") or os.environ.get("GRADIUM_API_KEY", "").strip()   # microphone, even with the browser voice
    KEYS["tavily"] = os.environ.get("TAVILY_API_KEY", "").strip()   # optional: web facts and sources for every level
    if asked and input("Save these keys to .env next to this script for next time? [y/N] ").strip().lower() == "y":
        env = HERE / ".env"
        # a last line without a newline would swallow the first new key on the next start
        lead = "\n" if env.exists() and env.read_bytes()[-1:] not in (b"", b"\n") else ""
        with open(env, "a", encoding="utf-8") as f:
            f.write(lead + "".join(f"{k}={v}\n" for k, v in asked.items()))
        try:
            os.chmod(env, 0o600)   # keys: readable by the owner only
        except OSError:
            pass
        print("Saved to .env (keep it out of git).")

    url = f"http://localhost:{server.server_address[1]}"
    spare = os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
    print(f"wonderflow → {url}   model: {os.environ.get('GEMINI_MODEL', 'gemini-4-neon')}{f' (spare: {spare})' if spare else ''}   "
          f"voice: {'Gradium' if KEYS['gradium'] else 'browser'}   mic: {'Gradium' if KEYS['stt'] else 'browser'}   facts: {'Tavily' if KEYS['tavily'] else 'model only'}   Ctrl+C to stop")
    if (WEB_DIST / "index.html").is_file():
        print(f"UI: React app from web/dist (classic page: {url}/classic)")
    else:
        print("UI: classic page. For the React app: cd web && npm install && npm run build, then restart.")
    if not os.environ.get("DEEPZOOM_NO_BROWSER"):
        webbrowser.open(url)
    server.serve_forever()


if __name__ == "__main__":
    main()
