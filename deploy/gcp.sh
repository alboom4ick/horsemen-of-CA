#!/usr/bin/env bash
# Deploy Wonderflow to Cloud Run. Idempotent: every step skips what already exists. Never prints secret values.
#
# Usage: deploy/gcp.sh            (PRINT_ONLY=1 deploy/gcp.sh  echoes the commands instead of running them)
#        UPDATE_SECRETS=1 deploy/gcp.sh   also adds a new version of every existing secret from env / .env (rotation)
# Env overrides: PROJECT REGION SERVICE BUCKET REPO RUN_SA VONAGE_BRAND ALLOWED_HOSTS_EXTRA (comma-separated) TAG
set -euo pipefail
cd "$(dirname "$0")/.."
PRINT_ONLY="${PRINT_ONLY:-}"
UPDATE_SECRETS="${UPDATE_SECRETS:-}"
SECRET_PREFIX="${SECRET_PREFIX:-}"   # test hook (tests/test_deploy_script.py): only together with PRINT_ONLY=1
if [ -n "$SECRET_PREFIX" ] && [ -z "$PRINT_ONLY" ]; then
  echo "SECRET_PREFIX is a test hook and only works with PRINT_ONLY=1 (the service reads the unprefixed secrets)." >&2
  exit 2
fi

PROJECT="${PROJECT:-berlinhack26ber-4184}"
REGION="${REGION:-europe-west3}"
SERVICE="${SERVICE:-wonderflow}"
BUCKET="${BUCKET:-${PROJECT}-wonderflow}"
REPO="${REPO:-wonderflow}"
RUN_SA="${RUN_SA:-527001811155-compute@developer.gserviceaccount.com}"
VONAGE_BRAND="${VONAGE_BRAND:-Deep Zoom}"
ALLOWED_HOSTS_EXTRA="${ALLOWED_HOSTS_EXTRA:-}"
TAG="${TAG:-$(git rev-parse --short HEAD 2>/dev/null || echo latest)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/app:${TAG}"
# secret name -> env var the app reads
SECRETS=(gemini-api-key:GEMINI_API_KEY espresso-api-key:ESPRESSO_API_KEY vonage-api-key:VONAGE_API_KEY vonage-api-secret:VONAGE_API_SECRET gradium-api-key:GRADIUM_API_KEY tavily-api-key:TAVILY_API_KEY)
DEEPZOOM_VOICE="${DEEPZOOM_VOICE:-gradium}"   # gradium (needs GRADIUM_API_KEY) or browser

ENV_FILE="${ENV_FILE:-.env}"
# read_secret VAR [check]: prints the value of VAR (environment, else ENV_FILE; surrounding quotes stripped), or with
# "check" prints nothing and only exits 0 if it is non-empty.
read_secret() {
  VAR="$1" MODE="${2:-}" ENV_FILE="$ENV_FILE" python3 -I -c '
import os, re, sys
var = os.environ["VAR"]
v = os.environ.get(var)
if v is None:
    try:
        for line in open(os.environ["ENV_FILE"], encoding="utf-8"):
            m = re.match(r"\s*(?:export\s+)?" + re.escape(var) + r"\s*=\s*(.*?)\s*$", line)
            if m:
                v = m.group(1)
    except OSError:
        pass
v = (v or "").strip()
if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"\x27":
    v = v[1:-1]
if os.environ["MODE"] == "check":
    sys.exit(0 if v else 3)
sys.stdout.write(v)
'
}

say() { printf '== %s\n' "$*"; }
run() { if [ -n "$PRINT_ONLY" ]; then printf '+'; printf ' %q' "$@"; printf '\n'; else "$@"; fi; }
quiet() { "$@" >/dev/null 2>&1; }   # existence probes: always real, they only read
g() { gcloud --project "$PROJECT" "$@"; }

say "1/7 enable APIs"
run g services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com firestore.googleapis.com storage.googleapis.com

