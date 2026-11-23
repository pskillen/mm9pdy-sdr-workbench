import os

VERSION = "1.0.0"


def analyse(keyup, ctx):
    mode = ctx.options["mode"]
    if mode == "symlink":
        os.symlink("/etc/passwd", ctx.out_dir / "x.png")
        return {"images": [{"file": "x.png", "caption": ""}]}
    if mode == "traversal":
        return {"images": [{"file": "../x.png", "caption": ""}]}
    if mode == "absolute":
        return {"images": [{"file": "/etc/passwd", "caption": ""}]}
    if mode == "fake_png":
        (ctx.out_dir / "x.png").write_bytes(b"not a png")
        return {"images": [{"file": "x.png", "caption": ""}]}
    if mode == "script_svg":
        (ctx.out_dir / "x.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        return {"images": [{"file": "x.svg", "caption": ""}]}
    if mode == "huge":
        (ctx.out_dir / "x.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(3 * 1024 * 1024))
        return {"images": [{"file": "x.png", "caption": ""}]}
    if mode == "missing":
        return {"images": [{"file": "nothing.png", "caption": ""}]}
    if mode == "nine":
        for i in range(9):
            (ctx.out_dir / f"i{i}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        return {"images": [{"file": f"i{i}.svg", "caption": ""} for i in range(9)]}
    return {"images": []}
