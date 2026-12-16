#!/usr/bin/env bash
# Usage: scripts/cf.sh deploy   -> publish the app (first time, or when the app changes)
#        scripts/cf.sh feed     -> upload the latest docs/feed.json (every hour)
# Needs env CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID.
set -euo pipefail
if [ -z "${CLOUDFLARE_API_TOKEN:-}" ] || [ -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]; then
  echo "Cloudflare secrets are not set yet (README: Cloudflare step) - skipping."
  exit 0
fi
W="npx --yes wrangler@4"
# App name = your repository's name (e.g. repo "my-news" -> my-news.<subdomain>.workers.dev),
# unless you set your own `name` in wrangler.toml.
APP="$(sed -n 's/^name *= *"\([^"]*\)".*/\1/p' wrangler.toml | head -1)"
if [ "${APP:-my-news}" = "my-news" ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
  APP="$(printf '%s' "${GITHUB_REPOSITORY#*/}" | tr 'A-Z_.' 'a-z--' | sed 's/[^a-z0-9-]//g; s/^-*//; s/-*$//' | cut -c1-54)"
fi
APP="${APP:-my-news}"
NS="${KV_NAMESPACE:-$APP-feed}"   # one storage per app, so two apps on one account never mix

list() {
  curl -fsS -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
    "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/storage/kv/namespaces?per_page=100" \
    | jq -r --arg n "$NS" '.result[] | select(.title==$n) | .id' \
  || $W kv namespace list 2>/dev/null | sed -n '/^\[/,$p' | jq -r --arg n "$NS" '.[] | select(.title==$n) | .id'
}
ID="$(list || true)"
if [ -z "$ID" ]; then
  # first run creates the storage; if another run (e.g. "Update news") created it a moment ago, just look again
  $W kv namespace create "$NS" >/dev/null 2>&1 || true
  for i in 1 2 3 4 5; do ID="$(list || true)"; [ -n "$ID" ] && break; sleep 3; done
fi
[ -n "$ID" ] || { echo "Could not find or create KV namespace"; exit 1; }

case "${1:-}" in
  deploy)
    sed -i "s/KV_ID_PLACEHOLDER/$ID/" wrangler.toml
    $W deploy --name "$APP" --var "GH_REPO:${GITHUB_REPOSITORY:-}"
    echo "Your app: https://$APP.<your-subdomain>.workers.dev (exact link in the line above)"
    if [ -n "${GH_DISPATCH_TOKEN:-}" ]; then
      printf '%s' "$GH_DISPATCH_TOKEN" | $W secret put GH_TOKEN --name "$APP"
    else
      echo "Note: GH_DISPATCH_TOKEN secret not set - Cloudflare's hourly timer stays off (README: hourly timer step)."
    fi
    if [ -f docs/feed.json ]; then $W kv key put feed.json --path docs/feed.json --namespace-id "$ID" --remote; fi
    ;;
  feed)
    # fast path: Cloudflare API directly (no Node download); falls back to wrangler
    API="https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/storage/kv/namespaces/$ID/values/feed.json"
    if curl -fsS -X PUT -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" -H "Content-Type: text/plain" \
         --data-binary @docs/feed.json "$API" | jq -e '.success' >/dev/null; then
      echo "Uploaded feed.json to Cloudflare"
    else
      $W kv key put feed.json --path docs/feed.json --namespace-id "$ID" --remote
    fi
    ;;
  *) echo "usage: $0 deploy|feed"; exit 1 ;;
esac
