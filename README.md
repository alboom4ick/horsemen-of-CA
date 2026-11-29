# wonderflow

*Every textbook picture is frozen. We unfroze them.*

Explore any topic by zooming deeper, one picture at a time — and bring any picture to life as a running,
interactive simulation. Built at Big Berlin Hack (F13 track).

- **F13 Espresso** draws every level as labelled vector art (drawings, textbook diagrams, charts, maps).
- **Gemini** plans each level, writes the narration and an exact picture prompt, fact-checks every finished picture,
  and — in LIVE mode — turns the picture into a mathematical model and changes it when you ask "what if…".
- **Gradium** narrates (narration is shown as subtitles) and listens: the microphone button records one question,
  stops by itself when you pause, and Gradium speech recognition turns it into text, with the labels of the current
  picture boosted so part names come back right. Without `GRADIUM_API_KEY` the browser's built-in voice and speech
  recognition are used.

## First visit

On the first visit the app blurs and a story window explains wonderflow: what it is, who it is for, and a one-minute
screen recording of how to use it (three dots switch the slides; pictures advance on their own, holding one pauses it).
It opens again from **▶ What is wonderflow?** on the start screen. The pictures and the video live in `web/src/assets/`
(`intro-*.webp`, `how-to.mp4`).

## Explore

Click any label to zoom into it, type `zoom in` for the level's 3 directions, `zoom out` to go back, or ask a
question — every answer is a new picture. The **Journey** tab shows the whole exploration as a tree; click any node
to jump back.

## LIVE: the picture starts to move

Press **⚡ Bring it to life** on any level. The static Espresso diagram becomes a PhET-style simulation that runs on
the picture's own vector parts:

- **Grab things.** Drag the pendulum bob, pull the mass on the spring, push the block up the ramp, then let go.
- **Sliders** for the physical parameters (gravity, stiffness, damping, friction …) with units.
- **Live plots** (time series and phase portraits), live readouts (period, energy, force …), force arrows and trails.
- **Ask "what if…"** in the chat or by voice: *"what if we were on the Moon?"*, *"add air drag"*, *"make the spring
  twice as stiff"*. Gemini changes the running experiment and explains what you now see.
- **Challenges**: each experiment comes with a goal the engine checks automatically.

### Experiments designed by AI

Type `experiment: a cannonball fired from a cliff` (or pick one on the start screen, or press **🧪 experiments** for
three ideas that fit the current level). Gemini designs the setup, Espresso draws it, Gemini proposes a plan for the
model; press **Build it** on the plan and about 20–40 seconds later you are dragging it around.

### Depth and the explainer card

The **Basic / Moderate / Deep research** switch in the top bar sets how much detail the next level (picture labels,
narration) and the next explainer get. It never changes the picture on screen.

Pressing **Bring it to life** no longer builds blindly: Gemini first *proposes* a skeleton (what is in the picture,
which processes run, which controls you get). A **proposal card** shows it, you trim or leave things out, then
**approve** it with **Build it**; only then is the model *compiled* into a running simulation. The approved skeleton
is locked: the compiled model must contain every object, process and control you approved and nothing else, and
everything you left out stays out (checked as whole words in labels, narration, the title, goals, the challenge, what-if
chips, presets, plot titles and arrow labels). Pictures without separate vector
parts work too; the molecules are then drawn over the whole picture. A "what if…" that would need new parts of the
model says so instead of adding them: choose **↻ Rebuild model** and approve a new plan that includes them.

### How it works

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

`/api/simulate` (picture → SimSpec in one step, no plan) is still used by the classic page at `/classic`.

- A **SimSpec** is data, not code: state variables, parameters, ODEs, instant events (bounces, stops), and bindings
  from the model to the picture's parts (`translateX/Y`, `rotate`, `scale`, `opacity`, `fill`, `dashFlow`, flows of
  particles along a path).
- Expressions are parsed by a small whitelisted evaluator, identical on the server (validation) and in the browser
  (execution). There is **no `eval` / `new Function`** anywhere; model output can only name declared variables and a
  fixed list of math functions. An invalid explainer is sent back to Gemini once with the validator's errors.
- The pose Espresso drew is the reference pose, and Gemini only states the on-screen direction in which a part moves
  when its quantity grows; the engine derives the sign. That keeps y-down / clockwise mistakes out of the picture.
- Dragging is generic: the pointer pulls on whichever state variable (or parameter) moves the grabbed part.
- Espresso is called **once per scene**; all motion is client-side at 60 fps. SVGs and explainers are cached on disk;
  a cached explainer is compiled again on every read, so compiler fixes reach old caches.
