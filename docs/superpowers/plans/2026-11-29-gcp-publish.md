# Wonderflow on GCP — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Authors publish a wonderflow and share a link; learners open it read-only and can fork it; verified
educators' wonderflows appear in a public gallery; the app runs on Cloud Run with Firestore + Cloud Storage.

**Architecture:** A storage layer (`storage.py`) with a local file backend (default, stdlib) and a GCP backend
(Firestore + Cloud Storage), chosen by `STORAGE`. Educator verification moves onto it. New `/api/flows*` and
`/api/pictures/*` endpoints with server-side SVG sanitizing. Web: publish dialog, shared view + fork, verified gallery.
Deploy: Dockerfile + `deploy/gcp.sh` (Cloud Build → Artifact Registry → Cloud Run, Secret Manager).

**Tech Stack:** Python 3 stdlib (server), `google-cloud-firestore` + `google-cloud-storage` (container only), React 19
+ TypeScript + Vite + vitest (web), gcloud CLI.

**Spec:** `docs/superpowers/specs/2026-11-29-gcp-publish-design.md` (and `2026-11-29-educator-verification-design.md`).

## Global Constraints
- Local runs need no GCP and no packages: `STORAGE` defaults to `local`; `google.cloud` is imported only by the gcp backend.
- GCP project `berlinhack26ber-4184`, region `europe-west3`; Firestore `(default)` Native already exists there.
- Badge text = institution only. Forks never carry the badge. Only the server decides `verified`.
- Every SVG accepted on publish is sanitized; pictures are served as `image/svg+xml` with
  `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`.
- Limits: published wonderflow ≤ 60 levels, ≤ 8 MB total pictures, each picture ≤ 1.5 MB, title ≤ 80 chars;
  publish ≤ 20 per client per hour.
- Subjects: `biology, chemistry, physics, earth, maths, other`.
- Ids: wonderflow id = 10 chars `[a-z0-9]`; publisher key = `secrets.token_urlsafe(32)`, stored as sha256 hash.
- Python tests: `python3 -m unittest discover -s tests -t . -v`; GCP integration tests run only with
  `RUN_GCP_TESTS=1` and use collection/object prefix `test_<random>_` and clean up. Web: `cd web && npm test`.
- Never commit `.env`, `deepzoom_data/`, `fonts/`; never print secrets.

## Review Focus
1. **Malicious SVG in a published flow** (script, onload, foreignObject, `javascript:` href, external `<use>`, DOCTYPE
   entities): must be removed/refused before storage and before any learner renders it. Pinned in Task 2.
2. **Updating someone else's wonderflow** with a guessed id: must require the matching publisher key. Pinned in Task 2.
3. **Badge spoofing:** a publish request claiming `verified`/`institution` in its body must be ignored; only
   `educator_token` → server lookup counts. Pinned in Task 2.
4. **Two Cloud Run instances**: an educator code started on one instance and checked on another must still work
   (pending requests live in storage). Pinned in Task 1 (contract) and Task 3 (gcp backend).
