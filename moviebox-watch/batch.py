#!/usr/bin/env python3
# Series batch driver for the MovieBox watch system.
# Drives the MovieBox-TUI app in the tmux session named moviebox, one episode
# at a time, and verifies every download from disk truth (files landing).
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

BASE = os.path.expanduser("~/moviebox-watch")
DL = os.path.expanduser("~/Downloads/MovieBox-TUI")
MEDIA = os.path.join(BASE, "media")
CACHE = os.path.expanduser("~/.cache/moviebox-tui")
STATE_FILE = os.path.join(BASE, "batch-state.json")
LOG_FILE = os.path.join(BASE, "batch.log")
TMUX_SESSION = "moviebox"
MIN_FREE_GB = 2.0
DEFAULT_EST_BYTES = 350 * 1024 * 1024


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + str(msg)
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + chr(10))
    except Exception: 
        pass


def save_state(st):
    st["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    os.replace(tmp, STATE_FILE)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {"state": "idle"}


def disk_free_gb():
    usage = shutil.disk_usage(os.path.expanduser("~"))
    return usage.free / float(1024 * 1024 * 1024)


def parse_ep(name):
    u = name.upper()
    i = 0
    while i < len(u):
        if u[i] == "S":
            j = i + 1
            digits = ""
            while j < len(u) and u[j].isdigit() and len(digits) < 2:
                digits = digits + u[j]
                j = j + 1
            if digits and j < len(u) and u[j] == "E":
                k = j + 1
                epd = ""
                while k < len(u) and u[k].isdigit() and len(epd) < 2:
                    epd = epd + u[k]
                    k = k + 1
                if epd:
                    return (int(digits), int(epd))
        i = i + 1
    return None


def is_episode_file(name):
    low = name.lower()
    if ".part" in low:
        return False
    if ".f0." in low or ".f1." in low or ".f2." in low or ".f3." in low:
        return False
    if not (low.endswith(".mp4") or low.endswith(".mkv") or low.endswith(".webm") or low.endswith(".m4v")):
        return False
    if low.endswith(".m4a"):
        return False
    return parse_ep(name) is not None


def series_dir(title):
    base = os.path.join(DL, "Series")
    try:
        for entry in os.listdir(base):
            if entry.lower() == title.lower():
                return os.path.join(base, entry)
    except Exception:
        pass
    try:
        for entry in os.listdir(base):
            if entry.lower().startswith(title.lower()[:12]):
                return os.path.join(base, entry)
    except Exception:
        pass
    return os.path.join(base, title)


def known_episodes(title, season):
    found = {} 
    sdir = os.path.join(series_dir(title), "Season " + str(season))
    for folder in [sdir, MEDIA]:
        try:
            for name in os.listdir(folder):
                if not is_episode_file(name):
                    continue
                parsed = parse_ep(name)
                if parsed and parsed[0] == season and title.lower() in name.lower():
                    old = found.get(parsed[1], 0)
                    found[parsed[1]] = max(old, os.path.getsize(os.path.join(folder, name)))
        except Exception:
            pass
    return found


def avg_episode_bytes(title, season):
    known = known_episodes(title, season)
    if not known:
        return None
    return int(sum(known.values()) / float(len(known)))


def stream_url_from_cache(season, ep):
    pattern = os.path.join(CACHE, "*", "streams", "*_" + str(season) + "_" + str(ep) + ".cache")
    stop = " " + chr(34) + chr(39) + "<>"
    files = sorted(glob.glob(pattern), key=lambda p: os.path.getmtime(p), reverse=True)
    for path in files:
        try:
            with open(path, "rb") as fh:
                data = fh.read().decode("latin-1", errors="ignore")
            start = data.find("https://")
            while start >= 0:
                end = start
                while end < len(data) and data[end] not in stop:
                    end = end + 1
                url = data[start:end]
                if ".mp4" in url:
                    cut = url.find(".mp4") + 4
                    return url[:cut]
                start = data.find("https://", end)
        except Exception:
            continue
    return None


def keepalive_pulse():
    try:
        req = urllib.request.Request("http://localhost:8000/api/downloads")
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read(64)
        log("keepalive: curled /api/downloads")
        return True
    except Exception as exc:
        log("keepalive failed: " + str(exc))
        return False


def tmux_run(args):
    return subprocess.run(["tmux"] + args, capture_output=True, text=True, timeout=30)


def send_keys(*keys):
    return tmux_run(["send-keys", "-t", TMUX_SESSION] + list(keys))


def send_text(text):
    return tmux_run(["send-keys", "-t", TMUX_SESSION, "-l", text])


def capture():
    try:
        result = tmux_run(["capture-pane", "-t", TMUX_SESSION, "-p"])
        return result.stdout
    except Exception:
        return ""


def wait_text(needle, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if needle in capture():
            return True
        time.sleep(2)
    return False


def ensure_window_size(width=200, height=50):
    # Make the tmux window wide enough for the details page to render
    # the Episodes pane. A phone Watch page leaves the session at about
    # 58 columns, where the Episodes pane is not on screen at all and
    # goto_episodes can never succeed - the batch then dies on the Audio
    # pane. Returns True when the window is wide enough.
    def current_size():
        try:
            result = tmux_run(["display-message", "-t", TMUX_SESSION, "-p", "#{window_width}x#{window_height}"])
            parts = result.stdout.strip().lower().split("x")
            return int(parts[0]), int(parts[1])
        except Exception:
            return 0, 0
    wide, tall = current_size()
    log("tmux window size now " + str(wide) + "x" + str(tall))
    if wide >= 198 and tall >= 48:
        return True
    tmux_run(["resize-window", "-t", TMUX_SESSION, "-x", str(width), "-y", str(height)])
    time.sleep(2)
    wide, tall = current_size()
    log("tmux window size now " + str(wide) + "x" + str(tall))
    if wide >= 198 and tall >= 48:
        return True
    tmux_run(["set-window-option", "-t", TMUX_SESSION, "aggressive-resize", "on"])
    tmux_run(["resize-window", "-t", TMUX_SESSION, "-x", str(width), "-y", str(height)])
    time.sleep(2)
    wide, tall = current_size()
    log("tmux window size now " + str(wide) + "x" + str(tall))
    return wide >= 198 and tall >= 48

def restore_phone_size():
    # Undo ensure_window_size(): widening the window to 200x50 leaves
    # window-size "manual", so a phone client at ~58 columns can no
    # longer shrink it and the Watch page terminal shows only the blank
    # left edge of a 200-column screen. Hand the size back to the
    # smallest attached client (the phone).
    tmux_run(["set-option", "-t", TMUX_SESSION, "window-size", "smallest"])
    tmux_run(["set-option", "-t", TMUX_SESSION, "aggressive-resize", "off"])
    log("tmux window size restored to smallest client (phone)")


def ensure_session():
    result = tmux_run(["ls"])
    if result.returncode == 0 and TMUX_SESSION in result.stdout:
        log("tmux session moviebox already running")
        return True
    log("starting tmux session moviebox")
    tmux_run(["new-session", "-d", "-s", TMUX_SESSION, "bash", os.path.join(BASE, "run-moviebox.sh")])
    time.sleep(4)
    result = tmux_run(["ls"])
    ok = result.returncode == 0 and TMUX_SESSION in result.stdout
    log("tmux session started: " + str(ok))
    return ok


def go_home():
    for attempt in range(4):
        text = capture()
        if "Search movies" in text and "Item 1 of" not in text:
            return True
        send_keys("Escape")
        time.sleep(1.5)
    return "Search movies" in capture()


PROVIDERS = ["MovieBox", "4KHDHub", "Dramachi", "CircleFTP (BDIX)", "DhakaFlix (BDIX)"]


def set_provider(name):
    """Switch the search provider by cycling Ctrl+P until [name] shows."""
    for _attempt in range(len(PROVIDERS) + 2):
        text = capture()
        if "[" + name.split(" (")[0] in text:  # TUI shows "[MovieBox · Ctrl+P]" - no ] right after the name ; BDIX uses the short label, so match the base name before " ("
            log("Search provider is " + name)
            return True
        send_keys("C-p")
        time.sleep(1.5)
    log("WARNING: could not switch search provider to " + name)
    return False


def providers_after(name):
    """Providers to try after `name`, in Ctrl+P cycle order, once each."""
    if name not in PROVIDERS:
        return list(PROVIDERS)
    i = PROVIDERS.index(name)
    return PROVIDERS[i + 1:] + PROVIDERS[:i]


def set_provider_moviebox():
    return set_provider("MovieBox")
def clear_search_box():
    send_keys(*(["BSpace"] * 60))
    time.sleep(1)


def wait_details(timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if stop_requested():
            return False
        text = capture()
        if "Seasons (" in text or "Audio (" in text:
            return True
        time.sleep(1)
    return False


def search_title(title, provider=None):
    for attempt in range(2):
        go_home()
        if provider:
            set_provider(provider)
        else:
            set_provider_moviebox()
        clear_search_box()
        send_text(title)
        time.sleep(2)
        send_keys("Enter")
        if wait_text("Item 1 of", 30):
            text = capture()
            if title[:12].lower() in text.lower():
                for open_try in range(3):
                    time.sleep(4)
                    send_keys("Enter")
                    if wait_details(8):
                        log("opened details for " + title)
                        return True
                    if "Item 1 of" not in capture():
                        log("left results screen without opening details")
                        break
                log("details did not open for " + title)
            else:
                log("first search result does not look like " + title)
        else:
            log("search for " + title + " returned no results (attempt " + str(attempt + 1) + ")")
    return False


def goto_episodes(season=1):
    ensure_window_size()
    deadline = time.time() + 20
    while time.time() < deadline:
        text = capture()
        if "Episodes (" in text:
            break
        time.sleep(2)
    else:
        log("could not reach the Episodes pane")
        return False
    for attempt in range(4):
        text = capture()
        ep = current_episode(text, season)
        if ep is not None and "[d] Download Episode" in " ".join(text.split()):
            log("Episodes pane focused (E" + str(ep) + ")")
            return True
        if "[d] Download Episode" in " ".join(text.split()):
            before = highlighted_episode(capture_esc())
            if before is not None:
                send_keys("Down")
                time.sleep(1)
                after = highlighted_episode(capture_esc())
                if after is not None and after != before:
                    send_keys("Up")
                    time.sleep(1)
                    log("Episodes pane focused (Down probe " + str(before) + " -> " + str(after) + ")")
                    return True
                send_keys("Up")
                time.sleep(1)
                moved = highlighted_episode(capture_esc())
                if moved is not None and moved != before:
                    send_keys("Down")
                    time.sleep(1)
                    log("Episodes pane focused (Up probe " + str(before) + " -> " + str(moved) + ")")
                    return True
        send_keys("Tab")
        time.sleep(2)
    text = capture()
    if "[d] Download Episode" in " ".join(text.split()) and highlighted_episode(capture_esc()) is not None:
        log("Episodes pane focused (key bar + highlighted episode)")
        return True
    log("could not reach the Episodes pane")
    return False
def current_episode(capture_text, season):
    info = pane_indicator(capture_text)
    if info is not None:
        label = info[1]
        if label.startswith("E") and label[1:].isdigit():
            return int(label[1:])
    ep = release_episode(capture_text, season)
    if ep is not None:
        return ep
    return None

def stream_size_mb(capture_text):
    for line in capture_text.splitlines():
        if "MB" in line and ("360p" in line or "480p" in line or "720p" in line or "1080p" in line):
            before = line.split("MB", 1)[0].replace(",", "")
            token = ""
            for ch in reversed(before):
                if ch.isdigit() or ch == ".":
                    token = ch + token
                elif token:
                    break
            try:
                return float(token)
            except Exception:
                continue
    return None


def capture_esc():
    # Same as capture() but keeps the terminal styling (SGR) codes, so the
    # caller can tell which row the app has highlighted (the selected row).
    try:
        result = tmux_run(["capture-pane", "-t", TMUX_SESSION, "-p", "-e"])
        return result.stdout
    except Exception:
        return ""


def highlighted_episode(text):
    """Episode number of the selected row in the Episodes pane, or None.

    The pane draws every episode row in the accent colour, so colour alone
    does not mark the selection: only the selected row is also bold. For
    each 'Episode N' token we look at the SGR codes in effect for that
    cell (the codes after the last reset on the line) and return the
    number when one of them turns bold on.
    """
    for line in text.split("\n"):
        for m in re.finditer(r"Episode\s+(\d+)", line):
            seg = line[: m.start()].split("\x1b[0m")[-1]
            bold = False
            for code in re.findall(r"\x1b\[([0-9;]*)m", seg):
                if "1" in code.split(";"):
                    bold = True
                    break
            if bold:
                return int(m.group(1))
    return None


def select_episode(ep, season):
    # The plain-text capture cannot say which episode is selected (the old
    # current_episode() reads None on this screen, which is why every
    # episode failed after the clamp-less relative moves marched the list
    # to the last row), so do not steer from it: clamp to the top of the
    # list, step down to the target, then verify the selection against the
    # styled capture (see highlighted_episode). This mirrors how
    # select_audio_track already navigates (Up clamp, then Down by index).
    text = capture()
    total = None
    m = re.search(r"Episodes\s*\(\s*(\d+)\s*\)", text)
    if m:
        total = int(m.group(1))
    clamp = total + 5 if total else 200
    for attempt in range(3):
        send_keys(*(["Up"] * clamp))
        time.sleep(1)
        if ep > 1:
            send_keys(*(["Down"] * (ep - 1)))
            time.sleep(2)
        cur = highlighted_episode(capture_esc())
        if cur == ep:
            return True
        if cur is None:
            # The styled readout is unavailable, but the clamp plus the
            # step-down is exact: the list starts at episode 1 and
            # clamps at the ends, so the target is selected.
            log("Episode " + str(ep) + ": selection could not be read back; trusting the clamp")
            return True
        log("Episode " + str(ep) + ": selection check saw " + str(cur) + "; retrying")
    return highlighted_episode(capture_esc()) == ep
def wait_streams(ep, timeout=25):
    tag = "S01" + ("%03d" % ep)
    end = time.time() + timeout
    while time.time() < end:
        if stop_requested():
            return False
        text = capture()
        if tag in text:
            return True
        if parse_streams(text):
            return True
        time.sleep(1)
    return "Streams:" in capture()


def handle_subtitle_popup():
    text = capture()
    if "subtitle" not in text.lower():
        return False
    time.sleep(1)
    text = capture()
    log("subtitle popup seen, choosing English subtitles automatically")
    lines = text.split(chr(10))
    hdr = None
    opts = 0
    eng = None
    nosub = None
    for i, ln in enumerate(lines):
        if hdr is None and "subtitles" in ln.lower():
            hdr = i
            continue
        if hdr is not None:
            cell = ln.strip().strip(chr(9474)).strip()
            if cell.startswith(">") or cell.startswith(chr(8744)):
                cell = cell[1:].strip()
            if cell and all(w.isalpha() for w in cell.split()):
                if cell.lower() == "no subtitles":
                    nosub = opts
                if cell.lower() == "english":
                    eng = opts
                    break
                opts += 1
    if eng is None:
        if nosub is not None:
            log("subtitle popup has no English option - choosing No subtitles")
            send_keys(*(["Up"] * 12))
            time.sleep(1)
            if nosub:
                send_keys(*(["Down"] * nosub))
                time.sleep(1)
            send_keys("Enter")
            time.sleep(1)
            return True
        log("subtitle popup has no English option - choosing the first option so the popup cannot block the download")
        send_keys(*(["Up"] * 12))
        time.sleep(1)
        send_keys("Enter")
        time.sleep(1)
        return True
    send_keys(*(["Up"] * 12))
    time.sleep(1)
    if eng:
        send_keys(*(["Down"] * eng))
        time.sleep(1)
    send_keys("Enter")
    time.sleep(1)
    return True

def episode_file(title, season, ep):
    sdir = os.path.join(series_dir(title), "Season " + str(season))
    for folder in [sdir, MEDIA]:
        try:
            for name in os.listdir(folder):
                if not is_episode_file(name):
                    continue
                parsed = parse_ep(name)
                if parsed and parsed[0] == season and parsed[1] == ep and title.lower() in name.lower():
                    return os.path.join(folder, name)
        except Exception:
            continue
    return None


def episode_part(title, season, ep):
    sdir = os.path.join(series_dir(title), "Season " + str(season))
    parts = []
    for folder in [sdir, MEDIA]:
        try:
            for name in os.listdir(folder):
                if ".part" in name.lower():
                    parsed = parse_ep(name)
                    if parsed and parsed[0] == season and parsed[1] == ep:
                        parts.append(os.path.join(folder, name))
        except Exception:
            continue
    return parts


def wait_for_episode(title, season, ep, timeout=300, state=None):
    deadline = time.time() + timeout
    last_size = -1
    last_change = time.time()
    first_seen = None
    while time.time() < deadline:
        if load_state().get("stop_requested"):
            kill_downloader(title, season, ep)
            return ("stopped", "stop requested")
        path = episode_file(title, season, ep)
        parts = episode_part(title, season, ep)
        if path and not parts:
            size = os.path.getsize(path)
            if first_seen is None:
                first_seen = time.time()
            if size == last_size and time.time() - first_seen >= 10:
                return ("done", path)
            last_size = size
        if parts:
            try:
                size = os.path.getsize(parts[0])
            except Exception:
                size = -1
            if size != last_size and size >= 0:
                last_size = size
                last_change = time.time()
            if time.time() - last_change > 150:
                return ("stall", ".part size unchanged for 150s")
        elif not path and time.time() - last_change > 120 and first_seen is None:
            return ("no_file", "no .part and no file appeared")
        time.sleep(1)
    return ("timeout", "no finished file within timeout")

def disk_guard_ok(title, season, est_bytes, label):
    free = disk_free_gb()
    est_gb = float(est_bytes) / float(1024 * 1024 * 1024)
    projected = free - est_gb
    ok = projected >= MIN_FREE_GB
    log("DISK GUARD [" + label + "]: free=" + ("%.2f" % free) + " GB est=" + ("%.3f" % est_gb) + " GB projected=" + ("%.2f" % projected) + " GB threshold=" + ("%.2f" % MIN_FREE_GB) + " GB -> " + ("OK" if ok else "STOP"))
    return ok


def fallback_ytdlp(title, season, ep):
    url = stream_url_from_cache(season, ep)
    if not url:
        log("FALLBACK unavailable for Episode " + str(ep) + ": no stream URL in cache")
        return False
    sdir = os.path.join(series_dir(title), "Season " + str(season))
    os.makedirs(sdir, exist_ok=True)
    out = os.path.join(sdir, title + " - S" + ("%02d" % season) + "E" + ("%02d" % ep) + ".mp4")
    log("FALLBACK yt-dlp for Episode " + str(ep) + ": fetching the app stream URL to " + out)
    try:
        result = subprocess.run(["yt-dlp", "-o", out, "-f", "best", "--retries", "5", "--socket-timeout", "30", url], capture_output=True, text=True, timeout=900)
        log("FALLBACK yt-dlp exit " + str(result.returncode) + ": " + result.stdout[-200:] + result.stderr[-200:])
    except Exception as exc:
        log("FALLBACK yt-dlp failed: " + str(exc))
        return False
    if os.path.exists(out) and os.path.getsize(out) > 1024 * 1024:
        log("FALLBACK landed Episode " + str(ep) + " (" + str(os.path.getsize(out)) + " bytes)")
        return True
    return False


def probe_duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path], capture_output=True, text=True, timeout=60)
        return float(out.stdout.strip())
    except Exception:
        return None


def _srt_seconds(text):
    parts = text.replace(",", ".").split(":")
    try:
        return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
    except Exception:
        return 0.0


def subtitle_end_seconds(title, season, ep):
    try:
        sdir = os.path.join(series_dir(title), "Season " + str(season))
        for name in os.listdir(sdir):
            if not name.lower().endswith(".srt"):
                continue
            parsed = parse_ep(name)
            if not parsed or parsed[0] != season or parsed[1] != ep:
                continue
            if title.lower() not in name.lower():
                continue
            last = 0.0
            with open(os.path.join(sdir, name), encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    m = re.search("([0-9][0-9]:[0-9][0-9]:[0-9][0-9][,.][0-9]+) *--> *([0-9][0-9]:[0-9][0-9]:[0-9][0-9][,.][0-9]+)", line)
                    if m:
                        last = max(last, _srt_seconds(m.group(2)))
            return last if last > 0 else None
    except Exception:
        pass
    return None


def reference_duration(title, season, ep):
    sub = subtitle_end_seconds(title, season, ep)
    if sub:
        return sub, "subtitles"
    try:
        durations = []
        for name in os.listdir(MEDIA):
            if not is_episode_file(name):
                continue
            parsed = parse_ep(name)
            if not parsed or parsed[0] != season or parsed[1] == ep:
                continue
            if title.lower() not in name.lower():
                continue
            dur = probe_duration(os.path.join(MEDIA, name))
            if dur:
                durations.append(dur)
        if durations:
            durations.sort()
            return durations[len(durations) // 2], "sibling episodes"
    except Exception:
        pass
    return None, None


def media_duration_ok(title, season, ep, path):
    dur = probe_duration(path)
    ref, ref_kind = reference_duration(title, season, ep)
    if dur is None:
        log("Episode " + str(ep) + ": duration check skipped (ffprobe unavailable)")
        return True
    if ref:
        log("Episode " + str(ep) + ": media duration " + str(round(dur, 1)) + "s, " + ref_kind + " end " + str(round(ref, 1)) + "s")
    else:
        log("Episode " + str(ep) + ": media duration " + str(round(dur, 1)) + "s (no reference duration)")
    if ref and dur < ref - 120 and dur < 0.8 * ref:
        log("Episode " + str(ep) + ": TRUNCATED " + str(round(dur, 1)) + "s vs " + ref_kind + " ending " + str(round(ref, 1)) + "s - not accepting as done")
        return False
    return True


def wait_for_media(title, season, ep, timeout=150):
    """Wait for the episode file in media. Returns a status string:
    "ok" (full file present), "truncated" (file present but cut short),
    "missing" (no file within the timeout) or "stopped" (user stopped)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if load_state().get("stop_requested"):
            return "stopped"
        path = episode_file(title, season, ep)
        if path and path.startswith(MEDIA):
            if not media_duration_ok(title, season, ep, path):
                return "truncated"
            log("Episode " + str(ep) + " is in media: " + path)
            return "ok"
        time.sleep(1)
    log("Episode " + str(ep) + " not seen in media after " + str(timeout) + "s (sync/pack may still be working)")
    return "missing"
def stop_requested():
    return load_state().get("stop_requested", False)


def run_batch(title, season, count, language="hindi"):
    previous = load_state() or {}
    provider = previous.get("provider") or PROVIDERS[0]
    all_mode = str(count).lower() == "all"
    want = 500 if all_mode else int(count)
    known = known_episodes(title, season)
    state = {"state": "running", "title": title, "season": season, "count": ("all" if all_mode else want), "language": language, "targets": [], "current": None, "done": [], "failed": [], "skipped": sorted(list(known.keys())), "skipped_lang": [], "message": "Starting", "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "stop_requested": False, "provider": provider}
    state["last_skip"] = ""
    save_state(state)
    log("BATCH START " + title + " Season " + str(season) + " count=" + str(count) + " already have: " + str(sorted(list(known.keys()))) + " language=" + language)
    targets = []
    ep = 1
    while len(targets) < want and ep <= 600:
        if ep not in known:
            targets.append(ep)
        ep = ep + 1
    if not all_mode:
        state["targets"] = targets
    save_state(state)
    avg = avg_episode_bytes(title, season)
    est0 = avg if avg else DEFAULT_EST_BYTES
    if not disk_guard_ok(title, season, est0, "start"):
        state["state"] = "idle"
        state["message"] = "Disk guard stopped the batch before starting: not enough free space for the next episode."
        save_state(state)
        log("BATCH STOPPED by disk guard before starting")
        return
    if not ensure_session():
        state["state"] = "idle"
        state["message"] = "Could not start the MovieBox app tmux session."
        save_state(state)
        return
    if not search_title(title, provider=provider):
        state["state"] = "idle"
        state["message"] = "Could not open the series in the app: search failed for " + title
        save_state(state)
        return
    lang_result = apply_language(language, title, season)
    if lang_result == "unavailable":
        state["state"] = "idle"
        state["current"] = None
        state["skipped_lang"] = list(targets)
        state["message"] = "Chosen language not available for this title - skipped " + str(len(targets)) + " episode(s)."
        save_state(state)
        log("BATCH END chosen language not available - skipped")
        return
    if not ensure_window_size():
        state["state"] = "idle"
        state["message"] = "Could not get a wide enough app window for the Episodes pane."
        save_state(state)
        log("BATCH END app window too narrow for the Episodes pane")
        return
    prelude_ep = targets[0] if targets else 1
    audio_result = confirm_prelude_audio(language, prelude_ep, season)
    if audio_result == "unavailable":
        state["state"] = "idle"
        state["current"] = None
        state["skipped_lang"] = list(targets)
        state["message"] = "Chosen language not available for this title - skipped " + str(len(targets)) + " episode(s)."
        save_state(state)
        log("BATCH END chosen language not available - skipped")
        return
    if audio_result != "ok":
        audio_result = confirm_prelude_audio(language, prelude_ep, season)
    if audio_result != "ok":
        state["state"] = "idle"
        state["message"] = "Could not confirm " + ("Hindi" if language == "hindi" else "English") + " audio streams in the prelude."
        save_state(state)
        log("BATCH END prelude could not confirm audio streams")
        return
    if not goto_episodes(season):
        state["state"] = "idle"
        state["message"] = "Could not reach the Episodes pane in the app."
        save_state(state)
        return
    keepalive_pulse()
    last_alive = time.time()
    consecutive_failures = 0
    work = list(targets)
    index = 0
    while True:
        if all_mode:
            if index >= len(work):
                current_known = known_episodes(title, season)
                nxt = 1
                while nxt in current_known or nxt in state["done"]:
                    nxt = nxt + 1
                if nxt > 600:
                    break
                work.append(nxt)
            ep = work[index]
        else:
            if index >= len(work):
                break
            ep = work[index]
        index = index + 1
        if stop_requested():
            break
        if ep in known_episodes(title, season):
            if ep not in state["skipped"]:
                state["skipped"].append(ep)
            log("Episode " + str(ep) + " already on disk - skipped")
            state["last_skip"] = "Episode " + str(ep) + " already on disk - skipped"
            save_state(state)
            continue
        state["current"] = ep
        save_state(state)
        # Six-step flow, one episode, every provider in turn: Hindi ->
        # Episodes pane -> select episode -> press download -> wait for
        # the file on disk. A provider that lands a cut file loses that
        # file (and its raw stream parts) and the next provider is tried.
        # Each provider is tried at most once per episode.
        done_ep = False
        lang_skip = False
        fail_reason = ""
        stopped = False
        all_lang_failed = True
        for prov in [provider] + providers_after(provider):
            if stop_requested():
                stopped = True
                break
            if prov != provider:
                go_home()
                if not search_title(title, provider=prov):
                    log("Episode " + str(ep) + ": search failed on " + prov)
                    fail_reason = "search failed on " + prov
                    all_lang_failed = False
                    continue
                lang_result = apply_language(language, title, season)
                if lang_result == "unavailable":
                    log("Episode " + str(ep) + ": " + language + " not offered on " + prov)
                    fail_reason = language + " not offered on " + prov
                    continue
                provider = prov
            if not goto_episodes(season):
                log("Episode " + str(ep) + ": " + prov + " - could not reach the Episodes pane")
                fail_reason = "could not reach the Episodes pane on " + prov
                all_lang_failed = False
                continue
            log("Episode " + str(ep) + ": selecting on " + prov)
            if not select_episode(ep, season):
                log("Episode " + str(ep) + ": " + prov + " - could not select it")
                fail_reason = "could not select episode on " + prov
                all_lang_failed = False
                continue
            audio = select_audio_track(language, ep)
            if stop_requested():
                stopped = True
                break
            if audio in ("none", "unavailable"):
                log("Episode " + str(ep) + ": " + prov + " - " + language + " audio not offered; last skip: " + str(state.get("last_skip")))
                fail_reason = language + " audio not offered on " + prov
                continue
            # Focus must be back on the Episodes pane for "d": choosing the
            # audio track leaves focus in the Audio pane, where Download
            # has no key, so the press was swallowed. goto_episodes()
            # re-focuses the pane without moving the selection.
            if not goto_episodes(season):
                log("Episode " + str(ep) + ": " + prov + " - could not re-focus the Episodes pane")
                fail_reason = "could not re-focus the Episodes pane on " + prov
                all_lang_failed = False
                continue
            log("Episode " + str(ep) + ": pressing download on " + prov)
            send_keys("d")
            time.sleep(3)
            popup_lang_missing = False
            if handle_language_popup(language) == "unavailable":
                popup_lang_missing = True
            else:
                handle_subtitle_popup()
            if popup_lang_missing:
                log("Episode " + str(ep) + ": " + prov + " - " + language + " not available in the download prompt")
                fail_reason = language + " not available in the download prompt on " + prov
                continue
            all_lang_failed = False
            # Some providers open a Streams pane on "d" instead of starting
            # the download (4KHDHub): choose the best stream and start it.
            if wait_streams(ep, timeout=5):
                best = choose_best_stream(ep, season, language)
                if best is None:
                    log("Episode " + str(ep) + ": streams pane offered no rows - waiting for the file")
                else:
                    rows = parse_streams(capture())
                    idx = None
                    for i, s in enumerate(rows):
                        if s == best:
                            idx = i
                            break
                    if idx is None:
                        for i, s in enumerate(rows):
                            if s[2] == best[2]:
                                idx = i
                                break
                    if idx is None:
                        log("Episode " + str(ep) + ": best stream is not in the current rows on " + prov)
                        fail_reason = "best stream not listed on " + prov
                        all_lang_failed = False
                        continue
                    if idx > 0:
                        send_keys(*(["Down"] * idx))
                        time.sleep(1)
                    send_keys("Enter")
                    time.sleep(3)
                    if handle_language_popup(language) == "unavailable":
                        log("Episode " + str(ep) + ": " + prov + " - " + language + " not available in the download prompt")
                        fail_reason = language + " not available in the download prompt on " + prov
                        all_lang_failed = True
                        continue
                    handle_subtitle_popup()
            status = wait_for_media(title, season, ep, timeout=300)
            if status == "ok":
                done_ep = True
                state["provider"] = prov
                provider = prov
                break
            if status == "stopped":
                stopped = True
                break
            if status == "truncated":
                cut = episode_file(title, season, ep)
                if cut and cut.startswith(MEDIA):
                    try:
                        os.remove(cut)
                        log("Episode " + str(ep) + ": removed cut file " + cut)
                    except Exception:
                        pass
                    for raw_name in os.listdir(MEDIA):
                        low = raw_name.lower()
                        if parse_ep(raw_name) == (season, ep) and title.lower() in low and (".f0." in low or ".f1." in low or ".f2." in low or ".f3." in low):
                            try:
                                os.remove(os.path.join(MEDIA, raw_name))
                                log("Episode " + str(ep) + ": removed cut stream part " + raw_name)
                            except Exception:
                                pass
                log("Episode " + str(ep) + ": " + prov + " delivered a cut file; trying the next provider")
                fail_reason = "cut file on " + prov
                continue
            log("Episode " + str(ep) + ": file did not land in media on " + prov)
            fail_reason = "file did not land on " + prov
        if stopped:
            state["current"] = None
            save_state(state)
            break
        if not done_ep and all_lang_failed:
            lang_skip = True
        if not done_ep and not lang_skip and fail_reason:
            state["message"] = "Episode " + str(ep) + " FAILED: " + fail_reason
            save_state(state)
        if lang_skip:
            state["skipped_lang"].append(ep)
            state["last_skip"] = skip_reason(ep, language)
            state["current"] = None
            save_state(state)
            continue
        if done_ep:
            state["done"].append(ep)
            consecutive_failures = 0
            log("Episode " + str(ep) + ": DONE")
        else:
            state["failed"].append(ep)
            consecutive_failures = consecutive_failures + 1
            log("Episode " + str(ep) + ": FAILED" + (" - " + fail_reason if fail_reason else ""))
        state["current"] = None
        save_state(state)
        if time.time() - last_alive > 280:
            keepalive_pulse()
            last_alive = time.time()
        if all_mode and consecutive_failures >= 2:
            log("two consecutive failures in all mode - assuming end of season")
            break
    keepalive_pulse()
    state["state"] = "idle"
    state["current"] = None
    if stop_requested():
        state["message"] = "Stopped by user after " + str(len(state["done"])) + " done, " + str(len(state["failed"])) + " failed."
    elif state["failed"]:
        state["message"] = "Finished with failures: " + str(len(state["done"])) + " done, " + str(len(state["failed"])) + " failed (" + str(state["failed"]) + ")."
    else:
        _sk=state.get("skipped_lang") or [];_ln=("English"+chr(32)+"dub") if state.get("language","hindi")=="english" else "Hindi";_sp=chr(32);_em=chr(8212);_who=("Episode"+_sp+str(_sk[0])) if len(_sk)==1 else ("Episodes"+_sp+(chr(44)+_sp).join(str(x) for x in _sk));_sr=(_who+_sp+"skipped"+_sp+_em+_sp+_ln+_sp+"is"+_sp+"not"+_sp+"available"+_sp+"for"+_sp+"this"+_sp+"title.") if _sk else "";_fin="Finished:"+_sp+str(len(state["done"]))+_sp+"episode(s)"+_sp+"downloaded.";state["message"]=(_fin+_sp+_sr) if state["done"] and _sr else (_fin if state["done"] else (_sr if _sr else _fin))
    save_state(state)
    log("BATCH END " + state["message"])


def main():
    if len(sys.argv) < 2:
        print("usage: batch.py run <title> <season> <count|all> | batch.py stop")
        return
    if sys.argv[1] == "stop":
        st = load_state()
        st["stop_requested"] = True
        save_state(st)
        log("stop requested")
        return
    if sys.argv[1] == "run":
        title = sys.argv[2]
        season = int(sys.argv[3])
        count = sys.argv[4] if len(sys.argv) > 4 else "5"
        language = sys.argv[5] if len(sys.argv) > 5 else "hindi"
        try:
         run_batch(title, season, count, language)
        except Exception as _e:
         log("BATCH CRASH " + str(_e))
         try:
          _st=load_state()
          _st["state"]="stopped"
          _st["current"]=None
          _st["message"]="Batch crashed: " + str(_e) + " - stopped."
          save_state(_st)
         except Exception:
          pass
        return
    if sys.argv[1] == "known":
        print(known_episodes(sys.argv[2], int(sys.argv[3])))
        return

LANG_NAMES = ["Hindi", "English", "Japanese", "Original", "Tamil", "Telugu", "Malayalam", "Kannada", "Bengali", "Marathi", "Punjabi", "Gujarati", "Spanish", "Portuguese", "French", "German", "Korean", "Chinese", "Russian", "Arabic", "English dub"]


def flat(text):
    return text.replace(chr(10), " ")


def episodes_pane_on(text):
    info = pane_indicator(text)
    if info is None:
        return False
    label = info[1]
    return label.startswith("E") and label[1:].isdigit()

def streams_pane_on(text):
    return "[Enter] Play" in " ".join(text.split())

def breadcrumb_episode(text):
    for line in text.split(chr(10)):
        if chr(8250) not in line:
            continue
        for part in line.split(chr(8250)):
            t = part.strip()
            if t.startswith("E") and t[1:].isdigit():
                return int(t[1:])
    return None

def parse_streams(text):
    out = []
    for line in text.split(chr(10)):
        clean = line.strip()
        clean = clean.replace(chr(9474), " ").replace(chr(9475), " ")
        if clean.startswith(">") or clean.startswith(chr(8744)):
            clean = clean[1:].strip()
        parts = clean.split()
        if len(parts) < 2:
            continue
        first = parts[0]
        res = 0
        if first.endswith("p") and first[:-1].isdigit():
            res = int(first[:-1])
        elif first == "4K" or first == "2160p":
            res = 2160
        else:
            continue
        size = 0.0
        unit = ""
        num = ""
        second = parts[1]
        if second.endswith("MB") or second.endswith("GB") or second.endswith("KB"):
            num = second[:-2]
            unit = second[-2:]
        elif len(parts) > 2 and (parts[2] == "MB" or parts[2] == "GB" or parts[2] == "KB"):
            num = second
            unit = parts[2]
        else:
            continue
        try:
            size = float(num)
        except Exception:
            continue
        if unit == "GB":
            size = size * 1024.0
        elif unit == "KB":
            size = size / 1024.0
        label = first + " " + second
        if unit and not second.endswith(unit):
            label = first + " " + second + " " + unit
        if second.endswith(unit):
            release = " ".join(parts[2:])
        else:
            release = " ".join(parts[3:])
        out.append((res, size, label, release))
    return out

def language_rows(text):
    rows = []
    for line in text.split(chr(10)):
        clean = line.strip()
        if clean.startswith(chr(9474)):
            clean = clean[1:].strip()
        if clean.startswith(">") or clean.startswith(chr(8744)):
            clean = clean[1:].strip()
        if clean.startswith("*") or clean.startswith("-"):
            clean = clean[1:].strip()
        for name in LANG_NAMES:
            if clean == name or clean.startswith(name + " ") or clean.startswith(name + "("):
                rows.append(name)
                break
    return rows

def choose_best_stream(ep, season, language="hindi"):
    text = capture()
    streams = parse_streams(text)
    if not streams:
        log("Episode " + str(ep) + ": no stream rows visible - using the episode default")
        return None
    best = streams[0]
    for s in streams:
        if s[0] > best[0] or (s[0] == best[0] and s[1] > best[1]):
            best = s
    labels = []
    for s in streams:
        labels.append(s[2])
    log("Episode " + str(ep) + ": streams offered: " + ", ".join(labels) + " - best is " + best[2])
    want = "Hindi" if language == "hindi" else "English"
    matching = []
    for s in streams:
        rel = s[3] if len(s) > 3 else ""
        if want.lower() in rel.lower():
            matching.append(s)
    if matching:
        streams = matching
        best = streams[0]
        for s in streams:
            if s[0] > best[0] or (s[0] == best[0] and s[1] > best[1]):
                best = s
        log("Episode " + str(ep) + ": " + want + " streams: " + ", ".join([s[2] for s in streams]) + " - best is " + best[2])
    else:
        audio_offers = []
        for ln in text.split(chr(10)):
            if "Audio:" in ln:
                for name in LANG_NAMES:
                    if name in ln and name not in audio_offers:
                        audio_offers.append(name)
        for name in language_rows(text):
            if name not in audio_offers:
                audio_offers.append(name)
        if want not in audio_offers and not (want == "English" and "English dub" in audio_offers):
            log("Episode " + str(ep) + ": no " + want + " stream offered - chosen language not available")
            return "NO_LANG"
        log("Episode " + str(ep) + ": " + want + " offered by the app audio choice - best stream is " + best[2])
    if len(streams) == 1:
        log("Episode " + str(ep) + ": only one stream offered - using it")
        return best
    for attempt in range(6):
        if streams_pane_on(capture()):
            break
        send_keys("Tab")
        time.sleep(1.5)
    if not streams_pane_on(capture()):
        log("Episode " + str(ep) + ": could not reach the Streams pane - using the episode default")
        goto_episodes(season)
        return None
    rows = parse_streams(capture())
    best_idx = None
    for i, row in enumerate(rows):
        if row[2] == best[2] and (len(row) < 4 or len(best) < 4 or row[3] == best[3]):
            best_idx = i
            break
    if best_idx is None:
        log("Episode " + str(ep) + ": best stream row vanished - using the episode default")
        goto_episodes(season)
        return None
    send_keys(*(["Up"] * 12))
    time.sleep(1)
    if best_idx > 0:
        send_keys(*(["Down"] * best_idx))
        time.sleep(1)
    text2 = capture()
    marked = []
    for ln in text2.split(chr(10)):
        st = ln.strip()
        if st.startswith(">") or st.startswith(chr(8744)):
            marked.append(st)
    ok = False
    for ln in marked:
        if best[2].split(" ")[0] in ln:
            ok = True
    if ok:
        log("Episode " + str(ep) + ": selected best stream " + best[2])
        return best
    log("Episode " + str(ep) + ": could not confirm the best stream row - using the episode default")
    goto_episodes(season)
    return None

def kill_downloader(title, season, ep):
    tags = []
    tags.append("S" + ("%02d" % season) + "E" + ("%02d" % ep))
    tags.append("S" + ("%02d" % season) + "E" + ("%03d" % ep))
    tags.append("S" + str(season) + "E" + str(ep))
    killed = False
    try:
        out = subprocess.run(["pgrep", "-af", "yt-dlp"], capture_output=True, text=True, timeout=10)
        lines = (out.stdout or "").split(chr(10))
    except Exception:
        return False
    for line in lines:
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        cmd = parts[1]
        hit = False
        for tag in tags:
            if tag in cmd:
                hit = True
        if not hit:
            continue
        try:
            pid = int(parts[0])
        except Exception:
            continue
        try:
            subprocess.run(["pkill", "-TERM", "-P", str(pid)], capture_output=True, timeout=5)
        except Exception:
            pass
        try:
            os.kill(pid, 15)
        except Exception:
            pass
        log("stop: terminating downloader pid " + str(pid) + " for Episode " + str(ep))
        killed = True
    if killed:
        time.sleep(1)
        try:
            out2 = subprocess.run(["pgrep", "-af", "yt-dlp"], capture_output=True, text=True, timeout=10)
            lines2 = (out2.stdout or "").split(chr(10))
        except Exception:
            lines2 = []
        for line in lines2:
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            cmd = parts[1]
            hit = False
            for tag in tags:
                if tag in cmd:
                    hit = True
            if not hit:
                continue
            try:
                os.kill(int(parts[0]), 9)
            except Exception:
                pass
    return killed

def select_named_row(text, target):
    lines = text.split(chr(10))
    sel = None
    tgt = None
    for i, ln in enumerate(lines):
        clean = ln.strip()
        marked = clean.startswith(">") or clean.startswith(chr(8744))
        if marked:
            clean = clean[1:].strip()
        if marked:
            sel = i
        if clean == target or clean.startswith(target + " ") or clean.startswith(target + "("):
            tgt = i
    if tgt is None:
        return False
    if sel is None:
        send_keys(*(["Up"] * 8))
        time.sleep(1)
        sel = 0
    moves = tgt - sel
    if moves > 0:
        send_keys(*(["Down"] * moves))
    elif moves < 0:
        send_keys(*(["Up"] * (-moves)))
    time.sleep(1)
    return True


def audio_pane_on(text):
    return "[Enter] Select [Tab] Streams" in " ".join(text.split())


def select_audio_track(language, ep):
    want = "Hindi" if language == "hindi" else "English"
    for _ in range(6):
        text = capture()
        if audio_pane_on(text):
            break
        send_keys("Tab")
        time.sleep(1.5)
    else:
        log("Episode " + str(ep) + ": could not reach the Audio pane")
        return "none"
    text = capture()
    rows = language_rows(text)
    if len(rows) < 2:
        log("Episode " + str(ep) + ": no audio track choice offered")
        return "none"
    if want not in rows and not (want == "English" and "English dub" in rows):
        log("Episode " + str(ep) + ": chosen language " + want + " not offered; offered: " + ", ".join(rows))
        return "unavailable"
    if want == "English" and "English" not in rows and "English dub" in rows:
        want = "English dub"
    idx = rows.index(want)
    send_keys(*(["Up"] * 12))
    time.sleep(1)
    if idx > 0:
        send_keys(*(["Down"] * idx))
        time.sleep(1)
    send_keys("Enter")
    time.sleep(1)
    after = capture()
    for ln in after.split(chr(10)):
        if "Audio:" in ln and want in ln:
            log("Episode " + str(ep) + ": audio track set to " + want)
            return "ok"
    log("Episode " + str(ep) + ": audio track chosen (" + want + ") but not shown on screen")
    return "unknown"


def confirm_prelude_audio(language, ep, season):
    # Prelude check: explicitly select the requested audio track on the
    # Audio pane, press Enter, wait for the Streams pane to load for the
    # episode currently highlighted in the app, and confirm real stream
    # rows are present. Returns ok when the audio track is selected and
    # streams are loaded, unavailable when the language is not offered,
    # or unknown when streams never loaded.
    want = "Hindi" if language == "hindi" else "English"
    result = select_audio_track(language, ep)
    if result == "unavailable":
        return "unavailable"
    if result == "none":
        return "unknown"
    deadline = time.time() + 30
    while time.time() < deadline:
        if stop_requested():
            return "unknown"
        rows = parse_streams(capture())
        if rows:
            log("prelude: audio set to " + want + " - " + str(len(rows)) + " streams loaded")
            return "ok"
        time.sleep(2)
    log("prelude: audio " + want + " selected but no streams loaded in 30s")
    return "unknown"

def skip_reason(ep, language):
    ln = "English dub" if language == "english" else "Hindi"
    return "Episode " + str(ep) + " skipped " + chr(8212) + " " + ln + " is not available for this title."


def apply_language(language, title, season):
    want = "Hindi" if language == "hindi" else "English"
    for attempt in range(5):
        text = capture()
        rows = language_rows(text)
        if len(rows) >= 2:
            if want in rows or (want == "English" and "English dub" in rows):
                if want == "English" and "English" not in rows and "English dub" in rows:
                    want = "English dub"
                if select_named_row(text, want):
                    send_keys("Enter")
                    time.sleep(1)
                    after = capture()
                    verified = False
                    for ln in after.split(chr(10)):
                        if "Audio:" in ln and want in ln:
                            verified = True
                    if verified:
                        log("language set to " + want + " for " + title)
                    else:
                        log("language chosen (" + want + ") for " + title + " (not verified on screen)")
                    return "ok"
                return "unknown"
            log("chosen language " + want + " not offered for " + title + "; offered: " + ", ".join(rows))
            return "unavailable"
        if attempt < 4:
            send_keys("Tab")
            time.sleep(1.5)
    log("no language choice offered for " + title + " (single track or no Languages pane)")
    return "none"


def handle_language_popup(language):
    text = capture()
    low = text.lower()
    if "subtitle" in low:
        return "none"
    if "download episode" in flat(text):
        return "none"
    if "language" not in low and "audio" not in low:
        return "none"
    rows = language_rows(text)
    if not rows:
        return "none"
    want = "Hindi" if language == "hindi" else "English"
    if want not in rows:
        if want == "English" and "English dub" in rows:
            want = "English dub"
        else:
            log("language popup: chosen language " + want + " not offered; offered: " + ", ".join(rows))
            send_keys("Escape")
            time.sleep(1)
            return "unavailable"
    if select_named_row(text, want):
        send_keys("Enter")
        time.sleep(1)
        return "ok"
    return "unknown"


DOT = chr(183)


def pane_indicator(text):
    for line in text.split(chr(10)):
        s = line.strip()
        if "/" not in s:
            continue
        t = s.replace(DOT, " ").replace(chr(8226), " ").replace(chr(8250), " ")
        parts = t.split()
        if not parts:
            continue
        last = parts[-1]
        if "/" not in last:
            continue
        a, b = last.split("/", 1)
        if not a.isdigit() or not b.isdigit():
            continue
        label = " ".join(parts[:-1])
        return (int(a), label)
    return None


def release_episode(text, season):
    tag = "S" + ("%02d" % season) + "E"
    lines = text.split(chr(10))
    start = None
    for i, ln in enumerate(lines):
        if "Streams (" in ln:
            start = i
            break
    if start is None:
        return None
    for ln in lines[start + 1:]:
        if tag in ln:
            j = ln.find(tag) + len(tag)
            num = ""
            while j < len(ln) and ln[j].isdigit():
                num = num + ln[j]
                j = j + 1
            if num:
                return int(num)
    return None


def check_language(ep, season, language, title):
    want = "Hindi" if language == "hindi" else "English"
    text = capture()
    offered = []
    lines = text.split(chr(10))
    for ln in lines:
        if "Audio:" in ln:
            for name in LANG_NAMES:
                if name in ln and name not in offered:
                    offered.append(name)
    start = None
    for i, ln in enumerate(lines):
        if "Streams (" in ln:
            start = i
            break
    if start is not None:
        for ln in lines[start + 1:]:
            low = ln.lower()
            for name in LANG_NAMES:
                if name.lower() in low and name not in offered:
                    offered.append(name)
    for name in language_rows(text):
        if name not in offered:
            offered.append(name)
    if want in offered or (want == "English" and "English dub" in offered):
        log("Episode " + str(ep) + ": language " + want + " offered (" + ", ".join(offered) + ")")
        return "ok"
    if offered:
        log("Episode " + str(ep) + ": chosen language " + want + " not offered; offered: " + ", ".join(offered))
        return "unavailable"
    log("Episode " + str(ep) + ": language of the offered release is not labelled - cannot verify " + want + " - not downloading")
    return "unavailable"

if __name__ == "__main__":
    try:
        main()
    finally:
        restore_phone_size()



