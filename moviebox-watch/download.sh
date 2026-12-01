#!/bin/bash
cd "$(dirname "$0")"
yt-dlp -o "media/%(title)s.%(ext)s" "$1"
echo "Saved into media/ - refresh the Watch page."
