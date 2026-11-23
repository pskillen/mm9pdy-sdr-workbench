VERSION = "1.0.0"


def analyse(keyup, ctx):
    side = ctx.options["side"]
    return {
        "density": [{"name": "eye", "x0": 0, "dx": 1, "y0": 0, "dy": 1, "counts": [[0] * side for _ in range(side)]}]
    }
