<p align="center">
  <img src="web/src/assets/intro-what.webp" alt="wonderflow" width="100%">
</p>

<h1 align="center">wonderflow</h1>

<p align="center"><b><i>Every textbook picture is frozen. We unfroze them.</i></b></p>

<p align="center"><b>Big Berlin Hack 2026 · Track: F13</b></p>

<p align="center">
  <a href="https://wonderflow-tpru7igijq-ey.a.run.app">
    <img src="https://img.shields.io/badge/%E2%96%B6%20%20TRY%20WONDERFLOW%20LIVE%20%E2%86%92-0047FF?style=for-the-badge" alt="Try wonderflow live" height="44">
  </a>
</p>

<p align="center">
  <a href="https://wonderflow-tpru7igijq-ey.a.run.app"><b>https://wonderflow-tpru7igijq-ey.a.run.app</b></a><br>
  <sub>No install, no sign-up. Open it in Chrome, type a topic (or pick one), and press <b>⚡ Bring it to life</b>.</sub>
</p>

<table align="center">
  <tr>
    <td align="center" width="120"><img src="docs/logos/f13.svg" height="48" alt="F13"><br><b>F13 Espresso</b><br><sub>track</sub></td>
    <td align="center" width="120"><img src="https://t0.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=http://deepmind.google&size=128" height="48" alt="Google DeepMind"><br><b>Google DeepMind</b><br><sub>Gemini 4 Neon</sub></td>
    <td align="center" width="120"><img src="https://cdn.simpleicons.org/googlegemini/8E75B2" height="48" alt="Gemini"><br><b>Gemini</b><br><sub>vision + reasoning</sub></td>
    <td align="center" width="120"><img src="https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=http://tavily.com&size=128" height="48" alt="Tavily"><br><b>Tavily</b><br><sub>web facts</sub></td>
    <td align="center" width="120"><img src="docs/logos/gradium.svg" height="48" alt="Gradium"><br><b>Gradium</b><br><sub>voice in + out</sub></td>
    <td align="center" width="120"><img src="https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=http://vonage.com&size=128" height="48" alt="Vonage"><br><b>Vonage</b><br><sub>Verify 2FA</sub></td>
    <td align="center" width="120"><img src="https://cdn.simpleicons.org/googlecloud/4285F4" height="48" alt="Google Cloud"><br><b>Google Cloud</b><br><sub>Cloud Run</sub></td>
  </tr>
</table>

<p align="center">
  <a href="#-60-seconds-for-judges">For judges</a> ·
  <a href="#-ready-made-wonderflows-from-verified-educators">Verified gallery</a> ·
  <a href="#-see-it-in-action">Examples</a> ·
  <a href="#-partner-technologies-where-and-how">Partner tech</a> ·
  <a href="#-architecture">Architecture</a> ·
  <a href="#-run-it">Run it</a> ·
  <a href="#-api-reference">API</a>
</p>

---

## ⏱ 60 seconds for judges

