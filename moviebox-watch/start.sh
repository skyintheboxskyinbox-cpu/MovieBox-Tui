#!/bin/bash
cd "$(dirname "$0")"
pkill -f "python3 server.py" 2>/dev/null; sleep 1
nohup python3 server.py > server.log 2>&1 &
sleep 1
pkill -f "bash sync.sh" 2>/dev/null; nohup bash sync.sh > sync.log 2>&1 &
echo "Watch server started on port 8000."
echo "Now: VS Code PORTS tab -> port 8000 -> right-click -> Port Visibility -> Public -> click the globe icon to open your Watch page."
echo "Auto-sync on: app downloads will appear in the Watch page automatically."
pkill -f "cloudflared tunnel" 2>/dev/null
if [ -x "$HOME/moviebox-watch/cloudflared" ]; then (cd "$HOME/moviebox-watch" && nohup ./cloudflared tunnel --url http://localhost:8000 > tunnel.log 2>&1 &); sleep 12; grep -o "https://[-a-z0-9]*\.trycloudflare\.com" "$HOME/moviebox-watch/tunnel.log" | head -1 > "$HOME/moviebox-watch/tunnel-url.txt"; echo "Phone link (Cloudflare): $(cat "$HOME/moviebox-watch/tunnel-url.txt")"; fi
# --- Phone app terminal (ttyd) + its tunnel ---
pkill -f 'ttyd -p 7681' 2>/dev/null; sleep 1
nohup ./run-app.sh > ttyd.log 2>&1 &
sleep 2
nohup ./cloudflared tunnel --url http://localhost:7681 --no-autoupdate > tunnel-app.log 2>&1 &
sleep 10
grep -a -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunnel-app.log | head -1 > app-url.txt
grep -a -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunnel.log | head -1 > tunnel-url.txt
echo "App link (phone, use the repo itself): $(cat app-url.txt)"
echo "Watch link (phone): $(cat tunnel-url.txt)"
echo "--- Keepalive ---"
pkill -f "keepalive.sh" 2>/dev/null; sleep 1
nohup bash keepalive.sh >> keepalive.log 2>&1 &
echo "Keepalive started (activity-gated pokes, see keepalive.log)."
echo "--- Watchdog (ARMED) ---"
pkill -f "watchdog.sh" 2>/dev/null; sleep 1
WATCHDOG_DRY_RUN=0 nohup bash watchdog.sh >> watchdog.log 2>&1 &
echo "Watchdog ARMED: stops the codespace after 900s with no user activity (see watchdog.log)."
