#!/usr/bin/env bash
# Runs the six acceptance probes (plus auth/CRUD/isolation/delivery checks) against a running stack with curl.
#   ./scripts/probes.sh                 # defaults to http://localhost:8000
#   BASE=http://localhost:8800 ./scripts/probes.sh
# Needs: bash, curl, python3 (only to pretty-print JSON). Stack must be seeded and running with DEV_CONTROLS=true.
set -u
BASE="${BASE:-http://localhost:8000}"
PY="${PY:-python3}"
ORIGIN="http://localhost:5500"
A="Authorization: Bearer ${DEMO_TENANT_A_KEY:-lcp_demo_acme_local_only_key}"
B="Authorization: Bearer ${DEMO_TENANT_B_KEY:-lcp_demo_globex_local_only_key}"
W="wdg_demo_signup"
SUB="$BASE/v1/public/widgets/$W/submissions"
RUN_ID="$(date +%s)"
TMPD="$(mktemp -d)"

say()  { printf '\n### %s\n' "$*"; }
show() { echo "\$ $*"; }
post() {  # post <visitor-ip> <json body> [extra curl args...]
  local ip="$1" body="$2"; shift 2
  curl -s -w '\n-> HTTP %{http_code}\n' -X POST "$SUB" -H "Origin: $ORIGIN" \
    -H "Content-Type: application/json" -H "X-Forwarded-For: $ip" "$@" -d "$body"
}
faults() { curl -s -X POST "$BASE/v1/dev/faults" -H "Content-Type: application/json" -d "$1"; echo; }
latest() {
  curl -s "$BASE/v1/dashboard/submissions?widget_id=$W&limit=1" -H "$A" | $PY -c '
import sys, json
x = json.load(sys.stdin)["items"][0]
print("dashboard latest:", json.dumps({k: x[k] for k in ("id", "data", "country", "city", "geo_provider", "origin")}))'
}
widget_stats() {
  curl -s "$BASE/v1/dashboard/summary" -H "$A" | $PY -c '
import sys, json
d = json.load(sys.stdin)
w = [x for x in d["by_widget"] if x["widget_id"] == "'"$W"'"][0]
print("total_submissions=%s spam_blocked=%s" % (d["total_submissions"], w["spam_blocked"]))'
}

curl -s -X POST "$BASE/v1/dev/reset-rate-limits" >/dev/null
faults '{"geo_mock_a":"up","geo_mock_b":"up","notifier":"ok"}' >/dev/null

say "Auth: no key / bad key are rejected"
show "curl $BASE/v1/widgets"
curl -s -w '\n-> HTTP %{http_code}\n' "$BASE/v1/widgets"
show "curl $BASE/v1/widgets -H 'Authorization: Bearer lcp_wrong'"
curl -s -w '\n-> HTTP %{http_code}\n' "$BASE/v1/widgets" -H "Authorization: Bearer lcp_wrong"

say "CRUD: create, read, update, delete (tenant A)"
curl -s -X POST "$BASE/v1/widgets" -H "$A" -H "Content-Type: application/json" \
  -d '{"type":"signup_form","title":"Probe widget","fields":[{"name":"email","label":"Email","type":"email","required":true}]}' \
  > "$TMPD/new.json"
NEW_ID=$($PY -c 'import sys,json; print(json.load(open(sys.argv[1]))["id"])' "$TMPD/new.json")
$PY -c 'import sys,json; d=json.load(open(sys.argv[1])); print("POST   -> created", d["id"]); print("embed_snippet:", d["embed_snippet"])' "$TMPD/new.json"
curl -s -o /dev/null -w "GET    -> HTTP %{http_code}\n" "$BASE/v1/widgets/$NEW_ID" -H "$A"
curl -s -X PATCH "$BASE/v1/widgets/$NEW_ID" -H "$A" -H "Content-Type: application/json" -d '{"title":"Renamed"}' \
  | $PY -c 'import sys,json; d=json.load(sys.stdin); print("PATCH  -> title:", d["title"], "| config_version:", d["config_version"])'
