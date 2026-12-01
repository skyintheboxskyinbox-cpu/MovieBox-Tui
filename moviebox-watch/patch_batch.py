import sys

path = "server.py"
text = open(path, encoding="utf-8").read()
if "/api/batch/status" in text:
    print("ALREADY PATCHED")
    sys.exit(0)
q = chr(34)
anchor_get = "    if u.path==" + q + "/api/request" + q + ":"
anchor_post = "    if u.path==" + q + "/api/key" + q + ":"
if anchor_get not in text:
    print("GET ANCHOR NOT FOUND")
    sys.exit(1)
if anchor_post not in text:
    print("POST ANCHOR NOT FOUND")
    sys.exit(1)
get_block = open("batch_get.txt", encoding="utf-8").read()
post_block = open("batch_post.txt", encoding="utf-8").read()
text = text.replace(anchor_get, get_block + anchor_get, 1)
text = text.replace(anchor_post, post_block + anchor_post, 1)
open(path, "w", encoding="utf-8").write(text)
print("PATCHED OK")
