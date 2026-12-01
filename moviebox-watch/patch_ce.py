src = open("batch.py").read()
new = """def current_episode(capture_text, season):
    # The app header breadcrumb shows the selected episode (S1, then E4, then Streams: 1).
    # The tick mark on an episode line means it is already downloaded, not selected.
    for line in capture_text.split(chr(10)):
        if ("S" + str(season) in line) and (chr(8250) in line) and ("Streams" in line):
            for part in line.split(chr(8250)):
                text = part.strip()
                if text.startswith("E") and text[1:].isdigit():
                    return int(text[1:])
    return None

"""
count = 0
pos = 0
while True:
    start = src.find("def current_episode(capture_text, season):", pos)
    if start < 0:
        break
    end1 = src.find(chr(10) + "def ", start + 10)
    end2 = src.find(chr(10) + "if ", start + 10)
    ends = [e for e in [end1, end2] if e > 0]
    end = min(ends) + 1 if ends else len(src)
    src = src[:start] + new + src[end:]
    count = count + 1
    pos = start + len(new)
open("batch.py", "w").write(src)
print("patched", count)
