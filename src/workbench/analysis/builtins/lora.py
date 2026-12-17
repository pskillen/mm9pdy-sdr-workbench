"""Key-up-scope built-in for LoRa frames. See lora.md."""

import math

import numpy as np

from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Skipped
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_iq import KeyIQ
from workbench.analysis.result import make_result, make_spectrogram, source_sha256
from workbench.dsp import core
from workbench.dsp.lora import BANDWIDTHS, SEARCH_BANDWIDTHS, LoraFrame, _resample
from workbench.dsp.lora_codec import symbol_count

NAME = "lora"
VERSION = "1.1.1"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures LoRa chirps and decodes frames with a valid header."

SPREADING_FACTORS = tuple(range(7, 13))
OPTIONS = (
    option("sf", "choice", "auto", "Spreading factor to search.", ("auto", *SPREADING_FACTORS)),
    option("bw_hz", "choice", "auto", "Channel bandwidth to search in hertz.", ("auto", *BANDWIDTHS)),
)
VALUES = {
    "sync": SYNC_VALUE,
    "lora_sf": value(None, "Spreading factor."),
    "lora_bw_hz": value("Hz", "LoRa channel bandwidth."),
    "lora_cr": value(None, "Coding rate, such as 4/5."),
    "lora_sync_word": value(None, "Sync word as hexadecimal text, when recognised."),
    "lora_preamble_symbols": value("symbols", "Number of preamble chirps found."),
    "lora_cfo_hz": value("Hz", "Carrier frequency offset from the capture channel centre."),
    "lora_drift_ppm": value("ppm", "Estimated drift across the frame."),
    "lora_snr_db": value("dB", "Estimated signal to noise ratio in the LoRa channel."),
    "lora_ldro": value(None, "Whether low data rate optimisation is in use."),
    "lora_header_ok": value(None, "Whether the explicit header passed its checksum."),
    "lora_crc_ok": value(None, "Whether the payload CRC passed, if available."),
    "lora_length": value("bytes", "Payload length declared in the frame header."),
    "lora_time_on_air_ms": value("ms", "Time on air covered by the decoded symbols and preamble."),
    "lora_frames": value("frames", "Frames with a valid header in the key-up."),
    "lora_frames_crc_ok": value("frames", "Frames that passed the payload CRC."),
    "lora_frames_crc_failed": value("frames", "Frames that failed the payload CRC."),
    "lora_payload_hex": value(None, "First 64 bytes of the first frame's payload in hexadecimal."),
}
_COLUMNS = [
    "t_s",
    "sync_word",
    "sf",
    "bw_khz",
    "cr",
    "length",
    "header_ok",
    "crc_ok",
    "cfo_hz",
    "snr_db",
    "airtime_ms",
    "payload_hex",
]
_LIMITS = "Detection needs about +10 dB in the LoRa channel and misses frames shorter than 50 ms."


def scan_options(*, sf="auto", bw_hz="auto", bandwidth_hint=None) -> dict:
    """Resolve project choices into one scan. Invalid saved options use the automatic search."""
    sfs = (sf,) if type(sf) is int and sf in SPREADING_FACTORS else SPREADING_FACTORS
    if type(bw_hz) is int and bw_hz in BANDWIDTHS:
        bws = (bw_hz,)
    elif bandwidth_hint in BANDWIDTHS:
        bws = tuple(dict.fromkeys((int(bandwidth_hint), *SEARCH_BANDWIDTHS)))
    else:
        bws = SEARCH_BANDWIDTHS
    return {"sfs": sfs, "bws": bws}


def _coding_rate(frame: LoraFrame) -> str:
    return f"4/{4 + frame.cr}"


def _payload_hex(frame: LoraFrame) -> str:
    return frame.payload[:64].hex()


def _row(frame: LoraFrame, t0: float) -> list:
    return [
        t0 + frame.t0_s,
        None if frame.sync_word is None else f"0x{frame.sync_word:02X}",
        frame.sf,
        frame.bw_hz / 1000,
        _coding_rate(frame),
        frame.length,
        frame.header_ok,
        frame.crc_ok,
        frame.cfo_hz,
        frame.snr_db,
        1000 * frame.time_on_air_s,
        frame.payload[:16].hex() + ("…" if len(frame.payload) > 16 else ""),
    ]


_CHIRP_FFT = 128  # zero-padded FFT length at twice the bandwidth: 80 columns across ±0.625 × bandwidth
_CHIRP_ROWS_PER_SYMBOL = 12


