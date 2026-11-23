#!/usr/bin/env python3
"""Print the named environment variables' values and then every variable name the command was given."""

import os
import sys

for name in sys.argv[1:]:
    print(f"{name}={os.environ.get(name, '<unset>')}", flush=True)
print("names=" + ",".join(sorted(os.environ)), flush=True)
