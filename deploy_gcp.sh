#!/bin/bash
# Hosts the dashboard on Google Cloud, so your phone can open it any time, wherever you are, without your Mac.
#
#   bash deploy_gcp.sh               # set everything up, or update the code after a change
#   bash deploy_gcp.sh --sign-in     # once, with a personal Google account: give sign-in its OAuth client
#   bash deploy_gcp.sh --copy-data   # once: copy your runs, shoes and settings from this Mac to the cloud
#
# What it makes, in your current gcloud project (or PROJECT=...), in us-central1 (or REGION=...):
#   - a private Cloud Storage bucket holding your .fit files, shoes, manual runs, wellness and caches
#   - the dashboard on Cloud Run, reading that bucket as a folder, behind Google sign-in (Identity-Aware
#     Proxy) that lets in only your Google account (or EMAIL=...)
#   - a Cloud Run job running sync_fit.py every hour (Cloud Scheduler), with your Intervals.icu key kept in
#     Secret Manager
# At one person's use this sits within Google Cloud's free tiers, or costs pennies a month.
set -euo pipefail
cd "$(dirname "$0")"

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
EMAIL="${EMAIL:-$(gcloud config get-value account 2>/dev/null)}"
BUCKET="${BUCKET:-$PROJECT-running-data}"
SERVICE=running-dashboard
JOB=running-sync
SCHEDULE=running-sync-hourly
SECRET=intervals-api-key
SA="running-dashboard@$PROJECT.iam.gserviceaccount.com"
[ -n "$PROJECT" ] || { echo "No Google Cloud project: run  gcloud config set project YOUR_PROJECT"; exit 1; }
[ -n "$EMAIL" ] || { echo "Not signed in: run  gcloud auth login"; exit 1; }

env_value() {  # a value from .env, without the quotes
  [ -f .env ] && grep -E "^[[:space:]]*$1[[:space:]]*=" .env | tail -1 | cut -d= -f2- | sed -E "s/^[[:space:]]*['\"]?//; s/['\"]?[[:space:]]*$//" || true
}

if [ "${1:-}" = "--copy-data" ]; then
  gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 \
    || { echo "Run  bash deploy_gcp.sh  first, to make the bucket."; exit 1; }
  echo "Copying your data to gs://$BUCKET (files already there are kept, never overwritten)..."
  for dir in COROS HealthFit garmin; do
    if [ -d "$dir" ]; then gcloud storage rsync -r --no-clobber "$dir" "gs://$BUCKET/$dir"; fi
  done
  for f in shoes.json manual_runs.json wellness.json state.json icon.png; do
    if [ -f "$f" ]; then gcloud storage cp --no-clobber "$f" "gs://$BUCKET/$f"; fi
  done
  # the caches replace whatever the dashboard built before your runs arrived (an empty one)
  for f in runs_cache.json tiles_cache.json heat_cache.json; do
    if [ -f "$f" ]; then gcloud storage cp "$f" "gs://$BUCKET/$f"; fi
  done
  echo "Done. From now on the cloud copy is the one that changes: see README (In the cloud)."
  exit 0
fi

sign_in_steps() {
  cat <<MSG

One more step: Google sign-in needs an OAuth client, and with a personal Google account only the
Cloud Console can make one. Until it has one, the dashboard refuses everyone.
  1. Open https://console.cloud.google.com/auth/overview?project=$PROJECT and click Get started:
     app name "Running", your email, audience External.
  2. Audience > Test users: add $EMAIL.
  3. Clients > Create client: type Web application, any name. Keep the page with the client ID and
     secret open.
  4. Run  bash deploy_gcp.sh --sign-in  and paste them when asked.
MSG
}

if [ "${1:-}" = "--sign-in" ]; then
  read -r -p "OAuth client ID: " CLIENT_ID
  read -r -s -p "OAuth client secret (hidden): " CLIENT_SECRET; echo
  [ -n "$CLIENT_ID" ] && [ -n "$CLIENT_SECRET" ] || { echo "Both are needed."; exit 1; }
  SETTINGS="$(mktemp)"; trap 'rm -f "$SETTINGS"' EXIT
  chmod 600 "$SETTINGS"
  printf 'accessSettings:\n  oauthSettings:\n    clientId: "%s"\n    clientSecret: "%s"\n' "$CLIENT_ID" "$CLIENT_SECRET" > "$SETTINGS"
  gcloud iap settings set "$SETTINGS" --project "$PROJECT" --resource-type cloud-run --region "$REGION" \
    --service "$SERVICE" >/dev/null
  cat <<MSG
Saved. Last step: in the Cloud Console, open that client, add this under Authorized redirect URIs, and save:
  https://iap.googleapis.com/v1/oauth/clientIds/$CLIENT_ID:handleRedirect
