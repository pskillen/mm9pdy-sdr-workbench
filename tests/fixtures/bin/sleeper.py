#!/usr/bin/env python3
"""Sleep for a long time, with a child that does too: `sleeper.py PIDFILE`. The child's pid goes in PIDFILE."""

import subprocess
import sys
import time

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
with open(sys.argv[1], "w", encoding="ascii") as file:
    file.write(str(child.pid))
print("sleeping", flush=True)
time.sleep(300)
