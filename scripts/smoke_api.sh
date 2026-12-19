#!/usr/bin/env bash
# API smoke test: login -> roles -> invite -> candidate session -> consent gate.
set -u
API=${API:-http://localhost:8070}
PW=$(grep ^DEMO_RECRUITER_PASSWORD .env | cut -d= -f2)
EMAIL=$(grep ^DEMO_RECRUITER_EMAIL .env | cut -d= -f2)
C=$(mktemp); CC=$(mktemp)
py() { .venv/bin/python -c "import sys,json;print(json.load(sys.stdin)$1)"; }
echo "readyz: $(curl -s $API/readyz)"
curl -s -c $C -H 'content-type: application/json' -d "{\"email\":\"$EMAIL\",\"password\":\"$PW\"}" $API/api/auth/login >/dev/null
RID=$(curl -s -b $C $API/api/roles | py "[0]['id']"); echo "role: $RID"
INV=$(curl -s -b $C -H 'content-type: application/json' -d '{"candidate_name":"Smoke Test"}' $API/api/roles/$RID/invites)
TOK=$(echo "$INV" | py "['token']")
echo "invite info: $(curl -s $API/api/public/invites/$TOK | head -c 160)"
SID=$(curl -s -c $CC -X POST $API/api/public/invites/$TOK/session | py "['session_id']"); echo "session: $SID"
echo "token before consent (expect 403): $(curl -s -o /dev/null -w '%{http_code}' -b $CC -X POST $API/api/public/sessions/$SID/token)"
curl -s -b $CC -H 'content-type: application/json' -d '{"accepted":true,"consent_text_version":"2026-12-v1"}' $API/api/public/sessions/$SID/consent >/dev/null
echo "token after consent: $(curl -s -o /dev/null -w '%{http_code}' -b $CC -X POST $API/api/public/sessions/$SID/token)"
echo "other browser (expect 409): $(curl -s -o /dev/null -w '%{http_code}' -X POST $API/api/public/invites/$TOK/session)"
echo "candidates: $(curl -s -b $C $API/api/candidates | head -c 200)"
echo "ops: $(curl -s -o /dev/null -w '%{http_code}' -b $C $API/api/ops/summary)"
echo "unauth roles (expect 401): $(curl -s -o /dev/null -w '%{http_code}' $API/api/roles)"
