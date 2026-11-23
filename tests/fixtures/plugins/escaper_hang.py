import subprocess
import time

VERSION = "1.0.0"


def analyse(keyup, ctx):
    child = subprocess.Popen(["sleep", "300"], start_new_session=True)
    __import__("pathlib").Path(ctx.options["pidfile"]).write_text(str(child.pid))
    time.sleep(999)
