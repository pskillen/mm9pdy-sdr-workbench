"""A demo check: says the bench is ready. Give it a radio letter and it says whether that radio is paired.

Receive only: it prints two lines and exits. Radio B is "not paired", so a run that picks B shows a failed check.
"""

import sys

radio = sys.argv[1] if len(sys.argv) > 1 else "A"
print(f"Bench link: up. Radio {radio}: ", end="")
if radio == "B":
    print("not paired")
    print("Pair radio B with the bench, or override this check.")
    sys.exit(1)
print("paired")