say "2/7 bucket, Artifact Registry repo, secrets"
if quiet g storage buckets describe "gs://${BUCKET}"; then echo "bucket gs://${BUCKET} exists"
else run g storage buckets create "gs://${BUCKET}" --location "$REGION" --uniform-bucket-level-access --public-access-prevention; fi
if quiet g artifacts repositories describe "$REPO" --location "$REGION"; then echo "repo ${REPO} exists"
else run g artifacts repositories create "$REPO" --repository-format docker --location "$REGION"; fi
for pair in "${SECRETS[@]}"; do
  name="${SECRET_PREFIX}${pair%%:*}"; var="${pair##*:}"
  # The value only ever travels python -> pipe -> gcloud (or /dev/null): never in a shell variable or argument,
  # so `bash -x` cannot print it.
  if quiet g secrets describe "$name"; then
    echo "secret ${name} exists"
    [ -n "$UPDATE_SECRETS" ] || continue
    if ! read_secret "$var" check; then echo "no value for ${var} in env or ${ENV_FILE}; secret ${name} NOT updated" >&2; exit 1; fi
    if [ -n "$PRINT_ONLY" ]; then echo "+ (add a new version of secret ${name} from ${var}, value not shown)"; continue; fi
    read_secret "$var" | g secrets versions add "$name" --data-file=- >/dev/null
    echo "new version of secret ${name} added (the deploy below picks it up: :latest)"
    continue
  fi
  if ! read_secret "$var" check; then echo "no value for ${var} in env or ${ENV_FILE}; secret ${name} NOT created" >&2; exit 1; fi
  if [ -n "$PRINT_ONLY" ]; then echo "+ (create secret ${name} from ${var}, value not shown)"; read_secret "$var" >/dev/null; continue; fi
  read_secret "$var" | g secrets create "$name" --replication-policy automatic --data-file=- >/dev/null
  echo "secret ${name} created"
done

say "3/7 Firestore indexes"
run env PROJECT="$PROJECT" deploy/firestore_indexes.sh

say "4/7 build ${IMAGE}"
run g builds submit --tag "$IMAGE" .

say "5/7 deploy ${SERVICE}"
secret_args=""
for pair in "${SECRETS[@]}"; do secret_args+="${pair##*:}=${pair%%:*}:latest,"; done
secret_args="${secret_args%,}"
# --update-env-vars keeps ALLOWED_HOSTS from an earlier run. No value below contains a comma; ALLOWED_HOSTS is set in step 6 with ^@^.
run g run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" \
  --allow-unauthenticated --min-instances 0 --max-instances 3 --memory 1Gi --cpu 1 --timeout 300 --concurrency 40 \
  --service-account "$RUN_SA" \
  --update-env-vars "^@^STORAGE=gcp@GOOGLE_CLOUD_PROJECT=${PROJECT}@GCS_BUCKET=${BUCKET}@HOST=0.0.0.0@TRUST_PROXY=1@DEEPZOOM_NO_BROWSER=1@DEEPZOOM_VOICE=${DEEPZOOM_VOICE}@VONAGE_BRAND=${VONAGE_BRAND}" \
  --set-secrets "$secret_args"

say "6/7 ALLOWED_HOSTS"
if [ -n "$PRINT_ONLY" ]; then
  run g run services update "$SERVICE" --region "$REGION" --update-env-vars "^@^ALLOWED_HOSTS=<service host>${ALLOWED_HOSTS_EXTRA:+,${ALLOWED_HOSTS_EXTRA}}"
  say "7/7 URL"; echo "(printed after a real deploy)"; exit 0
fi
desc="$(g run services describe "$SERVICE" --region "$REGION" --format json)"
want="$(EXTRA="$ALLOWED_HOSTS_EXTRA" python3 -c '
import json, os, sys
d = json.load(sys.stdin)
urls = [d.get("status", {}).get("url", "")]
urls += json.loads(d.get("metadata", {}).get("annotations", {}).get("run.googleapis.com/urls", "[]"))
hosts = []
for h in [u.split("//", 1)[-1].strip("/") for u in urls if u] + [x.strip() for x in os.environ["EXTRA"].split(",")]:
    if h and h not in hosts:
        hosts.append(h)
cur = {e.get("name"): e.get("value", "") for e in d["spec"]["template"]["spec"]["containers"][0].get("env", [])}.get("ALLOWED_HOSTS", "")
have = [x.strip().lower() for x in cur.split(",") if x.strip()]
print("" if all(h.lower() in have for h in hosts) else ",".join(hosts))
' <<<"$desc")"
if [ -z "$want" ]; then echo "ALLOWED_HOSTS already covers the service host"
else g run services update "$SERVICE" --region "$REGION" --update-env-vars "^@^ALLOWED_HOSTS=${want}" >/dev/null; echo "ALLOWED_HOSTS=${want}"; fi

say "7/7 URL"
g run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)'
