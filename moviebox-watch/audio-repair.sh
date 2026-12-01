#!/bin/bash
# Robust packer: make ONE standard faststart MP4 (<stem>.full.mp4) from a
# synced video. Video COPY. Audio = embedded copy, or sibling .f3.m4a merged.
# Proper index, not fragmented. Originals untouched. Idempotent; re-run by
# the sync sweep so sibling audio landing late still gets packed.
LOG="$HOME/moviebox-watch/audio-repair.log"
F="$1"
if [ -z "$F" ]; then exit 0; fi
if [ ! -f "$F" ]; then exit 0; fi
B="$(basename "$F")"
case "$B" in *.full.mp4|*.full.part.mp4) exit 0;; esac
DIR="$(dirname "$F")"
STEM="$(printf '%s' "$B" | sed -E 's/\.[^.]+$//' | sed -E 's/\.f[0-9]+$//')"
OUT="$DIR/$STEM.full.mp4"
PART="$DIR/$STEM.full.part.mp4"
LOCK="$DIR/.$STEM.pack.lock"
if ! mkdir "$LOCK" 2>/dev/null; then echo "LOCKED $B" >> "$LOG"; exit 0; fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
if [ -f "$PART" ]; then rm -f "$PART"; fi
S1=$(stat -c %s "$F" 2>/dev/null); sleep 2; S2=$(stat -c %s "$F" 2>/dev/null)
if [ "$S1" != "$S2" ]; then echo "SKIP growing $B" >> "$LOG"; exit 0; fi
SA="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$F" 2>/dev/null)"
SF=0; if head -c 20000000 "$F" 2>/dev/null | grep -a -q moof; then SF=1; fi
SS=0; if head -c 8000000 "$F" 2>/dev/null | grep -a -q moov; then SS=1; fi
SIB=""
for CAND in "$DIR/$STEM.f3.m4a" "$DIR/$STEM.m4a"; do if [ -f "$CAND" ]; then SIB="$CAND"; break; fi; done
if [ -z "$SIB" ]; then SIB="$(find "$HOME/Downloads/MovieBox-TUI" -maxdepth 4 -name "$STEM.f3.m4a" 2>/dev/null | head -n 1)"; fi
OUTBAD=0
if [ -f "$OUT" ]; then
  OA="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$OUT" 2>/dev/null)"
  OF=0; if head -c 20000000 "$OUT" 2>/dev/null | grep -a -q moof; then OF=1; fi
  OS=0; if head -c 8000000 "$OUT" 2>/dev/null | grep -a -q moov; then OS=1; fi
  OK=1
  if [ "$OF" = "1" ]; then OK=0; fi
  if [ "$OS" != "1" ]; then OK=0; fi
  if [ -n "$SA" ]; then if [ -z "$OA" ]; then OK=0; fi; fi
  if [ -z "$SA" ]; then if [ -n "$SIB" ]; then if [ -z "$OA" ]; then OK=0; fi; fi; fi
  if [ "$OK" = "1" ]; then echo "SKIP packed $B" >> "$LOG"; exit 0; fi
    if [ "$OK" = "0" ]; then OUTBAD=1; fi
fi
NEED=0; WHY=""
if [ "$SF" = "1" ]; then NEED=1; WHY="frag"; fi
if [ "$SS" != "1" ]; then NEED=1; if [ -n "$WHY" ]; then WHY="$WHY/nofast"; else WHY="nofast"; fi; fi
if [ -z "$SA" ]; then if [ -n "$SIB" ]; then NEED=1; if [ -n "$WHY" ]; then WHY="$WHY/audio"; else WHY="audio"; fi; fi; fi
if [ "$OUTBAD" = "1" ]; then NEED=1; if [ -n "$WHY" ]; then WHY="$WHY/out"; else WHY="out"; fi; fi
if [ "$NEED" = "0" ]; then
  if [ -z "$SA" ]; then echo "WAIT sibling $B" >> "$LOG"; else echo "SKIP ok $B" >> "$LOG"; fi
  exit 0
fi
if [ -n "$SA" ]; then
  if [ "$SA" = "aac" ]; then AC="-c:a copy"; else AC="-c:a aac -b:a 160k"; fi
  ffmpeg -hide_banner -y -i "$F" -map 0:v:0 -map 0:a:0 -c:v copy $AC -movflags +faststart "$PART" >> "$LOG" 2>&1
else
  if [ -n "$SIB" ]; then
    SC="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$SIB" 2>/dev/null)"
    if [ "$SC" = "aac" ]; then AC="-c:a copy"; else AC="-c:a aac -b:a 160k"; fi
    ffmpeg -hide_banner -y -i "$F" -i "$SIB" -map 0:v:0 -map 1:a:0 -c:v copy $AC -movflags +faststart "$PART" >> "$LOG" 2>&1
  else
    ffmpeg -hide_banner -y -i "$F" -map 0:v:0 -c:v copy -movflags +faststart "$PART" >> "$LOG" 2>&1
  fi
fi
FFRC=$?
if [ "$FFRC" != "0" ]; then rm -f "$PART"; echo "FAIL pack $B (ffmpeg exit $FFRC) free=$(df -m "$DIR" | awk 'NR==2{print $4"MB"}')" >> "$LOG"; exit 1; fi
if [ ! -s "$PART" ]; then rm -f "$PART"; echo "FAIL pack $B (empty output)" >> "$LOG"; exit 1; fi
VA="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$PART" 2>/dev/null)"
VF=0; if head -c 8000000 "$PART" 2>/dev/null | grep -a -q moov; then VF=1; fi
if [ "$VF" = "0" ]; then rm -f "$PART"; echo "VERIFY FAIL nofast $B" >> "$LOG"; exit 1; fi
NEEDAUD=0; if [ -n "$SA" ]; then NEEDAUD=1; fi; if [ -n "$SIB" ]; then NEEDAUD=1; fi
if [ "$NEEDAUD" = "1" ] && [ -z "$VA" ]; then rm -f "$PART"; echo "VERIFY FAIL no-audio $B" >> "$LOG"; exit 1; fi
mv "$PART" "$OUT"
if [ -n "$VA" ]; then echo "PACKED $B ($WHY) audio=$VA faststart=yes" >> "$LOG"; else echo "PACKED $B ($WHY) audio=no faststart=yes" >> "$LOG"; fi
