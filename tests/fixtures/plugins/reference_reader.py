import json

VERSION = "1.0.0"
SCOPE = "capture"


def analyse(capture, ctx):
    path = ctx.reference("table")
    table = json.loads(path.read_text())
    return {"values": {"rows": len(table["rows"]), "path_name": path.name}}
