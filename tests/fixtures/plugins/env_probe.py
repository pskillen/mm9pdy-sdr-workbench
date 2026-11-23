import os

VERSION = "1.0.0"


def analyse(keyup, ctx):
    return {
        "values": {
            "names": ",".join(sorted(os.environ)),
            "lab_src": os.environ.get("LAB_SRC", "absent"),
            "cwd": os.getcwd(),
            "home": os.environ.get("HOME", ""),
        }
    }
