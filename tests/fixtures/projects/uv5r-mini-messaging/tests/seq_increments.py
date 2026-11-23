"""Each Radio A send carries the previous send's seq plus one, unless the radio was power-cycled in between."""

from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["fsk2"]
SCOPE = "keyup"


def check(keyup, run):
    got = keyup.values["fsk2"].get("fields", {}).get("seq")
    if got is None:
        return verdict("unrated", "this send did not decode, so it has no seq")
    prev = run.previous(keyup, tags={"radio": keyup.tags["radio"], "kind": "data"}, decoded="fsk2")
    if prev is None:
        return verdict("unrated", "first decoded send from this radio")
    want = prev.values["fsk2"]["fields"]["seq"] + 1
    if got == want:
        return verdict("pass", f"seq {got} = {want - 1} + 1", refs=[prev.n])
    if got < want - 1:
        if run.between(prev, keyup, marker="Power cycled") or run.between(prev, keyup, step="pc*"):
            return verdict("pass", f"seq restarted at {got} after a power cycle", refs=[prev.n])
        return verdict("warn", f"seq went back to {got} from {want - 1}: power cycle not marked?", refs=[prev.n])
    return verdict("fail", f"seq {got}, expected {want}", refs=[prev.n])