5. **Old local data**: an existing `deepzoom_data/verifications.json` keeps working with the local backend
   (the user's own verified record). Pinned in Task 1.

---

### Task 1: Storage layer (local backend) + educator verification on it

**Files:** Create `storage.py`, `tests/test_storage_contract.py`. Modify `verification.py` (Store becomes a thin
wrapper or is replaced), `deepzoom.py` (educator handlers use storage; pending requests no longer in memory),
`tests/test_verification.py`, `tests/test_educator_api.py`.

**Interfaces (Produces):** `storage.get() -> Backend` (cached; `STORAGE=local|gcp`), and `Backend` with:
- verifiers: `save_verified(email, domain, institution, status) -> (public_record, token)`, `by_token(token)`,
  `pending()`, `set_status(id, status, institution=None)`, `allow_code(email, limit, now=None) -> bool` (same
  semantics as today's `verification.Store`).
- verify requests: `put_request(request_id, data: dict, ttl_s)`, `take_request(request_id) -> dict | None` (peek),
  `drop_request(request_id)`.
- flows: `create_flow(doc: dict) -> id`, `get_flow(id) -> dict | None`, `update_flow(id, doc)`, `delete_flow(id)`,
  `list_flows(verified=True, subject=None, depth=None, limit=24, cursor=None) -> (items, next_cursor)` newest first.
- pictures: `put_picture(sha, svg_bytes)` (idempotent), `get_picture(sha) -> bytes | None`.
Local backend: everything under `DATA_DIR` (default `deepzoom_data/`), reads existing `verifications.json` unchanged.

- [ ] Write contract tests as a mixin class run against the local backend (temp dir); include: token round-trip,
      re-verify rotates token, allow_code hourly window, request put/take/drop + expiry, flows CRUD + list filters +
      newest-first + cursor paging, picture idempotence, and loading a pre-existing `verifications.json`.
- [ ] RED, implement, GREEN; educator endpoints use `put_request/take_request/drop_request` (TTL 15 min) instead of
      the in-memory dict; existing educator tests still pass (adapt their fixture to a temp local backend).
- [ ] Full suite once; commit.

### Task 2: SVG sanitizer + flows/pictures endpoints + Cloud Run server tweaks

**Files:** Create `svgsafe.py`, `flows.py` (publish/get/unpublish/list logic), `tests/test_svgsafe.py`,
`tests/test_flows_api.py`. Modify `deepzoom.py` (routes; GET handling for `/api/flows/<id>`, `/api/flows`,
`/api/pictures/<sha>`; SPA fallback for `/w/<id>` and `/verified`; `HOST` env; `TRUST_PROXY=1` → first
`X-Forwarded-For` address for rate limiting).

**Interfaces:** `svgsafe.clean(svg: str) -> str` (raises `ValueError` if unparseable, has DOCTYPE/ENTITY, or > 1.5 MB).
Allowed: SVG presentation elements (svg g path rect circle ellipse line polyline polygon text tspan defs
linearGradient radialGradient stop clipPath mask pattern use symbol title desc marker image) with attributes not
starting with `on`; `href`/`xlink:href` only `#…` or `data:image/(png|jpeg|gif|webp);base64,…`; `style` and
attribute values with `javascript:`, `expression(`, `url(` to non-`#` targets removed. Element ids/classes kept
(the viewer relies on them for labels).
`flows.publish(req, client_ip) / get(id) / unpublish(req) / gallery(query)` per the design's API section.
Publish stores: `{meta: {title, subject, depth, levels, kind}, flow (nodes without svg, svg → "sha:<hash>"),
author: {verified, institution} from educator_token lookup only, forked_from?, publisher_key_hash, created,
updated, cover}`.

- [ ] Sanitizer tests: each attack in Review Focus 1 removed/refused; an Espresso SVG from `deepzoom_cache/` (copy
      one small file into `tests/fixtures/espresso_sample.svg`) keeps its labels, ids and geometry (compare element
      counts minus removed ones).
- [ ] Flow API tests (local backend in temp dir): publish → get round-trips pictures; republish with key keeps id;
      wrong key → 403; unpublish → 404 after; spoofed `author` ignored; verified author appears in gallery, others
      don't; subject/depth filters; size limits → 413; rate limit → 429; forked_from stored and returned.
- [ ] Server tests: `/w/abc123` and `/verified` serve index.html when web/dist exists; `TRUST_PROXY` uses the
      forwarded address only when set.
- [ ] Full suite; commit.

### Task 3: GCP backend (Firestore + Cloud Storage)

**Files:** Create `storage_gcp.py`, `requirements-cloud.txt` (`google-cloud-firestore`, `google-cloud-storage`),
`tests/test_storage_gcp.py` (runs the Task 1 contract mixin against the gcp backend when `RUN_GCP_TESTS=1`).

**Interfaces:** same `Backend`; env `GOOGLE_CLOUD_PROJECT`, `GCS_BUCKET`, optional `STORE_PREFIX` (tests). Firestore
collections `{prefix}wonderflows`, `{prefix}verifiers`, `{prefix}verify_requests`, `{prefix}code_counts`;
`allow_code` uses a transaction; gallery query `where verified == True` + optional `subject`/`depth` equality,
`order_by updated desc` (create the needed composite indexes from `deploy/gcp.sh`, and document them).
Pictures at `{prefix}pictures/<sha>.svg` in the bucket.

- [ ] Install the two packages into the repo's `.venv` (`.venv/bin/pip install -r requirements-cloud.txt`).
- [ ] Contract tests against real GCP: `RUN_GCP_TESTS=1 GCS_BUCKET=<bucket> .venv/bin/python -m unittest
      tests.test_storage_gcp -v` (the bucket is created in Task 6 step 1 — the controller provides its name).
- [ ] Without `RUN_GCP_TESTS` the file skips cleanly; full suite passes under plain `python3`.
- [ ] Commit.

### Task 4: Web — publish, shared view, fork

**Files:** Create `web/src/app/publish.ts` (pure helpers + API calls), `web/src/components/PublishDialog.tsx`,
`web/src/components/SharedBanner.tsx`, tests `web/src/app/publish.test.ts`. Modify `web/src/lib/api.ts`,
`web/src/lib/types.ts`, `web/src/app/sessions.ts` (SessionMeta gains `published?: {id, url, key}` and
`forkedFrom?: {id, title, institution?}`; SessionData gains `forkedFrom?`), `web/src/store/store.ts`
(`shared: null | {id, title, author, forkedFrom}` read-only mode flag), `web/src/App.tsx` (on load: path `/w/<id>` →
open shared view), `web/src/components/Chat.tsx` / `TopBar.tsx` (Publish button; hidden in shared view; composer
and zoom actions disabled in shared view).

- [ ] Shared view: loads `GET /api/flows/<id>`, shows it exactly like the author's (levels, map, messages,
      pictures, LIVE sims from stored `sim`), read-only; banner with title, `✔ Verified · <institution>` when the
      author is verified, and **Fork** button. 404 → friendly message + link home.
- [ ] Fork: copies into a new local session (new id), sets `forkedFrom`, leaves read-only mode, navigates to `/`.
      Forked chats show "Forked from <title> · ✔ <institution>" in the chat header (no badge of their own).
- [ ] Publish dialog: title (prefilled topic), subject select, shows link + Copy after publish; if the session was
      published before (key stored), offers **Update** and **Unpublish**. Sends `educator_token` if present.
- [ ] Tests for pure helpers (e.g. `sharedPath('/w/abc')`, fork transform keeps nodes/messages and drops
      `published`), typecheck, build; commit.

### Task 5: Web — verified gallery

**Files:** Create `web/src/components/Gallery.tsx`, test for the query-string helper. Modify `App.tsx` (path
`/verified`), `StartScreen.tsx` (link "Verified wonderflows"), `TopBar.tsx` (link).

- [ ] Grid of cards (cover picture via `<img src="/api/pictures/…">`, title, subject · depth, `✔ <institution>`),
      subject + depth filters, "Load more" via cursor; card → `/w/<id>`. Empty state text.
- [ ] Tests, typecheck, build; commit.

### Task 6: Container + deploy (controller runs the cloud steps)

**Files:** Create `Dockerfile` (node stage builds `web/dist`; python:3.13-slim runtime; installs
`requirements-cloud.txt`; copies server files, `data/`, `web/dist`; excludes `fonts/`, `.env`, caches),
`.dockerignore`, `.gcloudignore`, `deploy/gcp.sh` (idempotent), README "Deploy" section.

- [ ] 1. Enable APIs (run, artifactregistry, cloudbuild, secretmanager); bucket `<project>-wonderflow` (europe-west3,
      uniform access, private); service account `wonderflow-run` with `roles/datastore.user`, bucket
      `roles/storage.objectAdmin`, per-secret `roles/secretmanager.secretAccessor`; secrets from `.env`
      (Gemini, Espresso, Vonage key/secret/brand) without printing values; Firestore composite indexes.
- [ ] 2. `gcloud builds submit` → Artifact Registry `europe-west3-docker.pkg.dev/<project>/wonderflow/app`.
- [ ] 3. `gcloud run deploy wonderflow` (public, 0–3 instances, 1 GiB, timeout 300, env `STORAGE=gcp`,
      `GCS_BUCKET`, `HOST=0.0.0.0`, `TRUST_PROXY=1`, `ALLOWED_HOSTS=<service domain>` (the Host/Origin guard accepts only local names otherwise), `DEEPZOOM_NO_BROWSER=1`, `DEEPZOOM_VOICE=browser`, secrets).
- [ ] 4. Smoke test on the service URL: `/api/config`, start page, publish a small test flow via API → GET it →
      gallery (unverified: absent) → unpublish; educator start with gmail → 400. Clean up test data.
- [ ] 5. Commit Dockerfile/script/README.
