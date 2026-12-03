"""Load owner channel keys once in the worker, without reporting their values."""

import base64
import binascii
import os
import re
from collections.abc import Mapping

from workbench.mesh import meshcore, meshtastic


def load(block: dict, environ: Mapping[str, str] | None = None) -> tuple[dict, dict]:
    environ = os.environ if environ is None else environ
    keys = {"meshtastic": [], "meshcore": []}
    notes = {"meshtastic": [], "meshcore": []}
    for protocol, protocol_keys in keys.items():
        for entry in block.get(protocol, []):
            name, env = entry["name"], entry["key_env"]
            value = environ.get(env)
            if value is None:
                notes[protocol].append(f"your key {name}: {env} is not set")
                continue
            try:
                if re.fullmatch(r"[0-9a-fA-F]+", value) and len(value) in (32, 64):
                    raw = bytes.fromhex(value)
                else:
                    raw = base64.b64decode(value, validate=True)
                if protocol == "meshtastic":
                    if len(raw) not in (1, 16, 32):
                        raise ValueError
                    secret = meshtastic.expand_psk(raw)
                    if not secret:
                        raise ValueError
                    key = meshtastic.Key(f"your key {name}", secret, entry.get("channel"))
                else:
                    if len(raw) != 16:
                        raise ValueError
                    key = meshcore.Key(f"your key {name}", raw)
                protocol_keys.append(key)
            except (ValueError, binascii.Error, TypeError):
                notes[protocol].append(f"your key {name}: {env} is not a valid key")
    return keys, notes