Then open $(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')
MSG
  exit 0
fi

echo "Project $PROJECT, region $REGION, for $EMAIL"

echo "Turning on the Google Cloud services it needs..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com iap.googleapis.com storage.googleapis.com cloudresourcemanager.googleapis.com \
  --project "$PROJECT"

if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  echo "Making the private bucket gs://$BUCKET..."
  gcloud storage buckets create "gs://$BUCKET" --project "$PROJECT" --location "$REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi

if ! gcloud iam service-accounts describe "$SA" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create running-dashboard --project "$PROJECT" \
    --display-name "Running dashboard and hourly sync"
fi
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$SA" \
  --role roles/storage.objectAdmin >/dev/null

KEY="${INTERVALS_API_KEY:-$(env_value INTERVALS_API_KEY)}"
if [ -n "$KEY" ] && [ "$KEY" != "your_key_here" ]; then
  if gcloud secrets describe "$SECRET" --project "$PROJECT" >/dev/null 2>&1; then
    [ "$(gcloud secrets versions access latest --secret "$SECRET" --project "$PROJECT")" = "$KEY" ] \
      || printf %s "$KEY" | gcloud secrets versions add "$SECRET" --project "$PROJECT" --data-file=-
  else
    printf %s "$KEY" | gcloud secrets create "$SECRET" --project "$PROJECT" --data-file=- --replication-policy automatic
  fi
  gcloud secrets add-iam-policy-binding "$SECRET" --project "$PROJECT" --member "serviceAccount:$SA" \
    --role roles/secretmanager.secretAccessor >/dev/null
else
  echo "No Intervals.icu key in .env: the hourly sync is skipped until you add one and run this again."
fi

# Settings the dashboard reads; | separates them (an email has @), so a place like "Town, ST" keeps its comma
ENV_VARS="^|^ALLOWED_EMAIL=$EMAIL"
for name in DASHBOARD_PLACE DASHBOARD_NAME; do
  value="$(env_value $name)"
  if [ -n "$value" ]; then ENV_VARS="$ENV_VARS|$name=$value"; fi
done
VOLUME=(--add-volume "name=data,type=cloud-storage,bucket=$BUCKET,mount-options=implicit-dirs"
        --add-volume-mount "volume=data,mount-path=/data")

echo "Building and deploying the dashboard (takes a few minutes)..."
NEW=()
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1 || NEW=("${VOLUME[@]}")
# max-instances 1: one copy writes the caches, shoes and manual runs, so two can never overwrite each other.
# cpu-boost: extra CPU while it starts, when it loads every run into memory (billed only for those seconds)
gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --source . --quiet \
  --service-account "$SA" --no-allow-unauthenticated --memory 1Gi --cpu 1 --cpu-boost --max-instances 1 --timeout 900 \
  --set-env-vars "$ENV_VARS" ${NEW[@]+"${NEW[@]}"}

echo "Putting Google sign-in in front of it..."
if ! gcloud run services update "$SERVICE" --project "$PROJECT" --region "$REGION" --iap --quiet; then
  cat <<MSG

Google needs you to turn on sign-in once in the Cloud Console (personal accounts can't do this step from
the command line). Until then the dashboard stays locked to everyone:
  1. Open https://console.cloud.google.com/run/detail/$REGION/$SERVICE/security?project=$PROJECT
  2. Under Authentication, tick "Identity-Aware Proxy (IAP)" and save; set up the consent screen if asked
     (External; just your app name and email).
  3. Run  bash deploy_gcp.sh  again.
MSG
  exit 1
fi
NUMBER="$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')"
gcloud beta services identity create --service iap.googleapis.com --project "$PROJECT" >/dev/null 2>&1 || true
gcloud run services add-iam-policy-binding "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --member "serviceAccount:service-$NUMBER@gcp-sa-iap.iam.gserviceaccount.com" --role roles/run.invoker >/dev/null
gcloud iap web add-iam-policy-binding --project "$PROJECT" --region "$REGION" --resource-type cloud-run \
  --service "$SERVICE" --member "user:$EMAIL" --role roles/iap.httpsResourceAccessor >/dev/null

if gcloud secrets describe "$SECRET" --project "$PROJECT" >/dev/null 2>&1; then
  echo "Setting up the hourly sync..."
  IMAGE="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
    --format 'value(spec.template.spec.containers[0].image)')"
  NEW=()
  gcloud run jobs describe "$JOB" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1 || NEW=("${VOLUME[@]}")
  gcloud run jobs deploy "$JOB" --project "$PROJECT" --region "$REGION" --image "$IMAGE" --quiet \
    --service-account "$SA" --command python3 --args sync_fit.py --max-retries 1 --task-timeout 15m \
    --set-secrets "INTERVALS_API_KEY=$SECRET:latest" ${NEW[@]+"${NEW[@]}"}
  gcloud run jobs add-iam-policy-binding "$JOB" --project "$PROJECT" --region "$REGION" \
    --member "serviceAccount:$SA" --role roles/run.invoker >/dev/null
  WHEN=(--location "$REGION" --schedule "7 * * * *" --http-method POST --oauth-service-account-email "$SA"
        --uri "https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/$JOB:run")
  if gcloud scheduler jobs describe "$SCHEDULE" --project "$PROJECT" --location "$REGION" >/dev/null 2>&1; then
    gcloud scheduler jobs update http "$SCHEDULE" --project "$PROJECT" "${WHEN[@]}" >/dev/null
  else
    gcloud scheduler jobs create http "$SCHEDULE" --project "$PROJECT" "${WHEN[@]}" >/dev/null
  fi
fi

URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')"
if curl -s "$URL/" | grep -q "OAuth client"; then sign_in_steps; fi
echo
echo "Your dashboard: $URL"
echo "Open it on your phone, sign in with $EMAIL, then Share > Add to Home Screen."
