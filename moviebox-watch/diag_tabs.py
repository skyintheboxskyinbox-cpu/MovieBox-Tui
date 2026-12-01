import batch
import time
print("pane:", batch.tmux_run(["display-message", "-p", "-t", "moviebox", "#{pane_width}x#{pane_height}"]))
for i in range(5):
    batch.send_keys("Tab")
    time.sleep(2)
    cap = batch.capture()
    print("--- tab", i + 1, "---")
    for line in cap.split(chr(10)):
        if "Download" in line or "Episodes (" in line or "Seasons (" in line or "Streams (" in line or chr(8250) in line:
            print(repr(line))
