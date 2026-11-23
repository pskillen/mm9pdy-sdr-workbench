#!/usr/bin/env python3
"""Print a line, start a child that keeps stdout open for a long time, and exit at once: `holdpipe.py PIDFILE`."""

import subprocess
import sys

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])  # inherits stdout
with open(sys.argv[1], "w", encoding="ascii") as file:
    file.write(str(child.pid))
print("leader done", flush=True)
