# Educator verification (Vonage Verify v2)

Date: 2026-11-29 · Branch: `verify-educators` · Status: building (round 1 of 2)

## Why
Study flows made by professors and domain experts should carry a "✔ Verified" badge, like LinkedIn or Instagram,
so learners can tell expert-made material from the rest.

## Decided by the user
- The badge shows the verifier's **institution only**, never their name: `✔ Verified · Humboldt-Universität zu Berlin`.
- Verification goes through a code sent to the person's **work or institutional email**, via **Vonage Verify v2**
  (email channel). Keys live in `.env`: `VONAGE_API_KEY`, `VONAGE_API_SECRET`, `VONAGE_BRAND`.
- Build it so **separate user accounts** can be added later; the infrastructure moves to **GCP** after the
  simulation unit tests.

## My calls (correct any)
- **Who qualifies (user decision, no admin review):** any work or institutional address is verified once its code is
  confirmed. Universities on the open Hipo university-domains list (MIT), subdomains included (`cs.tum.de` →
  `tum.de`), show the university's name; other work domains show the domain. Free mail providers (Gmail, Outlook, …)
  are refused. The CLI stays only to revoke (`reject <id>`) or rename (`approve <id> <name>`).
- **What proves you are verified:** after a correct code the server creates a *verifier* record and returns a random
  token; the browser keeps it (localStorage) and sends it to ask "am I verified?". The server stores only a hash of
  the token. The badge is always looked up from the server, never trusted from the browser or an uploaded file.
- **Room for accounts:** the verifier record (id, email, domain, institution, status, timestamps) is the seed of a
  future account; storage sits behind a small `Store` class (JSON file now, swappable for a GCP database later).
- **Cost guard:** at most `VERIFY_MAX_PER_HOUR` (default 3) codes per email per hour; 6-digit codes.
- **Privacy:** emails are stored only server-side (for review and re-verification), never returned to other users;
  codes and keys are never logged.

## Round 1 (this branch)
Server: `verification.py` (domain classification, store, rate limit, Vonage client, admin CLI) and endpoints
`POST /api/educator/start {email}`, `POST /api/educator/check {request, code}`, `POST /api/educator/me {token}`.
Web: "Verify as educator" dialog (email → code → result), badge in the top bar and on the author's own study flows.

## Round 2 (next)
Publish a study flow to the server with a share link; learners opening it see the badge with the institution.
This is the server-side storage the GCP move will replace.

## Non-goals
ORCID / expertise-by-field checks, SMS 2FA at login, full user accounts and passwords.
