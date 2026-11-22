VERSION = "1.0.0"


def analyse(keyup, ctx):
    for i in range(4):
        (ctx.out_dir / f"f{i}.bin").write_bytes(bytes(20 * 1024 * 1024))
    return {"values": {"n": keyup.n}}
