import batch
import time
print("session:", batch.ensure_session())
print("search:", batch.search_title("Dragon Ball Super"))
print("goto:", batch.goto_episodes())
print("select5:", batch.select_episode(5, 1))
print("streams:", batch.wait_streams(5, timeout=25))
time.sleep(2)
cap = batch.capture()
for line in cap.split(chr(10)):
    print(repr(line))
