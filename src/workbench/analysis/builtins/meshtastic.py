"""Meshtastic packets from the shared LoRa scan. See meshtastic.md."""

from collections.abc import Sequence

from workbench.analysis import mesh_packets
from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Skipped
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_iq import KeyIQ
from workbench.analysis.result import make_result, source_sha256
from workbench.mesh import meshtastic as wire

NAME = "meshtastic"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Reads Meshtastic packet headers and public channel contents."

OPTIONS = (option("decrypt", "choice", "public", "Channel keys to try.", mesh_packets.DECRYPT_CHOICES),)
VALUES = {
    "sync": SYNC_VALUE,
    "meshtastic_packets": value("packets", "Meshtastic packets found in the key-up."),
    "meshtastic_decrypted": value("packets", "Packets opened with a channel key."),
    "meshtastic_encrypted": value("packets", "Packets whose contents are still encrypted."),
    "meshtastic_from": value(None, "First packet's sender node ID."),
    "meshtastic_to": value(None, "First packet's destination node ID or all."),
    "meshtastic_packet_id": value(None, "First packet's ID."),
    "meshtastic_hop_limit": value(None, "First packet's remaining hop limit."),
    "meshtastic_hop_start": value(None, "First packet's initial hop limit."),
    "meshtastic_channel_hash": value(None, "First packet's channel hash as hexadecimal text."),
    "meshtastic_port": value(None, "First packet's application port when readable."),
    "meshtastic_text": value(None, "First packet's message text when readable."),
    "meshtastic_decrypted_with": value(None, "Label of the channel key that opened the first packet."),
}
_COLUMNS = ["t_s", "from", "to", "id", "hops", "channel_hash", "port", "key", "airtime_ms", "summary"]


def _row(packet: dict) -> list:
    summary = mesh_packets.summary(packet, position_fields=("latitude", "longitude"))
    if name := (packet["content"] or {}).get("long_name"):
        summary += f" · {name}"
    return [
        packet["t_s"],
        packet["sender"],
        "all" if packet["dest"] == "^all" else packet["dest"],
        packet["packet_id"],
        f"{packet['hop_limit']}/{packet['hop_start']}",
        f"0x{packet['channel_hash']:02X}",
        packet["port"],
        packet["decrypted_with"] or "none",
        packet["airtime_ms"],
        summary,
    ]


def run(
    key: KeyIQ, *, expect: bool = False, decrypt: str = "public", extra_keys: Sequence[wire.Key] = ()
) -> dict | Skipped:
    def parse(payload: bytes) -> dict:
        packet = wire.parse(payload, keys=wire.PUBLIC_KEYS if decrypt == "public" else ())
        if decrypt == "public" and extra_keys and packet["ok"] and packet["encrypted"]:
            return wire.parse(payload, keys=extra_keys)
        return packet

    packets, reason = mesh_packets.select(key, sync_word=0x2B, protocol="Meshtastic", expect=expect, parse=parse)
    if not packets and not expect:
        return Skipped(reason)
    values = {
        "sync": bool(packets),
        "meshtastic_packets": len(packets),
        "meshtastic_decrypted": sum(packet["decrypted_with"] is not None for packet in packets),
        "meshtastic_encrypted": sum(packet["encrypted"] for packet in packets),
    }
    table = None
    if packets:
        first = packets[0]
        values.update(
            meshtastic_from=first["sender"],
            meshtastic_to="all" if first["dest"] == "^all" else first["dest"],
            meshtastic_packet_id=first["packet_id"],
            meshtastic_hop_limit=first["hop_limit"],
            meshtastic_hop_start=first["hop_start"],
            meshtastic_channel_hash=f"0x{first['channel_hash']:02X}",
            meshtastic_port=first["port"],
            meshtastic_text=(first["content"] or {}).get("text"),
            meshtastic_decrypted_with=first["decrypted_with"],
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
