#!/usr/bin/env bash
set -euo pipefail
TOKEN="${CLOUDFLARE_API_TOKEN:?Set CLOUDFLARE_API_TOKEN}"
ZONE_ID=dd5b04de3cfdb54ca7f725193871f47c
ACCOUNT_ID=2861f8d332171c732533da3b22ac60c9
TARGET=cuthulu.pages.dev

upsert() {
  local name="$1"
  local list
  list=$(curl -s "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/dns_records?type=CNAME&name=$name" \
    -H "Authorization: Bearer $TOKEN")
  local id
  id=$(python3 -c 'import json,sys; d=json.load(sys.stdin); r=d.get("result") or []; print(r[0]["id"] if r else "")' <<<"$list")
  local body
  body=$(python3 -c 'import json; print(json.dumps({"type":"CNAME","name":"'"$name"'","content":"'"$TARGET"'","proxied":True,"ttl":1}))')
  if [[ -n "$id" ]]; then
    echo "Updating $name ($id)"
    curl -s -X PUT "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/dns_records/$id" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" --data "$body"
  else
    echo "Creating $name"
    curl -s -X POST "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/dns_records" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" --data "$body"
  fi
  echo
}

upsert cuthulu.site
upsert www.cuthulu.site

echo "Domain statuses:"
curl -s "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/pages/projects/cuthulu/domains" \
  -H "Authorization: Bearer $TOKEN" | python3 -c 'import json,sys; d=json.load(sys.stdin);
[print(r.get("name"), r.get("status"), (r.get("verification_data") or {}).get("status"), (r.get("verification_data") or {}).get("error_message")) for r in d.get("result") or []]'