curl -s -o /dev/null -w "DELETE -> HTTP %{http_code}\n" -X DELETE "$BASE/v1/widgets/$NEW_ID" -H "$A"
curl -s -o /dev/null -w "GET after delete -> HTTP %{http_code}\n" "$BASE/v1/widgets/$NEW_ID" -H "$A"

say "Tenant isolation: tenant B tries tenant A's widget and data"
for m in GET PATCH DELETE; do
  curl -s -o /dev/null -w "B $m /v1/widgets/$W -> HTTP %{http_code}\n" -X $m "$BASE/v1/widgets/$W" -H "$B" \
    -H "Content-Type: application/json" -d '{"title":"pwned"}'
done
curl -s -o /dev/null -w "B GET /v1/dashboard/submissions?widget_id=$W -> HTTP %{http_code}\n" \
  "$BASE/v1/dashboard/submissions?widget_id=$W" -H "$B"
echo -n "B's own widget list: "; curl -s "$BASE/v1/widgets" -H "$B" | $PY -c 'import sys,json; print([w["id"] for w in json.load(sys.stdin)])'
curl -s -o /dev/null -w "A GET /v1/widgets/$W -> HTTP %{http_code} (still intact)\n" "$BASE/v1/widgets/$W" -H "$A"

say "Delivery: config cache headers + ETag/304"
show "curl -i $BASE/v1/public/widgets/$W/config"
curl -s -D - -o /dev/null "$BASE/v1/public/widgets/$W/config" -H "Origin: $ORIGIN" \
  | grep -iE '^(HTTP|cache-control|etag|access-control-allow-origin|content-length)'
ETAG=$(curl -s -D - -o /dev/null "$BASE/v1/public/widgets/$W/config" | grep -i '^etag' | cut -d' ' -f2- | tr -d '\r')
curl -s -o /dev/null -w "If-None-Match: $ETAG -> HTTP %{http_code}\n" "$BASE/v1/public/widgets/$W/config" -H "If-None-Match: $ETAG"

say "Delivery: loader (short cache) -> content-hashed bundle (immutable)"
curl -s -D - -o "$TMPD/loader.js" "$BASE/widget.js?id=$W" | grep -iE '^(HTTP|cache-control|x-bundle-version)'
BUNDLE=$(grep -o '/static/widget\.[a-f0-9]*\.js' "$TMPD/loader.js")
echo "loader points at: $BUNDLE"
curl -s -D - -o /dev/null "$BASE$BUNDLE" | grep -iE '^(HTTP|cache-control|etag)'

say "CORS preflight"
show "curl -i -X OPTIONS $SUB -H 'Origin: $ORIGIN' -H 'Access-Control-Request-Method: POST' -H 'Access-Control-Request-Headers: content-type, idempotency-key'"
curl -s -D - -o /dev/null -X OPTIONS "$SUB" -H "Origin: $ORIGIN" -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: content-type, idempotency-key" | grep -iE '^(HTTP|access-control)'

say "PROBE 1: valid cross-origin submission -> 2xx, stored, visible in dashboard API"
post 203.0.113.10 "{\"fields\":{\"email\":\"probe1-$RUN_ID@example.com\",\"name\":\"Probe One\"},\"elapsed_ms\":4000}"
latest

say "PROBE 2: malformed and oversized payloads -> clean 4xx JSON, never 500"
show "malformed JSON";               post 203.0.113.11 '{"fields": {"email": '
show "fields is not an object";      post 203.0.113.11 '{"fields": "not-an-object"}'
show "bad email + unknown field";    post 203.0.113.11 '{"fields":{"email":"nope","admin":"1"}}'
show "oversized body (20 KB)";       post 203.0.113.11 "{\"fields\":{\"email\":\"$(head -c 20000 /dev/zero | tr '\0' a)\"}}"

