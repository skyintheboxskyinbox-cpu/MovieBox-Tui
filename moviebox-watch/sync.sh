#!/bin/bash
MEDIA="$HOME/moviebox-watch/media"
mkdir -p "$MEDIA"
DIRS="$HOME/Downloads $HOME/downloads /workspaces/MovieBox-Tui/Downloads $HOME/MovieBox $HOME/movies $HOME/Downloads/MovieBox-TUI"
while true; do
  for d in $DIRS; do
    [ -d "$d" ] || continue
    find "$d" -maxdepth 4 -type f \( -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.webm' -o -iname '*.m4v' \) ! -iname '*.temp.*' ! -iname '*.temp' -print0 2>/dev/null | while IFS= read -r -d '' f; do
      base=$(basename "$f")
      case "$base" in *.temp.*|*.temp) continue;; esac
      if [ ! -e "$MEDIA/$base" ]; then
        if mv -n "$f" "$MEDIA/$base" 2>/dev/null; then
        bash "$HOME/moviebox-watch/audio-repair.sh" "$MEDIA/$base" >> "$HOME/moviebox-watch/audio-repair.log" 2>&1 &
        fi
      fi
    done
  done
  # A late audio track (.m4a) landed in a download tree: re-pack the matching video.
  for dd in $DIRS; do
    [ -d "$dd" ] || continue
    find "$dd" -maxdepth 4 -type f -iname '*.m4a' -print0 2>/dev/null | while IFS= read -r -d '' a; do
      if ! grep -qFx "$a" "$HOME/moviebox-watch/audio-seen.txt" 2>/dev/null; then
        printf '%s
' "$a" >> "$HOME/moviebox-watch/audio-seen.txt"
        astem=$(basename "$a" | sed -E 's/\.f3\.m4a$//; s/\.m4a$//')
        for mf in "$MEDIA/$astem.f"*.mp4 "$MEDIA/$astem.mp4"; do
          if [ -f "$mf" ]; then bash "$HOME/moviebox-watch/audio-repair.sh" "$mf" >> "$HOME/moviebox-watch/audio-repair.log" 2>&1 & fi
        done
      fi
    done
  done
  N=$((N+1))
  if [ $((N % 20)) -eq 0 ]; then
    ( for f in "$MEDIA"/*.mp4 "$MEDIA"/*.mkv; do if [ -f "$f" ]; then bash "$HOME/moviebox-watch/audio-repair.sh" "$f" >> "$HOME/moviebox-watch/audio-repair.log" 2>&1; fi; done ) &
  fi
  sleep 3
done