- Events (bounces, stops, counters) apply their `set` at every step while `when` is true, and speak only when `when`
  becomes true; to time something once per swing the model uses a state flag (see the compile prompt).
- Parts that ride on other parts are **attached** (`rigid` or `pin`): the motion is bound once, on the carrier, and
  the weights on a see-saw or the arrows on a beam stay connected at every angle.

### Pictures you can trust

Espresso answers either from its library of exact textbook diagrams (seconds, correct) or with a freshly generated
illustration (slower, sometimes wrong). wonderflow plays to that:

- the planner asks for short, plain, textbook-style pictures, and every request is sent together with a plain
  "labelled diagram of <subject>"; a library diagram always wins and is on screen in 2-3 seconds;
- Gemini fact-checks every picture and grades it; a useless one is replaced automatically by a simpler request (up to
  two tries) and the best-scoring picture stays.

### Facts with sources (Tavily)

With `TAVILY_API_KEY` set, every level starts with a Tavily web search (the topic, the clicked part in its topic, or the
learner's own question). Encyclopedias and science sites (Wikipedia, Britannica, NASA, NIH, Khan Academy, …) are
preferred, not forced, so unusual topics still find something. Gemini writes the narration from those facts and names
the ones it used; they appear under the level in the chat as clickable sources. Results are cached in
`deepzoom_cache/`, so a rehearsed demo path costs no credits. Without the key, or if Tavily fails, levels are planned
exactly as before.

## Run

Needs only Python 3 (no packages).

```bash
python3 deepzoom.py
```

Keys come from the environment, a `.env` file next to the script, or are asked in the terminal:

```
ESPRESSO_API_KEY=...
GEMINI_API_KEY=...
GRADIUM_API_KEY=...      # optional: Gradium voice + speech recognition (else the browser's)
TAVILY_API_KEY=...       # optional: web facts + sources for every level
```

Optional: `GEMINI_MODEL` (default `gemini-4-neon`), `GEMINI_LIVE_THINKING` (default `low`, the thinking level
for the interactive LIVE requests), `GEMINI_LEVEL_THINKING` (default `low`: a level is planned in ~10 s instead of
20–40 s; set it empty for the model default), `DEEPZOOM_VOICE` (`browser` keeps the browser's voice even with a Gradium key),
`GRADIUM_VOICE_ID`, `PORT` (default 8020), `DEEPZOOM_NO_BROWSER=1` (do not open
a browser tab on start).

### Tests

```bash
python3 -m unittest discover -s tests -t . -v     # server: HTTP layer, validators, compile, what-if, API (no network)
cd web && npm test                                # frontend: controller routing, engine, narrator, sanitizer, RK4
python3 tests/live_smoke.py                       # needs GEMINI_API_KEY; makes real API calls
```

`tests/live_smoke.py` proposes and compiles 3 topics at Basic and Deep (6 runs) against the real model and prints
process types, number of quantities, seconds and Gemini calls per compile (2 = a repair retry was needed).
It is not part of `discover`. It also runs every compiled model for 30 s and fails on non-finite values or negative
counts. `tests/fixtures/expr_corpus.json` is read by both the Python and the browser tests, so the server's expression
checker can never accept something the browser evaluator rejects.

Keys never reach the browser (and are scrubbed from error messages). The server only answers requests whose `Host` and
`Origin` are local and whose POST body is `application/json`, so other web pages cannot spend your keys through
`localhost`. `/api/*` has request size limits and a rate limit; Espresso SVG is sanitized on the server and again in the
browser before it is shown, and the React page is served with a Content-Security-Policy.

### Educator verification

Professors and experts click **Verify as educator**, enter their work or institutional email and type the code
Vonage Verify sends to it. Study flows they make then show `✔ Verified · <institution>` — the institution only,
never the person's name.

- Any work or institutional address is verified as soon as its code is confirmed. University domains (open
  [Hipo list](https://github.com/Hipo/university-domains-list), `data/university_domains.json`, subdomains included)
  show the university's name; other work domains show the domain. Free mail providers are refused.
- Keys in `.env`: `VONAGE_API_KEY`, `VONAGE_API_SECRET`, `VONAGE_BRAND`; optional `VONAGE_CODE_LENGTH` (6),
  `VONAGE_VERIFY_URL`. Code emails are limited in storage (all instances agree): `VERIFY_MAX_PER_HOUR` (3 per
  mailbox per hour, `+tags` count as the same mailbox), `VERIFY_MAX_PER_IP` (5 per client per hour),
  `VERIFY_MAX_PER_DOMAIN` (20 per domain per hour) and `VERIFY_MAX_PER_DAY` (200 for the whole server; then 503).
  Five wrong codes end a request. Disposable inboxes (`data/disposable_domains.txt`, CC0) are refused like free mail.
- An address revoked with `verification.py reject` stays revoked: a new code answers "This address can't be verified."
- Records live in `deepzoom_data/verifications.json` (git-ignored: it holds emails). The browser keeps only an opaque
  token; the server stores its hash and is the only judge of who is verified.
- No admin step is needed. Optional: `python3 verification.py reject <id>` revokes a badge; `approve <id> <name>` sets a nicer institution name.

## Frontend: React + TypeScript (`web/`)

**Brand.** wonderflow is blue (`#0047FF`) and white; the logo, wordmark and the liquid-glass start-screen background
live in `web/src/components/Brand.tsx`. The brand font is **Artific**: its licence is a personal-use demo, so it is
not in the repository. Put `Artific-Variable.ttf` into `fonts/` (git-ignored) and the server serves it at
`/fonts/Artific-Variable.ttf`; without it the pages fall back to Inter.

The interface lives in `web/` (Vite + React 19 + TypeScript + zustand). The Python server stays the API and keeps the
keys; it serves the built app at `/`. The original single-page UI is still at `/classic` (and at `/` if `web/dist`
is missing).

```bash
cd web
npm install          # once
npm run build        # builds web/dist, then restart python3 deepzoom.py and open http://localhost:8020
npm run dev          # while developing: http://localhost:5173 with hot reload (deepzoom.py must be running)
npm run typecheck
```

Where things are:

| Folder | What |
|---|---|
| `web/src/components/` | React UI: `TopBar`, `Stage`, `StartScreen`, `Player` (+ subtitles), `Journey` (node map), `Chat`, `LivePanel` |
| `web/src/app/controller.ts` | The journey logic: `go` (new level), `navigate`, zoom in/out, bigger picture, Gemini picture checks, chat routing |
| `web/src/engine/` | Imperative engines on the SVG: `stage.ts` (layers, zoom animations), `parts.ts` (label ↔ part), `narrator.ts` (voice, subtitles, player) |
| `web/src/live/` | LIVE simulation: `expr.ts` (safe formula parser), `indexParts.ts`, `model.ts` (SimSpec, RK4), `engine.ts` (frames, drag, plots), `liveController.ts` |
| `web/src/store/store.ts` | App state (nodes, chat messages, status, player, live) |
| `web/src/app/sessions.ts`, `web/src/lib/db.ts` | Chat history: every topic and experiment is a chat, saved in the browser (IndexedDB) |
| `web/src/lib/` | API client, types, helpers |
| `web/src/styles/` | CSS, carried over from the original page; `responsive.css` stacks picture and chat on phones and gives LIVE most of the screen |

To work in parallel without conflicts: one feature per short branch from `main`, `git pull` before you start.

## Deploy (GCP)

Cloud Run + Firestore + Cloud Storage. `deploy/gcp.sh` is idempotent: it enables the APIs, creates the bucket, the
Artifact Registry repo and the Secret Manager secrets (from `.env`, only when missing; values are never printed),
creates the Firestore indexes, builds the image (`Dockerfile`; `fonts/`, `.env`, caches and tests are not uploaded),
deploys, and sets `ALLOWED_HOSTS` to the service's host (the Host/Origin guard rejects other names).

```bash
gcloud auth login && gcloud config set project berlinhack26ber-4184
PRINT_ONLY=1 deploy/gcp.sh      # show the commands without running them
deploy/gcp.sh                   # deploy; prints the service URL
UPDATE_SECRETS=1 deploy/gcp.sh  # rotate keys: add a new version of each existing secret from .env, then deploy
```

Secrets that already exist are left alone unless `UPDATE_SECRETS=1`; then each gets a new version from the
environment or `.env` (values travel by pipe only, never printed, not even under `bash -x`) and the deploy picks it
up (`:latest`). `SECRET_PREFIX` is a test hook and is refused unless `PRINT_ONLY=1`.

Overrides (env): `PROJECT`, `REGION` (europe-west3), `SERVICE` (wonderflow), `BUCKET`, `REPO`, `RUN_SA` (the runtime
service account; default is the project's compute account), `VONAGE_BRAND`, `ALLOWED_HOSTS_EXTRA` (more host names,
comma-separated, e.g. a custom domain), `TAG` (image tag, default the git short sha). Gradium and Tavily are not
configured in the cloud (browser voice, model-only facts).

## Other tools

- `espresso_studio.py` — playground for Espresso requests with saved history.
- `whale_bench.py` — measures Espresso latency and SVG label structure.
