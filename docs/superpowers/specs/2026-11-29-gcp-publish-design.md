# Wonderflow on GCP: publish, share, fork, verified gallery

Date: 2026-11-29 · Branch: `gcp-publish` (from `verify-educators`) · Approach A chosen by the user; the user delegated
the remaining calls ("report once everything is ready").

## Why
Learners should open a wonderflow an author published, via a link, and browse wonderflows made by verified educators.
Today wonderflows live only in each browser (IndexedDB), so nothing can be shared.

## Decided by the user
- GCP, approach **A**: Cloud Run + Firestore + Cloud Storage. Simple now, scalable later.
- A shared link shows the wonderflow **exactly as the author sees it** (read-only) with a **Fork** button that copies it
  into the learner's own wonderflows; exploring further uses our API keys.
- Badge shows the institution only (from the educator-verification design).

## My calls
- **Who publishes:** anyone. Only wonderflows whose publisher is a verified educator appear in the public
  "Verified wonderflows" gallery (newest first; filter by subject and depth). Unverified ones are reachable by link only.
- **Link = snapshot.** Publishing again from the same browser updates the same link; the author can unpublish.
  The browser that published keeps a private *publisher key* (server stores only its hash). Real accounts replace
  this later.
- **Forks** never carry the badge; they show "Forked from <title> · ✔ <institution>" and link back.
- **Subject** is chosen when publishing (Biology, Chemistry, Physics, Earth & space, Maths, Other); depth comes from
  the wonderflow.
- **Security:** published SVGs come from a browser, and the viewer renders them as HTML, so the server **sanitizes**
  every SVG on publish (no scripts, event handlers, foreignObject, external or javascript: links, entities). Other
  text is rendered by React as text. Size limits per wonderflow; publishing is rate-limited per client.
- **Storage layer** (`storage.py`): one interface, two backends chosen by `STORAGE=local|gcp`.
  - local (default): JSON/SVG files under `deepzoom_data/` → local dev needs no GCP and no packages.
  - gcp: Firestore collections `wonderflows`, `verifiers`, `verify_requests`, `code_counts`; pictures in a private
    Cloud Storage bucket (`pictures/<sha256>.svg`, de-duplicated), served by the app.
  - Educator verification moves onto it (records, pending code requests, hourly code counts) so several Cloud Run
    instances agree.
- **Firestore document** holds the wonderflow without picture bodies (pictures referenced by hash), keeping it far
  below the 1 MiB limit.
- **Cloud Run:** one service `wonderflow` in europe-west3, public, scale 0–3, 1 GiB, 300 s timeout (Espresso can take
  that long), dedicated service account with only: Firestore user, object admin on the bucket, secret accessor.
  Keys (Gemini, Espresso, Vonage) in **Secret Manager**; Gradium not uploaded, `DEEPZOOM_VOICE=browser`.
- **Image** built by **Cloud Build** into **Artifact Registry** (no local Docker/arch issues); the container installs
  `google-cloud-firestore` and `google-cloud-storage` only (local runs stay stdlib-only); web app built in the image.
  `fonts/` (demo licence, no redistribution) is excluded.
- **Server changes for Cloud Run:** bind `HOST` (default 127.0.0.1, container 0.0.0.0); client address from
  `X-Forwarded-For` when `TRUST_PROXY=1`; the web app is served for `/w/<id>` and `/verified` too.
- **Portability:** everything project-specific is in environment variables and one script (`deploy/gcp.sh`), so the
  service can move from the hackathon lab project to another GCP project by re-running the script.
- **Generation cache** (`deepzoom_cache/`) stays on local disk; on Cloud Run it is per-instance and temporary, which
  only costs repeated generations.

## API
- `POST /api/flows/publish {flow, meta: {title, subject}, id?, publisher_key?, educator_token?}` →
  `{id, url, publisher_key}` (new) or the same id (update, key must match).
- `GET /api/flows/<id>` → `{id, meta, flow, author: {verified, institution}, forked_from?}` (pictures inline).
- `POST /api/flows/unpublish {id, publisher_key}`.
- `GET /api/flows?subject=&depth=&cursor=` → verified gallery cards `{id, title, subject, depth, institution, levels,
  cover, published}`; `cover` is `/api/pictures/<sha>`.
- `GET /api/pictures/<sha>` → sanitized SVG (`image/svg+xml`, `Content-Security-Policy: default-src 'none'; style-src
  'unsafe-inline'`), cached.

## Non-goals
User accounts and login, search, comments/likes, moderation tools, custom domain, CI/CD.
