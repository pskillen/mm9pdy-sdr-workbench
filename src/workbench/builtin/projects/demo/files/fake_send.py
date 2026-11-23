"""A demo action that pretends to send: it prints one line every half second for about twelve seconds.

Receive only: it opens no radio and sends nothing, so the demo can show an action's clock, cue and output on any
machine. `--overs N` is how many pretend transmissions it reports (each one takes about four seconds).
"""

import argparse
import time

parser = argparse.ArgumentParser()
parser.add_argument("--overs", type=int, default=3)
options = parser.parse_args()

print(f"demo send: {options.overs} overs, nothing is transmitted", flush=True)
for over in range(1, options.overs + 1):
    for part in range(8):
        print(f"over {over}/{options.overs} - frame {part * 12 + 12} of 96", flush=True)
        time.sleep(0.5)
print("demo send: done", flush=True)
