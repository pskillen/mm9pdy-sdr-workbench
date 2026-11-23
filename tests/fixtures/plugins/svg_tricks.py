VERSION = "1.0.0"

SVGS = {
    "prefixed": '<svg xmlns="http://www.w3.org/2000/svg"><x:script xmlns:x="http://www.w3.org/2000/svg">alert(1)</x:script></svg>',
    "entity": '<svg xmlns="http://www.w3.org/2000/svg"><a href="&#106;avascript:alert(1)"/></svg>',
}


def analyse(keyup, ctx):
    name = ctx.options["mode"]
    (ctx.out_dir / "x.svg").write_text(SVGS[name])
    return {"images": [{"file": "x.svg", "caption": ""}]}
