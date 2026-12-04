"""Common LoRa frame selection and packet evidence for the mesh analysers."""

from collections.abc import Callable

from workbench.analysis.keyup_iq import KeyIQ
from workbench.dsp.lora import LoraFrame

DECRYPT_CHOICES = ("public", "off")


def select(
    key: KeyIQ, *, sync_word: int, protocol: str, expect: bool, parse: Callable[[bytes], dict]
) -> tuple[list[dict], str]:
    packets = []
    reason = "no LoRa frame"
    priority = 0
    for frame in key.lora_scan.frames:
        if not frame.header_ok:
            continue
        if not expect and frame.sync_word != sync_word:
            if priority < 1:
                found = "unknown" if frame.sync_word is None else f"0x{frame.sync_word:02X}"
                reason = f"LoRa sync word {found} is not {protocol}'s (0x{sync_word:02X})"
                priority = 1
            continue
        if not expect and frame.crc_ok is not True:
            if priority < 2:
                reason = "LoRa frame failed its CRC" if frame.crc_ok is False else "LoRa frame has no CRC result"
                priority = 2
            continue
        packet = parse(frame.payload)
        if packet["ok"]:
            packets.append(_evidence(key, frame, packet))
        else:
            reason = f"no valid {protocol} packet"
            priority = 3
    return packets, reason


def _evidence(key: KeyIQ, frame: LoraFrame, packet: dict) -> dict:
    return {
        **packet,
        "t_s": key.t0 + frame.t0_s,
        "airtime_ms": 1000 * frame.time_on_air_s,
        "sync_word": frame.sync_word,
        "crc_ok": frame.crc_ok,
    }


def notes(key: KeyIQ, packets: list[dict], reason: str) -> list[str]:
    readings = []
    if not packets:
        readings.append(f"{reason[0].upper()}{reason[1:]}.")
    if key.truncated_s is not None:
        readings.append(f"Only the first {key.truncated_s:g} s of this key-up were analysed.")
    return readings


def summary(packet: dict, *, position_fields: tuple[str, str]) -> str:
    text = packet["summary"]
    content = packet["content"] or {}
    lat, lon = (content.get(field) for field in position_fields)
    if lat is not None and lon is not None:
        text += f" · position {lat:g}, {lon:g}"
    if label := packet["decrypted_with"]:
        text += f" · decrypted with {label if label.startswith(('your key ', '#')) else 'the ' + label}"
    if packet["crc_ok"] is False:
        text += " · LoRa CRC failed"
    elif packet["crc_ok"] is None:
        text += " · LoRa CRC unavailable"
    return text
