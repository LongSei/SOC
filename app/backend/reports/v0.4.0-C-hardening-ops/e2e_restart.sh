#!/bin/sh
# v0.4.0-C: Simulator A -> backend C (bundle B, binary-review, stub D worker, DB queue, mặc định
# #36: giới hạn body/batch, queue max) -> kill -9 -> crash giữa job -> restart; đọc /ready,
# /api/v1/status, /api/v1/metrics (reader), T01/H01 và backup/restore trên bản sao.
# Dùng: e2e_restart.sh OUT_ROOT REPO_CHECKOUT
set -eu
S="$1"; W="${2:-$S/wt}"; PY="$HOME/UET/SOC/.venv/bin/python"; PORT=30198
OUT="$S/e2e"; rm -rf "$OUT"; mkdir -p "$OUT"
export DATABASE_URL="sqlite:///$OUT/e2e.sqlite" SOC_AUTH_MODE=keys \
  SOC_AUTH_TOKENS="ingest:sim:ingest-token-0123456789,reader:bob:reader-token-0123456789" \
  SOC_ML_ADAPTER=bundle SOC_POLICY_MODE=binary-review SOC_BRIEF_WORKER=stub SOC_BRIEF_ASYNC=true \
  SOC_BRIEF_WORKERS=1 SOC_INGEST_TOKEN=ingest-token-0123456789

start() {
  cd "$W"
  setsid nohup "$PY" -m uvicorn app.backend.main:app --host 127.0.0.1 --port "$PORT" </dev/null >>"$OUT/server.log" 2>&1 &
  echo $! >"$OUT/server.pid"
  i=0
  while [ "$i" -lt 60 ]; do
    if curl -s -o /dev/null -f "http://127.0.0.1:$PORT/ready"; then return 0; fi
    i=$((i + 1)); sleep 1
  done
  echo "server did not start" >&2; exit 1
}
replay() {
  cd "$W"
  SOC_INGEST_API_KEY_FOR_SIM=x "$PY" -m simulator.http_replay \
    --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl \
    --url "http://127.0.0.1:$PORT/api/v1/events" --output-root "$OUT/$1" \
    --rate 200 --run-id e2e-queue-01 --api-key-env SOC_INGEST_TOKEN >"$OUT/$1.stdout" 2>&1 || true
  tail -c 400 "$OUT/$1.stdout"; echo
}
stats() {
  "$PY" - "$OUT/e2e.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
q = lambda s: c.execute(s).fetchall()
print({"events": q("select count(*) from events")[0][0], "predictions": q("select count(*) from predictions")[0][0],
       "alerts": q("select count(*) from alerts")[0][0],
       "dup_alerts": q("select count(*) from (select run_id,event_id from alerts group by 1,2 having count(*)>1)")[0][0],
       "jobs": dict(q("select status,count(*) from brief_jobs group by 1")),
       "brief": dict(q("select brief_status,count(*) from alerts group by 1")),
       "attempts": dict(q("select attempts,count(*) from brief_jobs group by 1"))})
PY
}

start
replay first
kill -9 "$(cat "$OUT/server.pid")"
echo "after kill -9:"; stats
"$PY" - "$OUT/e2e.sqlite" <<'PY'
import sqlite3, sys, time
c = sqlite3.connect(sys.argv[1])
jobs = [r[0] for r in c.execute("select job_id from brief_jobs order by job_id limit 2")]
far = int(time.time() * 1000) + 3600_000
for j in jobs:  # trạng thái crash giữa job: lease còn hạn, chưa có kết quả
    c.execute("delete from brief_results where job_id=?", (j,))
    c.execute("update brief_jobs set status='leased', lease_until_ms=? where job_id=?", (far, j))
    c.execute("update alerts set brief_status='pending' where alert_id=(select alert_id from brief_jobs where job_id=?)", (j,))
c.commit(); print("injected crash-mid-job for", jobs)
PY
echo "injected:"; stats
start
replay second
i=0
while [ "$i" -lt 60 ]; do
  pending=$(curl -s -H "Authorization: Bearer reader-token-0123456789" \
    "http://127.0.0.1:$PORT/api/v1/alerts?brief_status=pending" | "$PY" -c 'import json,sys; print(len(json.load(sys.stdin)))')
  [ "$pending" = "0" ] && break
  i=$((i + 1)); sleep 1
done
echo "after restart + replay again:"; stats
R="Authorization: Bearer reader-token-0123456789"
echo "health (public):"; curl -s "http://127.0.0.1:$PORT/health"; echo
echo "ready (public):"; curl -s "http://127.0.0.1:$PORT/ready"; echo
echo "status without token: $(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/v1/status")"
curl -s -H "$R" "http://127.0.0.1:$PORT/api/v1/status" | "$PY" -c 'import json,sys; h=json.load(sys.stdin); print(h["brief_worker"]["queue"], h["model_version"], h["policy_version"], h["limits"])'
curl -s -H "$R" "http://127.0.0.1:$PORT/api/v1/metrics" | "$PY" -c 'import json,sys; m=json.load(sys.stdin); d=m["durable"]; print({k: d[k] for k in ("events_total", "alerts_total", "alerts_by_brief_status")}, d["brief_queue"], m["process"]["counters"])'
echo "oversized body: $(head -c 1100000 /dev/zero | tr '\0' ' ' | curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -H 'Authorization: Bearer ingest-token-0123456789' --data-binary @- "http://127.0.0.1:$PORT/api/v1/events")"
kill "$(cat "$OUT/server.pid")"
echo "T01/H01:"; "$PY" -I "$W/deployment/soc_db.py" metrics "$OUT/e2e.sqlite" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print({k: {x: d[k][x] for x in ("numerator", "denominator", "percent")} for k in ("T01", "H01")}, "ok:", d["ok"])'
echo "backup/restore on copy:"
"$PY" -I "$W/deployment/soc_db.py" backup "$OUT/e2e.sqlite" "$OUT/backup/e2e.sqlite" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("backup ok:", d["ok"], "match:", d["source_match"], d["backup"]["counts"])'
"$PY" -I "$W/deployment/soc_db.py" restore "$OUT/backup/e2e.sqlite" "$OUT/restored/e2e.sqlite" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("restore ok:", d["ok"], "match:", d["match"], d["restored"]["counts"])'
