tmux set-option -t moviebox status-interval 5 2>/dev/null || true
tmux set-option -t moviebox window-size smallest 2>/dev/null || true
tmux set-option -t moviebox aggressive-resize off 2>/dev/null || true
exec ./ttyd -p 7681 -W -I /home/codespace/moviebox-watch/ttyd-index.html -t fontSize=10 -t 'theme={"background":"#0b0b10"}' tmux new-session -A -s moviebox bash /home/codespace/moviebox-watch/run-moviebox.sh