say "PROBE 3: burst of 20 parallel submissions from one IP -> 429s; normal traffic keeps working"
for i in $(seq 1 20); do
  curl -s -o /dev/null -w '%{http_code}\n' -X POST "$SUB" -H "Content-Type: application/json" \
    -H "X-Forwarded-For: 198.51.100.77" -d "{\"fields\":{\"email\":\"burst$i-$RUN_ID@example.com\"},\"elapsed_ms\":4000}" \
    > "$TMPD/burst$i" &
done
wait
echo "status codes of the 20 requests:"; cat "$TMPD"/burst* | sort | uniq -c
show "the flooding IP is told when to come back"
curl -s -D - -o /dev/null -X POST "$SUB" -H "Content-Type: application/json" -H "X-Forwarded-For: 198.51.100.77" \
  -d '{"fields":{"email":"x@example.com"},"elapsed_ms":4000}' | grep -iE '^(HTTP|retry-after)'
show "a different visitor, right after the burst"
post 198.51.100.78 "{\"fields\":{\"email\":\"legit-$RUN_ID@example.com\"},\"elapsed_ms\":4000}"
show "the same IP at human pace (1.2 s later: one token refilled)"
sleep 1.2
post 198.51.100.77 "{\"fields\":{\"email\":\"later-$RUN_ID@example.com\"},\"elapsed_ms\":4000}"

say "PROBE 4a: geo provider A down -> provider B enriches"
faults '{"geo_mock_a":"down"}'
post 203.0.113.40 "{\"fields\":{\"email\":\"probe4a-$RUN_ID@example.com\"},\"elapsed_ms\":4000}"
latest
say "PROBE 4b: both providers down -> stored anyway, without geo"
faults '{"geo_mock_a":"down","geo_mock_b":"down"}'
post 203.0.113.41 "{\"fields\":{\"email\":\"probe4b-$RUN_ID@example.com\"},\"elapsed_ms\":4000}"
latest
faults '{"geo_mock_a":"up","geo_mock_b":"up"}' >/dev/null

say "PROBE 5: email/webhook side effect forced to throw -> submission still 201 and stored"
faults '{"notifier":"fail"}'
post 203.0.113.50 "{\"fields\":{\"email\":\"probe5-$RUN_ID@example.com\"},\"elapsed_ms\":4000}"
latest
echo "waiting for the worker's 3 attempts (backoff 2 s, 4 s)..."; sleep 9
echo "newest dead job:"; curl -s "$BASE/v1/dashboard/jobs?status=dead&limit=1" -H "$A" | $PY -m json.tool
faults '{"notifier":"ok"}' >/dev/null

say "PROBE 6: honeypot filled like a bot -> silently dropped"
echo "before: $(widget_stats)"
post 203.0.113.60 '{"fields":{"email":"bot@spam.example"},"website":"http://cheap-pills.example","elapsed_ms":4000}'
echo "after:  $(widget_stats)"

say "Idempotency: same Idempotency-Key sent twice -> one row"
post 203.0.113.70 "{\"fields\":{\"email\":\"idem-$RUN_ID@example.com\"},\"elapsed_ms\":4000}" -H "Idempotency-Key: probe-$RUN_ID"
post 203.0.113.70 "{\"fields\":{\"email\":\"idem-$RUN_ID@example.com\"},\"elapsed_ms\":4000}" -H "Idempotency-Key: probe-$RUN_ID" -D - \
  | grep -iE '^idempotent|^-> HTTP|"id"'

say "Dashboard summary (tenant A)"
curl -s "$BASE/v1/dashboard/summary?days=30" -H "$A" | $PY -c '
import sys, json
d = json.load(sys.stdin)
print(json.dumps({k: d[k] for k in ("total_submissions", "unique_visitors", "by_country", "by_widget", "notification_jobs")}))'

rm -rf "$TMPD"
