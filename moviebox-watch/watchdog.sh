#!/bin/bash
# watchdog.sh - self-stop watchdog for MovieBox (DRY-RUN by default).
# Watches server.log for real user activity:
#   - the Watch page sends GET /api/heartbeat every 30 s while visible
#   - GET /media while a film is playing
# If NO user activity for 15 min (900 s), the user has left.
# DRY-RUN (default, WATCHDOG_DRY_RUN=1): only logs "WOULD STOP NOW".
# ARMED (only with WATCHDOG_DRY_RUN=0, after the user's explicit go-ahead):
#   runs `gh codespace stop -c <codespace>`, capping quota waste at ~15 min
#   even if the GitHub idle timer were long.
# Log: ~/moviebox-watch/watchdog.log
# Note: the keepalive's own pokes are GET / and never count as user activity.
set -u
SERVER_LOG="${WATCHDOG_SERVER_LOG:-$HOME/moviebox-watch/server.log}"
OUT="${WATCHDOG_LOG:-$HOME/moviebox-watch/watchdog.log}"
LOCK_FILE="${WATCHDOG_LOCK_FILE:-$HOME/moviebox-watch/transcoding.lock}"
BATCH_STATE="${WATCHDOG_BATCH_STATE:-$HOME/moviebox-watch/batch-state.json}"
SESSION_FILE="${WATCHDOG_SESSION_FILE:-$HOME/moviebox-watch/playback-session.json}"
IDLE_SECS="${WATCHDOG_IDLE_SECS:-900}"
CHECK_SECS="${WATCHDOG_CHECK_SECS:-60}"
DRY_RUN="${WATCHDOG_DRY_RUN:-1}"
CODESPACE="${WATCHDOG_CODESPACE:-vigilant-umbrella-5v9rvppv99gjf4x94}"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$OUT"; }
count_activity() {
  if [ -f "$SERVER_LOG" ]; then
    grep -c -E '/api/heartbeat|/media' "$SERVER_LOG" 2>/dev/null || true
  else
    echo 0
  fi
}
# True while a film is playing. A session comes from playback-session.json
# (written by the server on POST /api/playback, or seeded by hand) or from the
# latest ?playing=...&until=<epoch> heartbeat marker in server.log. The
# "until" epoch is in seconds; the session ends when it passes.
SESSION_DESC=""
playback_session_live() {
  local now until file last
  now="$(date +%s)"
  if [ -f "$SESSION_FILE" ]; then
    until="$(grep -oE "until[^0-9]*[0-9]+" "$SESSION_FILE" | grep -oE "[0-9]+" | head -n 1)"
    if [ -n "$until" ] && [ "$until" -gt "$now" ] 2>/dev/null; then
      SESSION_DESC="session file until $(date -d "@$until" "+%H:%M")"
      return 0
    fi
  fi
  last="$(grep -oE "/api/heartbeat[?]playing=[^ ]*&until=[0-9]+" "$SERVER_LOG" 2>/dev/null | tail -n 1)"
  if [ -n "$last" ]; then
    until="${last##*until=}"
    if [ -n "$until" ] && [ "$until" -gt "$now" ] 2>/dev/null; then
      file="${last#*playing=}"; file="${file%%&*}"; file="${file//%20/ }"
      SESSION_DESC="heartbeat: $file until $(date -d "@$until" "+%H:%M")"
      return 0
    fi
  fi
  return 1
}
if [ "$DRY_RUN" = "1" ]; then
  log "watchdog started (idle ${IDLE_SECS}s, check ${CHECK_SECS}s, DRY-RUN) - logs WOULD STOP NOW, never stops"
else
  log "watchdog ARMED (idle ${IDLE_SECS}s, check ${CHECK_SECS}s) - will run gh codespace stop after ${IDLE_SECS}s with no user activity"
fi
last_count="$(count_activity)"
last_activity="$(date +%s)"
notified=0
last_seen="$(date '+%Y-%m-%d %H:%M:%S')"
while true; do
  sleep "$CHECK_SECS"
  now="$(date +%s)"
  cnt="$(count_activity)"
  if [ "$cnt" != "$last_count" ]; then
    if [ "$notified" = "1" ]; then
      log "activity resumed after idle episode (last seen $last_seen)"
    fi
    last_count="$cnt"
    last_activity="$now"
    last_seen="$(date '+%Y-%m-%d %H:%M:%S')"
    notified=0
    continue
  fi
  # Transcoding in progress: never stop while the lock file exists.
if [ -f "$LOCK_FILE" ]; then
  log "transcoding in progress ($LOCK_FILE present) - not stopping"
  notified=0
  continue
fi
# A batch download is running (batch-state.json says "running"):
# never stop while downloads are in progress.
if [ -f "$BATCH_STATE" ] && grep -q '"state": *"running"' "$BATCH_STATE" 2>/dev/null; then
log "batch running (batch-state.json state=running) - not stopping"
notified=0
continue
fi
  # A film is playing (live playback session): treat it as user activity.
  if playback_session_live; then
    log "playback session active ($SESSION_DESC) - not stopping"
    last_count="$cnt"
    last_activity="$now"
    last_seen="$(date "+%Y-%m-%d %H:%M:%S")"
    notified=0
    continue
  fi
idle=$((now - last_activity))
  if [ "$idle" -ge "$IDLE_SECS" ] && [ "$notified" = "0" ]; then
    notified=1
    if [ "$DRY_RUN" = "1" ]; then
      log "WOULD STOP NOW - no user activity for ${idle}s (last activity $last_seen) [DRY-RUN, no stop performed]"
    else
      log "ARMED - stopping codespace $CODESPACE now (no user activity for ${idle}s)"
      gh codespace stop -c "$CODESPACE" >> "$OUT" 2>&1
      log "gh codespace stop exit code $?"
    fi
  fi
done