> [!IMPORTANT]
> **Live demo: [wonderflow-tpru7igijq-ey.a.run.app](https://wonderflow-tpru7igijq-ey.a.run.app)**
> (Google Cloud Run, Frankfurt). Try `the human heart`, then click a label to zoom in. Or try
> `experiment: a simple pendulum` → **⚡ Bring it to life** → ask *"what if we were on the Moon?"*.
> The hosted demo runs **all five partners: Espresso + Gemini + Tavily + Gradium + Vonage**. Press 🎤 and ask your
> question out loud; the web sources Tavily found for each level appear under it in the chat.

**What it is.** wonderflow turns any topic into an *explorable, living* picture. Type "the human heart" or
"a cannonball fired from a cliff": a labelled diagram appears, a voice explains it, and you **zoom into any label** to get
the next picture. Press **⚡ Bring it to life** and that same diagram becomes a running **physics/biology/chemistry
simulation**: drag the parts, move sliders, watch live plots, and ask *"what if we were on the Moon?"*, by voice or text.

**Who it is for.** Teachers on a classroom screen, students learning alone, researchers who want to *play* with a
mechanism rather than read about it.

**Why it needs F13's model (our track).** F13 Espresso emits **vector graphics with named parts**, not pixels.
That is the whole trick: because the bob, the string and the pivot are separate SVG elements, we can index them, bind
equations to them and move them at 60 fps. **A raster image could never be turned into a simulation. An Espresso SVG
can.** Every interactive feature in wonderflow exists only because the graphic is vector.

| Partner | What it does in wonderflow | Where in the code |
|---|---|---|
| **F13 Espresso** *(track)* | Draws every level as labelled vector art; the SVG parts become the moving parts of the simulation | [`deepzoom.py` → `espresso()`, `api_draw()`](deepzoom.py) |
| **Google DeepMind · Gemini 4 Neon** | The brain: plans each level, writes narration, **fact-checks every picture (vision)**, designs experiments, compiles the picture into a mathematical model, answers "what if…" | [`deepzoom.py` → `gemini()`](deepzoom.py), [`explainer.py`](explainer.py), [`schemas.py`](schemas.py) |
| **Tavily** | Fresh web facts for every level, so the narration cites real sources (Wikipedia, NASA, NIH, Britannica…) shown as clickable links | [`deepzoom.py` → `tavily()`, `search_query()`](deepzoom.py) |
| **Gradium** | Voice in and out: TTS narration and **speech-to-text with keyword boosting from the picture's own labels** | [`deepzoom.py` → `api_tts()`, `api_stt()`](deepzoom.py) |
| **Vonage Verify v2** | 2FA-style email OTP so teachers/professors get a **✔ Verified · &lt;University&gt;** badge on what they publish | [`verification.py` → `Vonage`](verification.py), [`deepzoom.py` → `api_educator_*`](deepzoom.py) |
| **Google Cloud** | Cloud Run + Firestore + Cloud Storage + Secret Manager for the public gallery | [`deploy/gcp.sh`](deploy/gcp.sh), [`storage_gcp.py`](storage_gcp.py) |

**Engineering at a glance:** Python server with **zero runtime dependencies** (stdlib only, Google Cloud SDK only in the
cloud image) · React 19 + TypeScript front end · **383 Python tests + 139 front-end tests** · no `eval` anywhere: model
output is data, checked by a whitelisted expression validator that is identical on server and browser · keys never reach
the browser.

🎓 **No time to type? Open a [ready-made wonderflow from a verified educator](#-ready-made-wonderflows-from-verified-educators)**
(one click, nothing to generate).

▶ **Demo walkthrough video:** [`web/src/assets/how-to.mp4`](web/src/assets/how-to.mp4) (the same one-minute screen
recording the app shows on first visit).

---

## 🎓 Ready-made wonderflows from verified educators

These study flows were made in wonderflow and published by educators who verified their university address with
**Vonage**. They live in the public gallery at **[/verified](https://wonderflow-tpru7igijq-ey.a.run.app/verified)**.
Click a picture to open the flow: every level with its picture and narration loads at once, nothing is generated or
spent. The two physics flows carry their **simulation inside**: press **⚡ Bring it to life** and it starts instantly. Every picture below is the original
**F13 Espresso SVG**, served live from our Cloud Run service. What is inside each flow is listed under the table.

<table>
  <tr>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/abfc8678u5"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/e0a120a558c859bbbcc5eb7e2e9c6f9c44950756d4e8f90ba38b7b6dfec86719" height="170" alt="A simple pendulum"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/abfc8678u5"><b>A simple pendulum</b></a><br>
      <sub>Physics · Moderate · 1 level</sub><br>
      <sub>✔ Verified · hof-university.de</sub><br>
      <sub>⚡ Live simulation included</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/92gulfi08t"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/7c21fadfd53d2455a5b7422a8feedfa7bf2b89d437d55d17d0861bead0eba2d4" height="170" alt="Earth and satellite"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/92gulfi08t"><b>Earth and satellite</b></a><br>
      <sub>Physics · Moderate · 1 level</sub><br>
      <sub>✔ Verified · stud.satbayev.university</sub><br>
      <sub>⚡ Live orbit simulation included</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/fagt48bcib"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/2ad58cb741783aec896e33fe926fdf4ac66aeb1e6c3850427a310424450d905a" height="170" alt="A black hole"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/fagt48bcib"><b>A black hole</b></a><br>
      <sub>Physics · Deep research · 8 levels</sub><br>
      <sub>✔ Verified · hof-university.de</sub><br>
      <sub>From the accretion disk to the photon ring</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/gcpyp7dx6j"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/4abca7d32ad28d80effe951a318d4a1d4aaf182476ae1920973cd618f038fac4" height="170" alt="How oil is processed"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/gcpyp7dx6j"><b>How oil is processed</b></a><br>
      <sub>Earth science · Deep research · 6 levels</sub><br>
      <sub>✔ Verified · hof-university.de</sub><br>
      <sub>Fractional distillation, column to products</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/grwg96yqi5"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/97e1f24456e092f4dd5eebcd37bd08aa3cde7f804ecbe7780a897702590db975" height="170" alt="Who was Napoleon Bonaparte"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/grwg96yqi5"><b>Who was Napoleon Bonaparte?</b></a><br>
      <sub>History · Moderate · 7 levels</sub><br>
      <sub>✔ Verified · hof-university.de</sub><br>
      <sub>Not only science: history works too</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/9uetxgtqs4"><img src="https://wonderflow-tpru7igijq-ey.a.run.app/api/pictures/be83350ad2204d858613ab84748549adb2c34959932b1f1a89be307d0bcfc6a8" height="170" alt="How to make tiramisu"></a><br>
      <a href="https://wonderflow-tpru7igijq-ey.a.run.app/w/9uetxgtqs4"><b>How to make tiramisu</b></a><br>
      <sub>Everyday · Moderate · 7 levels</sub><br>
      <sub>✔ Verified · hof-university.de</sub><br>
      <sub>Layer by layer, zoom into every ingredient</sub>
    </td>
  </tr>
</table>

### What is inside each flow

<details open>
<summary><b>⚡ A simple pendulum</b>: a ready-to-play simulation</summary>

> *"Watch how gravity pulls this pendulum back and forth in a steady rhythm. The time for one full swing depends on the
> length of the string and the strength of gravity, not on how heavy the bob is."*

| | |
|---|---|
| **Sliders** | String length (1 m) · Gravity (9.81 m/s²) · Bob mass (1 kg) · Damping (0.02 1/s) |
| **Presets** | Earth default · Moon gravity · Heavy bob · Short and damped |
| **Live** | plot of swing angle over time; readouts: angle, measured period, theoretical period |
| **Ask "what if…"** | *What happens to the period if you quadruple the string length?* · *Does a 0.1 kg → 5 kg bob change the period?* · *How does Moon gravity (1.62 m/s²) affect its rhythm?* |
| **Challenge** | With Earth gravity and no damping, tune the string length to a 2.00 s period (± 0.05 s). The engine checks it. |

</details>

<details open>
<summary><b>⚡ Earth and satellite</b>: a live gravitational orbit</summary>

> *"Watch how gravity keeps the Moon circling the Earth. Newton's law of universal gravitation says both bodies pull on
> each other with a force that grows weaker with distance."*

| | |
|---|---|
| **Sliders** | Earth mass (5.97 × 10²⁴ kg) · Initial Moon speed (1022 m/s) · Initial distance (384 400 km) · Simulation speed |
| **Presets** | Circular orbit · Elliptical orbit · Escape trajectory · Impact course |
| **Live** | plot of orbital distance and speed; readouts: distance, speed, gravitational force |
| **Ask "what if…"** | *What happens to the orbit if you double Earth's mass?* · *How fast must the Moon move to escape Earth's gravity?* |
| **Challenge** | Make a closed elliptical orbit with eccentricity 0.3–0.6, without crashing or escaping. |

</details>

<details>
<summary><b>A black hole</b>: 8 levels, from the photon ring out to the Milky Way and into the Sun</summary>

> *"You are looking at one of the most extreme objects in the universe… Not even light can escape once it crosses the
> event horizon. Yet black holes are not completely dark from the outside."*

```
A Spiral Galaxy                          ← "bigger picture" from the start level
├── A Black Hole                         ← start
│   ├── Black Hole Sizes                    (Gaia BH1, Cygnus X-1, Sagittarius A*, M87*, TON 618)
│   │   └── Logarithmic Solar Mass Scale
│   └── The Black Hole Shadow               (photon sphere, gravitational lensing, ISCO)
└── The Orion Arm
    └── Structure of the Sun
        └── The Solar Chromosphere
```

</details>

<details>
<summary><b>How oil is processed</b>: 6 levels, from a whole refinery down to diesel molecules</summary>

> *"Crude oil looks like thick, dark mud when it comes from the ground. Yet inside it hides a giant mix of different
> hydrocarbon molecules."*

```
A Complete Oil Refinery
├── Crude Oil Refining                   ← start: the fractionating column
│   ├── Diesel Hydrotreating                (hydrogen, catalytic reactor, separator)
│   │   └── Diesel Hydrocarbon Chains       (alkanes, cycloalkanes, aromatic rings)
│   └── How Petrol Is Made                  (naphtha, reforming, cracking, blending)
└── The Crude Oil Furnace
```

</details>

<details>
<summary><b>Who was Napoleon Bonaparte?</b>: 7 levels of history, from the Revolution to the Madrid uprising</summary>

> *"Meet Napoleon Bonaparte, a brilliant French general who crowned himself emperor in 1804."*

```
The French Revolution
├── Napoleon Bonaparte                   ← start (bicorne hat, epaulettes, Legion of Honour)
│   └── Napoleon's European Empire
│       └── The Peninsular War in Spain
│           └── The Madrid Uprising of 1808
└── Execution of Louis XVI
    └── The Guillotine Mechanism
```

</details>

<details>
<summary><b>How to make tiramisu</b>: 7 levels, from an Italian meal down to the crumb of a ladyfinger</summary>

> *"Tiramisu is a famous Italian dessert made without baking a single thing. Its name means 'pick me up' in Italian,
> thanks to the strong espresso."*

```
Traditional Italian Meal
├── Layers of Classic Tiramisu           ← start
│   ├── Making Mascarpone Cream
│   │   └── Dusting with Cocoa Powder
│   └── Coffee-Soaked Ladyfinger Biscuit    (sugar crust, porous crumb, dry core)
└── The Italian Antipasto Platter
    └── The Culinary Lemon Wedge
```

</details>

Any visitor can **fork** a flow and keep exploring from any level. Educators publish their own flows from the top bar
after verifying with Vonage (see [Example 3](#example-3-a-professor-publishes-a-verified-study-flow-vonage)).

---

## 🎬 See it in action

<p align="center">
  <img src="web/src/assets/how-to-poster.jpg" alt="A pendulum diagram by Espresso running as a live simulation" width="100%">
  <br><sub>An Espresso pendulum diagram running as a live simulation. The learner set gravity to 1.62 m/s² (the Moon), the
  live plot and the measured period update, and a built-in challenge checks the result.</sub>
</p>

### Example 1: Explore by zooming (Espresso + Gemini + Tavily + Gradium)

```
You type:   the human heart
```

1. **Gemini** reads your words and picks a mode: *explore* (what something **is**) or *experiment* (watch something **happen**).
2. **Tavily** searches the web for "the human heart", preferring Wikipedia, NIH, Britannica, Khan Academy, OpenStax…
3. **Gemini** plans the level from those facts: title, a narration (30–110 words depending on the depth switch), the
   exact picture prompt, the labels you can zoom into, and which sources it used.
4. **Espresso** draws a labelled vector diagram (library diagrams arrive in 2–3 s).
5. **Gemini (vision)** looks at the rendered PNG and grades it. A wrong picture is replaced automatically.
6. **Gradium** reads the narration aloud; subtitles run under the picture; the sources show up as links in the chat.

```
You click:  "Left ventricle"      → a new level: the left ventricle, with its own picture, narration and sources
You say:    "why is its wall thicker?"   (microphone → Gradium STT, "ventricle" boosted from the labels on screen)
            → a new picture that answers the question
You type:   zoom out              → back up the tree;  the Journey tab shows the whole exploration as a map
```

### Example 2: Bring a picture to life (Espresso SVG → Gemini model → 60 fps simulation)

```
You type:   experiment: a simple pendulum
You press:  ⚡ Bring it to life
```

Gemini first **proposes** a plan, and the learner approves it on a card before anything is built:

```
OBJECTS     Support and pivot · String · Pendulum bob · Equilibrium position · Arc of the swing
PROCESSES   Gravity-driven swing with linear damping (dynamics) · Measure period at zero-crossings (event)
CONTROLS    String length (m) · Gravity (m/s²) · Bob mass (kg) · Damping (1/s)
LEFT OUT    Coupled oscillators, Coriolis precession, elastic stretch       [Build it]
```

Gemini then **compiles** the approved plan into a declarative model (an *ExplainerSpec*: data, not code). A trimmed
excerpt of [`docs/explainer-spec/examples/pendulum.json`](docs/explainer-spec/examples/pendulum.json):

```json
{
  "meta": { "topic": "Simple pendulum", "title": "What sets a pendulum's beat", "domain": "physics" },
  "learning_goals": ["The period depends on length and gravity, not on mass"],
  "objects":    [{ "id": "bob", "label": "Bob", "kind": "body", "part": "bob" }],
  "quantities": [
    { "id": "theta", "label": "Angle",         "unit": "rad",  "role": "state", "init": 0.349 },
    { "id": "g",     "label": "Gravity",       "unit": "m/s²", "role": "param", "value": 9.81, "min": 1, "max": 25 },
    { "id": "len",   "label": "String length", "unit": "m",    "role": "param", "value": 1,    "min": 0.3, "max": 3 }
  ]
}
```

The server validates it, compiles it to a *SimSpec* (ODEs, events, bindings to SVG parts) and the browser integrates it
with RK4. The Espresso part `<g data-part="bob">` now swings. Then:

```
You drag:   the bob to 40° and let go          → it swings; "Angle vs Time" plots live; period = 2.01 s
You ask:    "what if we were on the Moon?"
Gemini:     sets g = 1.62 m/s² and explains: "The period grows to ~4.9 s, because T ≈ 2π√(L/g)…"
Challenge:  "Build a seconds pendulum on Earth by tuning the string length"   ✓ solved in 3.6 s
```

### Example 3: A professor publishes a verified study flow (Vonage)

```
Click:      Verify as educator → enters  professor@tu-berlin.de
Vonage:     emails a 6-digit code (Verify v2, email channel)
Enter:      the code → ✔ Verified · Technische Universität Berlin
Publish:    the exploration goes to the public gallery with the badge (institution only, never the person's name)
```

Free-mail and disposable inboxes are refused; codes are rate-limited per mailbox, IP, domain and day; five wrong codes
end a request.

<p align="center">
  <img src="web/src/assets/intro-fields.webp" alt="Education and research" width="100%">
</p>

---

## 🧩 Partner technologies: where and how

### F13 Espresso (our track): vector graphics as a simulation substrate

- **Call:** `POST {ESPRESSO_API_URL}` (OpenAI-compatible chat completions, `model: "espresso"`, `labels: true`).
  See `espresso()` in [`deepzoom.py`](deepzoom.py).
- **Two requests in parallel per level:** the planned, specific prompt *and* a plain `"a labelled diagram of <subject>"`.
  Espresso answers the plain one from its library of exact textbook diagrams in seconds; **a library diagram always
  wins**, so the picture is both fast and correct (`api_draw()`).
- **Parts become physics:** library diagrams come with named groups (`<g data-part="bob">`). The browser indexes them
  (`web/src/live/indexParts.ts`) into geometry in SVG units, and the simulation binds model quantities to them:
  `translateX/Y`, `rotate`, `scale`, `opacity`, `fill`, `dashFlow`, and particles that flow along a path.
- **Called once per scene.** All motion is client-side at 60 fps. Every SVG is sanitized on the server
  ([`svgsafe.py`](svgsafe.py)) and again in the browser before it is shown.
- `espresso_studio.py` (a prompt playground with history) and `whale_bench.py` (latency + label-structure benchmark) are
  the tools we built to learn how Espresso behaves.

### Google DeepMind Gemini: the brain in the live core path

**Model:** `gemini-4-neon` (default, `GEMINI_MODEL`), with an optional spare `GEMINI_FALLBACK_MODEL` that takes over
automatically when the main one is overloaded (`ModelHealth`, `gemini_models()`). Called over the REST API
`generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`.

Every product decision in wonderflow goes through Gemini. There are **10 distinct Gemini tasks**, all with structured
JSON output (`responseJsonSchema`, the schemas live in [`schemas.py`](schemas.py)):

| Endpoint | Gemini task | Input | Thinking |
|---|---|---|---|
| `/api/intent` | Explore or experiment? Reads the learner's first words | text | low |
| `/api/level` | Plan a level: title, narration, picture prompt, zoom targets, cited sources | text + **Tavily facts** | low |
| `/api/options` | Three "zoom in" directions or two "bigger picture" directions | text | low |
| `/api/verify` | **Fact-check the rendered picture**: ok / minor / major, score 0–10, a better prompt | **image (PNG)** + text | default |
| `/api/experiments` | Three experiment ideas that fit the current level | text | low |
| `/api/experiment` | Design an experiment setup + picture prompt | text | low |
| `/api/explainer/propose` | Propose the model skeleton: objects, processes, controls | parts list + text | low |
| `/api/explainer/compile` | Compile the approved skeleton into an ExplainerSpec | **image (PNG)** + SVG part geometry | low |
| `/api/whatif` | Change the running model: patch params/equations + explain what you now see | current model + values | low |
| `/api/simulate` | One-step picture → SimSpec (classic page) | **image (PNG)** + parts | low |

How we make a probabilistic model safe to run as a simulation:

- **Repair turn, not retry.** When the validator rejects an answer, Gemini sees its own answer as the previous turn plus
  the exact validator errors, and fixes it (`gemini(..., repair=(prev, errors))`). One repair round, then fail loudly.
- **Locked plan.** The compiled model must contain every object, process and control the learner approved and *nothing
  else*; what they left out is checked as whole words across labels, narration, goals, presets, plot titles.
- **Signs come from the picture, not from the model.** Gemini only states the on-screen direction a part moves when its
  quantity grows; the engine derives the sign from Espresso's reference pose. This kills y-down / clockwise bugs.
- **Graceful model handling:** a shared upstream queue with pacing (`GEMINI_LIMIT`), `Retry-After` honouring, automatic
  fallback when a model refuses a schema or a thinking level.

### Tavily: facts with sources

- `tavily()` in [`deepzoom.py`](deepzoom.py): `POST https://api.tavily.com/search` with `search_depth: basic`,
  `max_results: 5`, `chunks_per_source: 2`, and `include_domains_mode: "prefer"` over a list of ~27 trusted science
  sources (Wikipedia, Britannica, NASA, NIH, Khan Academy, OpenStax, LibreTexts, ESA, CERN…). *Prefer*, not *force*, so
  unusual topics still find something.
- `search_query()` builds the query from context: the topic, the clicked part *anchored in its topic*, or the learner's
  own question.
- The facts are injected into Gemini's level prompt as numbered sources; Gemini must base numbers on them and return
  `"sources": [1, 3]`. Only the sources Gemini actually used are shown under the level as clickable links.
- Results are cached on disk; if Tavily is down, levels are still planned (never blocks the learner).

### Gradium: a tutor that listens and talks back

- **Text-to-speech** (`api_tts()`): every narration is spoken through `POST /api/speech/tts` (WAV, configurable
  `GRADIUM_VOICE_ID`) and shown as synced subtitles in the player.
- **Speech-to-text** (`api_stt()`): the 🎤 button records one question, stops by itself when you pause, and sends WAV to
  `POST /api/speech/asr`. **The labels of the picture currently on screen are sent as boosted keywords** (`boost: 3`), so
  "left ventricle", "mitochondrion" or "pendulum bob" come back spelled right.
- The voice drives everything: ask a question, say "zoom in", or say *"what if the spring were twice as stiff?"* in LIVE
  mode. Without a key the browser's built-in voice is used.

### Vonage: verified educators (Lock It Down with 2FA)

Implemented in [`verification.py`](verification.py) over **Vonage Verify v2** (`https://api.nexmo.com/v2/verify`, email
channel, Basic auth). It matches the four parts of the 2FA challenge:

```mermaid
sequenceDiagram
    autonumber
    participant T as Teacher (browser)
    participant S as wonderflow server
    participant V as Vonage Verify v2
    T->>S: Trigger: Verify as educator + work email (POST /api/educator/start)
    S->>S: Check the address (university or work domain, no free or disposable mail) and rate limits
    S->>V: POST /v2/verify (brand, 6-digit code, email channel)
    V-->>T: Delivery: 6-digit code by email
    T->>S: Verification: code  (POST /api/educator/check)
    S->>V: POST /v2/verify/request_id (code)
    V-->>S: 200 ok · 400 wrong · 410 expired
    S-->>T: Result: ✔ Verified · institution name + opaque token (server stores only its hash)
```

- **Trigger:** "Verify as educator" before publishing a study flow.
- **Delivery:** OTP by email via Vonage Verify v2.
- **Verification:** server-side check, bound to the email on the server; 5 wrong codes kill the request.
- **Result:** access granted (badge on every published flow, institution name from the open
  [Hipo university list](https://github.com/Hipo/university-domains-list)) or denied.
- **Abuse limits:** 3 codes per mailbox/hour (`+tags` count as the same mailbox), 5 per IP, 20 per domain, 200 per day;
  disposable inboxes refused ([`data/disposable_domains.txt`](data/disposable_domains.txt)); a revoked address stays revoked.

---

## 🏗 Architecture

```mermaid
flowchart LR
    U(["Learner / Teacher<br/>text · voice · drag"]) --> FE

    subgraph FE["Browser: React 19 + TypeScript"]
        ST["Stage: zoomable SVG"]
        LV["LIVE engine<br/>RK4 · bindings · plots · drag"]
        NR["Narrator<br/>voice + subtitles"]
    end

    FE -->|"/api/*  (JSON, keys stay on the server)"| SV

    subgraph SV["Python server (stdlib only): deepzoom.py"]
        LVL["/api/level"]
        DRW["/api/draw"]
        VER["/api/verify"]
        EXP["/api/explainer/propose · compile"]
        WI["/api/whatif"]
        VOX["/api/tts · /api/stt"]
        EDU["/api/educator/*"]
        VAL{{"validators<br/>exprcheck · explainer · svgsafe"}}
    end

    LVL --> TAV[("Tavily<br/>web facts")]
    LVL --> GEM[("Gemini 4 Neon")]
    VER --> GEM
    EXP --> GEM
    WI --> GEM
    DRW --> ESP[("F13 Espresso<br/>vector SVG")]
    VOX --> GRA[("Gradium<br/>TTS + STT")]
    EDU --> VON[("Vonage<br/>Verify v2")]
    EXP --> VAL
    WI --> VAL
    DRW --> VAL

    SV --> GCP[("Google Cloud<br/>Cloud Run · Firestore · GCS")]
```

### From a static picture to a simulation

```
Espresso SVG (drawn once)
   │ browser: index the named parts  (<g data-part="bob">, shape comments) → geometry in SVG units
   ▼
POST /api/explainer/propose {parts, depth}  →  Gemini  →  skeleton  →  proposal card (learner trims, Build it)
   ▼
POST /api/explainer/compile {skeleton, parts, viewBox, PNG}  →  Gemini  →  ExplainerSpec
   │ server: validate_explainer → compile_to_simspec → validate_spec   (one repair round with the errors)
   ▼
browser: RK4 integrator → bindings move/rotate/scale/recolour the SVG parts → particles, plots, arrows, trails
```

- A **SimSpec** is data, not code: state variables, parameters, ODEs, instant events (bounces, stops), and bindings
  from the model to the picture's parts. The full format is documented in
  [`docs/explainer-spec/`](docs/explainer-spec/) (JSON Schema + worked examples: pendulum, photosynthesis, cellular respiration).
- Expressions are parsed by a small **whitelisted evaluator**, identical on the server (validation, [`exprcheck.py`](exprcheck.py))
  and in the browser (execution, [`web/src/live/expr.ts`](web/src/live/expr.ts)). There is **no `eval` / `new Function`**
  anywhere. A shared corpus ([`tests/fixtures/expr_corpus.json`](tests/fixtures/expr_corpus.json)) is run by both test
  suites, so the server can never accept something the browser would reject.
- Dragging is generic: the pointer pulls on whichever state variable (or parameter) moves the grabbed part.
- Parts that ride on other parts are **attached** (`rigid` or `pin`), so the weights on a see-saw stay connected at every angle.
- Events (bounces, stops, counters) fire when their `when` becomes true; challenges are checked by the engine.

### Pictures you can trust

Espresso answers either from its library of exact textbook diagrams (seconds, correct) or with a freshly generated
illustration (slower, sometimes wrong). wonderflow plays to that:

- the planner asks for short, plain, textbook-style pictures, and every request is sent together with a plain
  "labelled diagram of &lt;subject&gt;"; a library diagram always wins and is on screen in 2–3 seconds;
- Gemini fact-checks every generated picture and grades it; a useless one is replaced automatically by a simpler
  request (up to two tries) and the best-scoring picture stays. The chat says so: *"Espresso's first picture was wrong,
  so I replaced it with a simpler one."*

---

## ✨ Feature list

- **Explore:** click any label to zoom in, `zoom in` for 3 directions, `zoom out`, *bigger picture*, or ask anything; every answer is a new picture.
- **Journey map:** the whole exploration as a tree; click a node to jump back.
- **Depth switch:** *Basic / Moderate / Deep research* sets how many labels, how long the narration, how rich the model.
- **⚡ LIVE mode:** drag parts, sliders with units, presets, live time-series and phase plots, readouts (period, energy, force), force arrows, trails, particles.
- **"What if…"** by text or voice changes the running experiment and explains the result; a change that needs new parts offers **↻ Rebuild model**.
- **🧪 Experiments designed by AI:** `experiment: a cannonball fired from a cliff`, or three ideas that fit the current level.
- **Challenges** checked automatically by the engine.
- **Chat history** in a sidebar: every topic and experiment is a chat, saved in the browser (IndexedDB).
- **Publish & gallery:** publish a study flow (pictures stored once by SHA-256), browse the verified gallery, fork others' flows.
- **Educator verification** with Vonage.
- **First-visit story:** a short intro with the product video. Works on phones (picture and chat stack, LIVE gets most of the screen).

---

## 🚀 Run it

**Fastest:** open the hosted version, **https://wonderflow-tpru7igijq-ey.a.run.app**.

To run it locally you need only **Python 3** (no packages). The built React app is served by the same server.

```bash
git clone https://github.com/alboom4ick/horsemen-of-CA.git
cd horsemen-of-CA
```

```bash
cd web && npm install && npm run build && cd ..
```

```bash
python3 deepzoom.py
```

Open http://localhost:8020. Keys come from the environment, a `.env` file next to the script, or are asked in the terminal:

```ini
ESPRESSO_API_KEY=...     # F13 Espresso (required)
GEMINI_API_KEY=...       # Google Gemini (required)
TAVILY_API_KEY=...       # optional: web facts + sources for every level
GRADIUM_API_KEY=...      # optional: Gradium voice + speech recognition (else the browser's)
VONAGE_API_KEY=...       # optional: educator verification
VONAGE_API_SECRET=...
VONAGE_BRAND=wonderflow
```

<details>
<summary><b>All configuration options</b></summary>

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_MODEL` | `gemini-4-neon` | Main Gemini model |
| `GEMINI_FALLBACK_MODEL` | – | Spare model used automatically when the main one is overloaded |
| `GEMINI_LEVEL_THINKING` | `low` | Thinking level for level planning (~10 s instead of 20–40 s); empty = model default |
| `GEMINI_LIVE_THINKING` | `low` | Thinking level for the interactive LIVE requests |
| `DEEPZOOM_VOICE` | – | `browser` keeps the browser's voice even with a Gradium key |
| `GRADIUM_VOICE_ID` | built-in voice | Gradium TTS voice |
| `VONAGE_CODE_LENGTH` | `6` | OTP length |
| `VERIFY_MAX_PER_HOUR` / `_PER_IP` / `_PER_DOMAIN` / `_PER_DAY` | 3 / 5 / 20 / 200 | Vonage code limits |
| `PORT` | `8020` | Server port |
| `DEEPZOOM_NO_BROWSER` | – | `1` = do not open a browser tab on start |

</details>

For front-end development with hot reload: `cd web && npm run dev` (http://localhost:5173, with `deepzoom.py` running).
The original single-page UI is still at `/classic`.

### Tests

```bash
python3 -m unittest discover -s tests -t . -v
```

```bash
cd web && npm test
```

```bash
python3 tests/live_smoke.py
```

- **Server (383 tests, no network):** HTTP layer and guards, every validator, the explainer compiler, what-if honesty,
  Vonage verification and rate limits, storage contract (local and GCP), deploy script, upstream pacing.
- **Front end (139 tests):** controller routing, RK4 engine, expression evaluator, particles, narrator, SVG sanitizer, publishing.
- **Live smoke** (needs `GEMINI_API_KEY`, real calls): proposes and compiles 3 topics at Basic and Deep, runs every
  compiled model for 30 s and fails on non-finite values.

### Deploy (Google Cloud)

Cloud Run + Firestore + Cloud Storage + Secret Manager. [`deploy/gcp.sh`](deploy/gcp.sh) is idempotent: it enables the
APIs, creates the bucket, the Artifact Registry repo and the secrets (from `.env`, never printed), the Firestore indexes,
builds the image and deploys.

```bash
PRINT_ONLY=1 deploy/gcp.sh
```

```bash
deploy/gcp.sh
```

`UPDATE_SECRETS=1 deploy/gcp.sh` rotates keys. Overrides: `PROJECT`, `REGION` (europe-west3), `SERVICE` (wonderflow),
`BUCKET`, `REPO`, `RUN_SA`, `VONAGE_BRAND`, `ALLOWED_HOSTS_EXTRA`, `TAG`, `DEEPZOOM_VOICE` (default `gradium`;
`browser` for the browser's voice). Gradium and Tavily keys go to Secret Manager as `gradium-api-key` and `tavily-api-key`.

---

## 📡 API reference

All endpoints are `POST` with `Content-Type: application/json` unless noted. The server only answers requests whose
`Host` and `Origin` are allowed, with size limits and a per-client rate limit.

| Endpoint | Body (main fields) | Returns | Partner |
|---|---|---|---|
| `GET /api/config` | – | which voices / facts / model are active | – |
| `/api/intent` | `{text}` | `{kind: explore\|experiment, idea}` | Gemini |
| `/api/level` | `{topic, path, action, depth, context, lens}` | `{title, narration, picture_prompt, zoom_targets, directions, sources}` | Tavily + Gemini |
| `/api/options` | `{topic, path, mode?}` | `{options: [{title, …}]}` | Gemini |
| `/api/draw` | `{prompt, title, subject, kind}` | `{svg, engine: library\|generated, seconds, prompt_used}` | Espresso |
| `/api/verify` | `{png, topic, title, prompt, narration}` | `{ok, severity, issues, score, better_prompt}` | Gemini (vision) |
| `/api/experiments` | `{topic, path}` | three experiment ideas | Gemini |
| `/api/experiment` | `{topic, path, idea}` | an experiment level | Gemini |
| `/api/explainer/propose` | `{parts, depth, …}` | skeleton for the proposal card | Gemini |
| `/api/explainer/compile` | `{skeleton, parts, viewBox, png}` | validated, compiled SimSpec | Gemini (vision) |
| `/api/whatif` | `{spec, question, values, parts, locked}` | patched SimSpec + explanation | Gemini |
| `/api/simulate` | `{png, parts, viewBox, …}` | SimSpec (classic page) | Gemini (vision) |
| `/api/tts` | `{text}` | `audio/wav` | Gradium |
| `/api/stt` | raw `audio/wav`, labels as keywords | `{text}` | Gradium |
| `/api/educator/start` | `{email}` | `{request, kind, institution}` | Vonage |
| `/api/educator/check` | `{request, code}` | `{status, institution, token}` | Vonage |
| `/api/educator/me` | `{token}` | `{status, institution}` | – |
| `GET /api/flows`, `GET /api/flows/{id}` | – | gallery page / one published flow | Google Cloud |
| `/api/flows/publish`, `/api/flows/unpublish` | `{flow, meta, educator_token?, forked_from?}` | `{id, …}` | Google Cloud |
| `GET /api/pictures/{sha}` | – | `image/svg+xml` | Google Cloud |

---

## 🔐 Security & reliability

- **Keys never reach the browser** and are scrubbed from error messages. Secrets in the cloud live in Secret Manager.
- **Host/Origin guard + JSON-only POSTs**, so other web pages cannot spend your keys through `localhost`.
- **SVG sanitized twice** (server [`svgsafe.py`](svgsafe.py) + browser `sanitize.ts`), Content-Security-Policy on the React page.
- **No code execution from model output:** formulas go through a whitelisted parser on both sides.
- **Upstream resilience:** one shared, paced queue per provider, `Retry-After`, Gemini fallback model, disk caches
  (a rehearsed demo path costs no credits), every external failure degrades gracefully (no Tavily → model-only facts;
  no Gradium → browser voice).
- **Educator data:** emails only on the server (git-ignored / Firestore), the browser holds an opaque token, the server
  stores its hash; published flows show the institution only.

---

## 🛠 Tools & frameworks used

| Layer | Tools |
|---|---|
| AI & APIs | F13 Espresso, Google Gemini (`gemini-4-neon`), Tavily Search API, Gradium TTS/ASR, Vonage Verify v2 |
| Server | Python 3 standard library (`http.server`, `urllib`, `threading`); `google-cloud-firestore`, `google-cloud-storage` in the cloud image only |
| Front end | React 19, TypeScript 5.9, Vite 7, zustand 5, Vitest; IndexedDB for chat history |
| Cloud | Cloud Run, Firestore, Cloud Storage, Secret Manager, Artifact Registry, Cloud Build (Dockerfile) |
| Data | [Hipo university-domains-list](https://github.com/Hipo/university-domains-list) (MIT), [disposable-email-domains](https://github.com/disposable-email-domains/disposable-email-domains) (CC0) |

---

## 🗂 Repository map

| Path | What |
|---|---|
| [`deepzoom.py`](deepzoom.py) | The server: HTTP, all partner integrations, prompts, SimSpec validation, what-if |
| [`explainer.py`](explainer.py) | ExplainerSpec validation and compile-to-SimSpec, depth limits, propose/compile prompts |
| [`schemas.py`](schemas.py) | JSON schemas Gemini answers in |
| [`exprcheck.py`](exprcheck.py) | Whitelisted expression checker (mirror of `web/src/live/expr.ts`) |
| [`verification.py`](verification.py) | Vonage Verify v2 client, email classification, admin CLI |
| [`flows.py`](flows.py), [`storage.py`](storage.py), [`storage_gcp.py`](storage_gcp.py) | Publish / gallery / fork; local and GCP storage behind one contract |
| [`svgsafe.py`](svgsafe.py) | SVG sanitizer |
| `web/src/components/` | React UI: `TopBar`, `Stage`, `StartScreen`, `Player`, `Journey`, `Chat`, `LivePanel`, `ProposalCard`, `Educator`, `Gallery`… |
| `web/src/app/controller.ts` | Journey logic: new level, navigate, zoom, picture checks, chat routing |
| `web/src/engine/` | Imperative engines on the SVG: stage, parts ↔ labels, narrator |
| `web/src/live/` | LIVE simulation: expression parser, part indexing, SimSpec model + RK4, frame/drag/plot engine |
| `docs/explainer-spec/` | The model format: JSON Schema, survey of prior art, worked examples |
| `tests/` | Python test suite + fixtures shared with the front end |
| `espresso_studio.py`, `whale_bench.py` | Espresso prompt playground and latency benchmark |

**Brand:** wonderflow is blue (`#0047FF`) and white. The brand font *Artific* is a personal-use demo licence and not in
the repo: put `Artific-Variable.ttf` into `fonts/`; without it the pages fall back to Inter.

---

<p align="center">Built in 24 hours at <b>Big Berlin Hack</b>, 28–29 November 2026, by team <b>Horsemen of CA</b>.</p>
