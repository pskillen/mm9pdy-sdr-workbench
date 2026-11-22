"""Each Radio A send carries the previous send's seq plus one, unless the radio was power-cycled in between."""


def check(context):
    return {"verdict": "unrated", "why": "A stub: the workbench runs python tests from a later phase on."}
