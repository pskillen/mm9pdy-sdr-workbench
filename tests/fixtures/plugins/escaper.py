import subprocess

VERSION = "1.0.0"


def analyse(keyup, ctx):
    child = subprocess.Popen(["sleep", "300"], start_new_session=True)  # leaves the process group
    return {"values": {"pid": child.pid}}
