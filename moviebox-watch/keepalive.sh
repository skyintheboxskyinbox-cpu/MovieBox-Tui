#!/bin/bash
# MovieBox keepalive: keeps the codespace awake ONLY while a user is watching.
# It watches server.log for real user traffic (the Watch page sends
# /api/heartbeat every 30s while visible; /media hits while a film plays).
# While such traffic was seen within the last 3 minutes, it curls the
# codespace's own GitHub-forwarded port-8000 URL (traffic through GitHub's
# own relay, the most plausible in-scope idle-timer signal) about every
# 10 minutes and logs the poke with a timestamp. When the user is gone it
# does NOTHING, so the codespace still sleeps about 15 minutes after the user leaves and saves quota.
# The poke is a plain GET / so it never counts as user activity itself.
cd "$HOME/moviebox-watch" || exit 1
LOG="$HOME/moviebox-watch/server.log"
OUT="$HOME/moviebox-watch/keepalive.log"
URL="https://vigilant-umbrella-5v9rvppv99gjf4x94-8000.app.github.dev/"
CHECK=60
ACTIVE_WINDOW=180
POKE_EVERY=600
OFFSET=0
LAST_ACTIVITY=0
LAST_POKE=0
if [ -f "$LOG" ]; then OFFSET=$(stat -c %s "$LOG" 2>/dev/null || echo 0); fi
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$OUT"; }
log "keepalive started (activity window ${ACTIVE_WINDOW}s, poke every ${POKE_EVERY}s, watching $LOG)"
while true; do
  NOW=$(date +%s)
  if [ -f "$LOG" ]; then
    SIZE=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
    if [ "$SIZE" -lt "$OFFSET" ]; then OFFSET=0; fi
    if [ "$SIZE" -gt "$OFFSET" ]; then
      if tail -c "+$((OFFSET+1))" "$LOG" 2>/dev/null | grep -q -E '/api/heartbeat|/media/'; then
        LAST_ACTIVITY=$NOW
      fi
      OFFSET=$SIZE
    fi
  fi
  if [ $((NOW - LAST_ACTIVITY)) -le $ACTIVE_WINDOW ] && [ $((NOW - LAST_POKE)) -ge $POKE_EVERY ]; then
    CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$URL" 2>/dev/null || echo 000)
    LAST_POKE=$NOW
    log "poke $URL -> HTTP $CODE"
  fi
  sleep $CHECK
done
