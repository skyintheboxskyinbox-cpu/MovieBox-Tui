from contextlib import suppress
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from batch import known_episodes, restore_phone_size
ROOT=os.path.dirname(os.path.abspath(__file__))
STATE=os.path.join(ROOT, "batch-state.json")
def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"state": "idle"}
def save(st):
    tmp=STATE+".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)
def alive():
    try:
        r=subprocess.run(["pgrep", "-f", "batch.py run"], capture_output=True, text=True, timeout=5)
        return bool((r.stdout or "").strip())
    except Exception:
        return False
def pidalive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False
def reconcile(st):
    if st.get("state") != "running":
        return st, False
    if alive() or pidalive(st.get("pid")):
        return st, False
    d=set(known_episodes(st.get("title", ""), st.get("season", 1)).keys())
    tg=st.get("targets") or []
    st["done"]=sorted(set(st.get("done") or []) | (set(tg) & d))
    st["skipped"]=sorted(set(st.get("skipped") or []) | (set(range(1, min(tg) if tg else 1)) & d))
    st["ready"]=len(d)
    st["ready_eps"]=sorted(d)
    st["state"]="stopped"
    st["current"]=None
    st["message"]="Batch ended unexpectedly - stopped. " + str(len(st["done"])) + " of " + str(len(tg)) + " new done; " + str(len(d)) + " ready on disk."
    st["updated_at"]=time.strftime("%Y-%m-%d %H:%M:%S")
    return st, True
def killnow(st):
    import signal
    pid=st.get("pid")
    try:
        if pid:
            os.kill(int(pid), signal.SIGTERM)
    except Exception:
        pass
    subprocess.run(["pkill", "-TERM", "-f", "batch.py run"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i in range(30):
        if not alive() and not pidalive(pid):
            break
        time.sleep(0.1)
    if alive() or pidalive(pid):
        try:
            if pid:
                os.kill(int(pid), signal.SIGKILL)
        except Exception:
            pass
        subprocess.run(["pkill", "-KILL", "-f", "batch.py run"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["pkill", "-TERM", "-f", "yt-dlp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    d=set(known_episodes(st.get("title", ""), st.get("season", 1)).keys())
    tg=st.get("targets") or []
    st["done"]=sorted(set(st.get("done") or []) | (set(tg) & d))
    st["ready"]=len(d)
    st["ready_eps"]=sorted(d)
    st["state"]="stopped"
    st["current"]=None
    st["message"]="Stopped by user - " + str(len(st["done"])) + " of " + str(len(tg)) + " new episodes done."
    st["updated_at"]=time.strftime("%Y-%m-%d %H:%M:%S")
    # STOP PATH: restore phone size here; the killed batch cannot do it itself.
    with suppress(Exception): restore_phone_size()
    return st
if __name__ == "__main__":
    mode=sys.argv[1] if len(sys.argv) > 1 else "reconcile"
    st=load()
    if mode == "stop":
        st["stop_requested"]=True
        st=killnow(st)
        # STOP PATH: restore again synchronously, even if killnow raised.
        with suppress(Exception): restore_phone_size()
        save(st)
        print("stopped")
    else:
        st, ch=reconcile(st)
        if ch:
            save(st)
            print("reconciled stopped")
        else:
            print("no change " + str(st.get("state")))
