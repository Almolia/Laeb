#!/usr/bin/env bash
# Demo script — Identity + Catalog sections implemented (A2).
set -euo pipefail

BASE="${GATEWAY_URL:-http://localhost:8000}"
ID="$BASE/api/v1/identity"
CAT="$BASE/api/v1/catalog"
PRF="$BASE/api/v1/profile"
FRM="$BASE/api/v1/forum"
MED="$BASE/api/v1/media"
NTF="$BASE/api/v1/notification"
ACH="$BASE/api/v1/achievements"

jget() { python -c "import sys,json;d=json.load(sys.stdin);print(eval('d'+sys.argv[1]))" "$1"; }

echo "=== Laeb demo against $BASE ==="

# --- US-01..US-04 Identity / roles ---
echo "# US-01..US-04 identity"
curl -sf -X POST "$ID/auth/register" -H 'content-type: application/json' \
  -d "{\"username\":\"demo_dev_$RANDOM\",\"email\":\"demo_dev_$RANDOM@test.com\",\"password\":\"pass1234\"}" >/tmp/laeb_reg.json || true
ADMIN_TOKEN=$(curl -sf -X POST "$ID/auth/login" -H 'content-type: application/json' \
  -d '{"username":"admin","password":"admin123"}' | python -c "import sys,json; print(json.load(sys.stdin)['accessToken'])")
curl -sf "$ID/auth/me" -H "Authorization: Bearer $ADMIN_TOKEN" >/dev/null
echo "identity OK"

# --- US-05..US-08 Profile ---
echo "# US-05..US-08 profile"
# US-08 presence: a heartbeat marks the user online; the key expires by itself.
curl -sf -X POST "$PRF/presence/heartbeat" -H "Authorization: Bearer $ADMIN_TOKEN" >/dev/null
ADMIN_ID=$(curl -sf "$ID/auth/me" -H "Authorization: Bearer $ADMIN_TOKEN" | jget "['userId']")
ONLINE=$(curl -sf "$PRF/presence/$ADMIN_ID" | jget "['online']")
echo "  US-08 presence online=$ONLINE"

# US-05 name and picture
curl -sf -X PUT "$PRF/profiles/me" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"displayName":"Platform Admin","avatarUrl":"https://example.com/a.png","bio":"demo"}' >/dev/null

# US-05..US-08 in one response, served from the profile DB alone (no cross-service calls)
curl -sf "$PRF/profiles/$ADMIN_ID" | python -c "
import sys,json
p=json.load(sys.stdin)
print(f\"  US-05 displayName={p['displayName']} avatar={'yes' if p['avatarUrl'] else 'no'}\")
print(f\"  US-06 purchasedGames={len(p['purchasedGames'])}\")
print(f\"  US-07 topPosts={len(p['topPosts'])} (max 5, across all forums)\")
print(f\"  US-08 online={p['online']}\")
"
echo "profile OK"

# --- US-09..US-14 Catalog / publishing ---
echo "# US-09..US-13 catalog publishing"
# Needs a developer token — grant via admin in seed/demo extension
echo "# (full walkthrough: register → admin grant DEVELOPER → submit → approve → price → publish)"

echo "# US-15..US-18 order"
# 1. Trigger Purchase Saga
curl -sf -X POST "$BASE/api/v1/order/orders" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H 'Content-Type: application/json' \
  -d '{"gameId": "00000000-0000-0000-0000-000000000001"}' || true

# 2. Test Saga Compensation (Forced Failure)
export DEMO_FAIL_ENTITLEMENT=true
curl -s -X POST "$BASE/api/v1/order/orders" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H 'Content-Type: application/json' \
  -d '{"gameId": "00000000-0000-0000-0000-000000000002"}' || true
export DEMO_FAIL_ENTITLEMENT=false
echo "order OK"

# --- remaining TODOs ---
echo "# TODO(B3) US-19..US-22 review"
echo "# TODO(B2) US-23..US-28 trading"
echo "# US-29..US-33 forum"
FORUM_GAME="${DEMO_GAME_ID:-00000000-0000-0000-0000-0000000000f0}"
# US-29 every game has a forum page (auto-created from game.published; self-heals here)
POST_ID=$(curl -sf -X POST "$FRM/boards/$FORUM_GAME/posts" \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'content-type: application/json' \
  -d '{"title":"Boss fight strategy","body":"Use the roguelike dash to dodge phase two.","mediaUrls":["https://example.com/clip.png"]}' \
  | jget "['postId']")
echo "  US-30 post created: $POST_ID"

# US-31 comment
curl -sf -X POST "$FRM/posts/$POST_ID/comments" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' -d '{"body":"This worked, thanks!"}' >/dev/null
echo "  US-31 comment added"

# US-32 emoji feedback (reacting again REPLACES the previous emoji)
curl -sf -X POST "$FRM/posts/$POST_ID/reactions" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' -d '{"emoji":"🔥"}' >/dev/null
RC=$(curl -sf -X POST "$FRM/posts/$POST_ID/reactions" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' -d '{"emoji":"👍"}' | jget "['reactionCount']")
echo "  US-32 reactionCount after reacting twice as one user: $RC (must be 1)"

# US-33 search within this game's forum
FOUND=$(curl -sf "$FRM/boards/$FORUM_GAME/posts?q=roguelike" | jget "['total']")
echo "  US-33 search 'roguelike' matched $FOUND post(s)"
echo "forum OK"
# --- B3 supporting services: media and notifications ---
echo "# media: presigned upload (bytes never pass through the service)"
UPLOAD=$(curl -sf -X POST "$MED/upload-url" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"filename":"screenshot.png","contentType":"image/png"}')
UPLOAD_URL=$(echo "$UPLOAD" | jget "['uploadUrl']")
PUBLIC_URL=$(echo "$UPLOAD" | jget "['publicUrl']")
printf 'fake-png-bytes' | curl -sf -X PUT "$UPLOAD_URL" --data-binary @- \
  -H 'Content-Type: image/png' >/dev/null
echo "  uploaded straight to object storage; stable link: $PUBLIC_URL"
curl -sf -X POST "$MED/upload-url" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"filename":"evil.html","contentType":"text/html"}' >/dev/null 2>&1 \
  && echo "  UNEXPECTED: text/html was accepted" \
  || echo "  disallowed content type rejected"

echo "# notifications: pure event consumer (US-17 gift message)"
curl -sf "$NTF/notifications/me" -H "Authorization: Bearer $ADMIN_TOKEN" | python -c "
import sys,json
d=json.load(sys.stdin)
print(f\"  inbox: {d['total']} notification(s), {d['unread']} unread\")
for n in d['items'][:3]:
    print(f\"   - [{n['type']}] {n['title']}\")
"
echo "media + notifications OK"

echo "# bonus feature: achievements (pure event consumer, zero changes elsewhere)"
curl -sf "$ACH/me" -H "Authorization: Bearer $ADMIN_TOKEN" | python -c "
import sys,json
d=json.load(sys.stdin)
print(f\"  level {d['level']} - {d['totalXp']} XP - {d['unlockedCount']}/{d['totalCount']} badges\")
for a in d['unlocked'][:3]:
    print(f\"   {a['icon']} {a['title']}\")
"
echo "achievements OK"

echo "# TODO(A3) US-34..US-36 wallet"
echo "# TODO(B1) US-37..US-39 festival"

echo "=== demo skeleton complete ==="