def _chirps(key: KeyIQ, frame: LoraFrame) -> dict | None:
    """Spectrogram from the last four preamble chirps to eight symbols into the data, so each chirp is visible."""
    symbol_s = (1 << frame.sf) / frame.bw_hz
    sync_s = frame.t0_s + frame.preamble_symbols * symbol_s
    start = max(0, int((sync_s - 4 * symbol_s) * key.rate))
    end = min(len(key.iq), math.ceil((sync_s + (2 + 2.25 + 8) * symbol_s) * key.rate))
    samples = _resample(key.iq[start:end], key.rate, frame.bw_hz)
    rate = 2 * frame.bw_hz
    # A window near sqrt(symbol length) balances time and frequency smearing of a chirp.
    nwin = min(_CHIRP_FFT, 1 << round(math.log2(2 * math.sqrt(1 << frame.sf))))
    if len(samples) < nwin:
        return None
    hop = max(1, (2 << frame.sf) // _CHIRP_ROWS_PER_SYMBOL)
    window = np.hanning(nwin).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(samples, nwin)[::hop] * window
    spec = np.fft.fftshift(np.fft.fft(frames, _CHIRP_FFT, axis=1), axes=1)
    freqs = np.fft.fftshift(np.fft.fftfreq(_CHIRP_FFT, 1 / rate))
    keep = np.abs(freqs) <= 0.625 * frame.bw_hz
    power = 10 * np.log10(np.abs(spec[:, keep]) ** 2 + 1e-9)
    packed = core.pack((power, freqs[keep]), cols=int(keep.sum()))
    t0 = key.t0 + start / key.rate + (nwin / 2) / rate
    return make_spectrogram("chirps", t0, hop / rate, **packed)


def run(key: KeyIQ, *, expect: bool = False) -> dict | Skipped:
    scan = key.lora_scan
    frames = [frame for frame in scan.frames if frame.header_ok]
    best = scan.best
    if not frames:
        reason = (
            f"LoRa preamble (SF{best['sf']}, {best['bw_hz'] / 1000:g} kHz) but no valid header"
            if best
            else "no LoRa preamble"
        )
        if not expect:
            return Skipped(reason)

    notes = [_LIMITS]
    if scan.notes:
        notes.append("The carrier offset is near a quarter of the channel bandwidth, where the reading can be wrong.")
    if key.truncated_s is not None:
        notes.append(f"Only the first {key.truncated_s:g} s of this key-up were analysed.")
    values = {
        "sync": bool(frames),
        "lora_header_ok": bool(frames),
        "lora_frames": len(frames),
        "lora_frames_crc_ok": sum(frame.crc_ok is True for frame in frames),
        "lora_frames_crc_failed": sum(frame.crc_ok is False for frame in frames),
    }
    table = None
    series = []
    if frames:
        first = frames[0]
        values.update(
            lora_sf=first.sf,
            lora_bw_hz=first.bw_hz,
            lora_cr=_coding_rate(first),
            lora_sync_word=None if first.sync_word is None else f"0x{first.sync_word:02X}",
            lora_preamble_symbols=first.preamble_symbols,
            lora_cfo_hz=first.cfo_hz,
            lora_drift_ppm=first.drift_ppm,
            lora_snr_db=first.snr_db,
            lora_ldro=first.ldro,
            lora_crc_ok=first.crc_ok,
            lora_length=first.length,
            lora_time_on_air_ms=1000 * first.time_on_air_s,
            lora_payload_hex=_payload_hex(first),
        )
        table = {"columns": list(_COLUMNS), "rows": [_row(frame, key.t0) for frame in frames]}
        series = [
            {
                "name": "symbols",
                "unit": "shift",
                "x_unit": "symbol",
                "x": list(range(len(first.shifts))),
                "y": first.shifts,
            }
        ]
        chirps = _chirps(key, first)
        if chirps is not None:
            series.append(chirps)
        for index, frame in enumerate(frames, 1):
            wanted = symbol_count(frame.length, sf=frame.sf, cr=frame.cr, has_crc=frame.has_crc, ldro=frame.ldro)
            if frame.symbols < wanted:
                notes.append(f"Frame {index} was cut off before the payload ended.")
    else:
        notes.append(f"{reason[0].upper()}{reason[1:]}.")
        if best:
            notes.append("Without a checked header the preamble SNR is only a rough estimate.")
            values.update(
                lora_sf=best["sf"],
                lora_bw_hz=best["bw_hz"],
                lora_preamble_symbols=best["chirps"],
                lora_snr_db=best["snr_db"],
            )
    return make_result(
        NAME, VERSION, SHA256, SCOPE, values=values, units=units(VALUES), table=table, series=series, notes=notes
    )
