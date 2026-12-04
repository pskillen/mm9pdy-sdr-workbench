"""MeshCore packets from the shared LoRa scan. See meshcore.md."""

import hashlib
from collections.abc import Sequence

from workbench.analysis import mesh_packets
from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Skipped
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_iq import KeyIQ
from workbench.analysis.result import make_result, source_sha256
from workbench.mesh import meshcore as wire

NAME = "meshcore"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Reads MeshCore routes, adverts and public channel contents."

OPTIONS = (
    option("decrypt", "choice", "public", "Channel keys to try.", mesh_packets.DECRYPT_CHOICES),
    option("hashtags", "list", [], "Public hashtag channel names to try."),
)
VALUES = {
    "sync": SYNC_VALUE,
    "meshcore_packets": value("packets", "MeshCore packets found in the key-up."),
    "meshcore_decrypted": value("packets", "Packets opened with a channel key."),
    "meshcore_route": value(None, "First packet's route type."),
    "meshcore_payload": value(None, "First packet's payload type."),
    "meshcore_hops": value(None, "First packet's hop count."),
    "meshcore_advert_name": value(None, "Node name in the first packet if it is an advert."),
    "meshcore_advert_type": value(None, "Node type in the first packet if it is an advert."),
    "meshcore_signature_ok": value(None, "Whether the first packet's advert signature passed verification."),
    "meshcore_text": value(None, "First packet's group text when readable."),
    "meshcore_decrypted_with": value(None, "Label of the channel key that opened the first packet."),
}
_COLUMNS = ["t_s", "route", "payload", "hops", "path", "key", "airtime_ms", "summary"]


def _row(packet: dict) -> list:
    summary = mesh_packets.summary(packet, position_fields=("lat", "lon"))
    if packet["encrypted"]:
        summary += " · encrypted"
    return [
        packet["t_s"],
        packet["route_type"],
        packet["payload_name"],
        packet["hops"],
        " ".join(packet["path"]),
        packet["decrypted_with"] or "none",
        packet["airtime_ms"],
        summary,
    ]


def run(
    key: KeyIQ,
    *,
    expect: bool = False,
    decrypt: str = "public",
    extra_keys: Sequence[wire.Key] = (),
    hashtags: Sequence[str] = (),
) -> dict | Skipped:
    hashtag_keys = tuple(
        wire.Key(f"{name} (hashtag)", hashlib.sha256(name.encode()).digest()[:16]) for name in hashtags
    )
    keys = (*wire.PUBLIC_KEYS, *extra_keys, *hashtag_keys) if decrypt == "public" else ()
    packets, reason = mesh_packets.select(
        key, sync_word=0x12, protocol="MeshCore", expect=expect, parse=lambda payload: wire.parse(payload, keys=keys)
    )
    if not packets and not expect:
        return Skipped(reason)
    values = {
        "sync": bool(packets),
        "meshcore_packets": len(packets),
        "meshcore_decrypted": sum(packet["decrypted_with"] is not None for packet in packets),
    }
    table = None
    if packets:
        first = packets[0]
        content = first["content"]
        values.update(
            meshcore_route=first["route_type"],
            meshcore_payload=first["payload_name"],
            meshcore_hops=first["hops"],
            meshcore_advert_name=content.get("name"),
            meshcore_advert_type=content.get("node_type_name"),
            meshcore_signature_ok=content.get("signature_ok"),
            meshcore_text=content.get("text"),
            meshcore_decrypted_with=first["decrypted_with"],
        )
        table = {"columns": list(_COLUMNS), "rows": [_row(packet) for packet in packets]}
    result = make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values=values,
        units=units(VALUES),
        table=table,
        notes=mesh_packets.notes(key, packets, reason),
    )
    return {**result, "packets": packets}
