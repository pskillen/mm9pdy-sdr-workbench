# A python test with no .md sidecar.
from workbench.sdk import verdict

VERSION = "1.0.0"


def check(keyup, run):
    return verdict("unrated", "a stub")
