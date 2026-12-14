"""Search 48 kHz FM discriminator samples for the two TEXT sync words.

Format facts come from Open UV5R Mini's TEXT documentation and radio measurements;
no firmware code is used. The search follows the stage 2 decoder's correlation and
transition fitting approach, with a bounded input and shared search for both formats.
"""

from __future__ import annotations

from bisect import bisect_left

import numpy as np

from workbench.dsp.text_codec import decode_5rm, decode_k5, find_transform

RATE = 48_000
MAX_SECONDS = 20
SYNC_WORDS = {"5rm": bytes.fromhex("3072576c"), "k5": bytes.fromhex("85cfab45")}
DEFAULT_RATES = (450, 1200)
_DECIMATION = 5


def _bits(data: bytes, order: str) -> list[int]:
    shifts = range(7, -1, -1) if order == "msb" else range(8)
    return [(byte >> shift) & 1 for byte in data for shift in shifts]


def _pack(bits: list[int], order: str) -> bytes:
    shifts = range(7, -1, -1) if order == "msb" else range(8)
    return bytes(
        sum(bit << shift for bit, shift in zip(bits[i : i + 8], shifts, strict=True))
        for i in range(0, len(bits) - 7, 8)
    )


class _Signal:
    def __init__(self, samples: np.ndarray):
        self.samples = samples
        self.sum = np.concatenate(([0.0], np.cumsum(samples, dtype=np.float64)))

    def _integral(self, point: float) -> float:
        point = max(0.0, min(float(len(self.samples)), point))
        index = int(point)
        if index == len(self.samples):
            return float(self.sum[index])
        return float(self.sum[index] + (point - index) * self.samples[index])

    def mean(self, start: float, end: float) -> float:
        return (self._integral(end) - self._integral(start)) / (end - start) if end > start else 0.0

    def crossings(self, centre: float, width: int, start: float, end: float) -> list[float]:
        lo, hi = max(0, int(start)), min(len(self.samples), int(end))
        if hi - lo < 8:
            return []
        values = self.samples[lo:hi] - centre
        if width > 1:
            values = np.convolve(values, np.ones(width) / width, mode="same")
        indices = np.flatnonzero(values[:-1] * values[1:] < 0)
        left, right = values[indices], values[indices + 1]
        return (lo + indices + 0.5 + left / (left - right)).tolist()


def _nearest(crossings: list[float], point: float, tolerance: float) -> float | None:
    i = bisect_left(crossings, point)
    choices = [crossings[j] for j in (i - 1, i) if 0 <= j < len(crossings)]
    if not choices:
        return None
    best = min(choices, key=lambda value: abs(value - point))
    return best if abs(best - point) <= tolerance else None


def _fit(crossings: list[float], start: float, period: float, boundaries: list[int]) -> tuple[float, float] | None:
    for _ in range(2):
        pairs = [
            (j, hit) for j in boundaries if (hit := _nearest(crossings, start + j * period, 0.3 * period)) is not None
        ]
        for _ in range(2):
            if len(pairs) < 3:
                return None
            x = np.array([p[0] for p in pairs], dtype=float)
            y = np.array([p[1] for p in pairs], dtype=float)
            dx = x - x.mean()
            denominator = float(dx @ dx)
            if not denominator:
                return None
            period = float(dx @ (y - y.mean()) / denominator)
            start = float(y.mean() - period * x.mean())
            pairs = [(j, t) for j, t in pairs if abs(t - start - j * period) < 0.12 * period]
    return start, period


def _candidates(samples: np.ndarray, rates: tuple[float, ...]) -> list[dict]:
    n = len(samples) // _DECIMATION * _DECIMATION
    dec = samples[:n].reshape(-1, _DECIMATION).mean(axis=1)
    count = len(dec)
    if count < 100:
        return []
    dec = dec - np.median(dec)
    sums = np.concatenate(([0.0], np.cumsum(dec)))
    squares = np.concatenate(([0.0], np.cumsum(dec * dec)))
    fft_size = 1 << max(8, int(np.ceil(np.log2(count))))
    spectrum = np.fft.rfft(dec, fft_size)
    found = []
    for kind, sync in SYNC_WORDS.items():
        for order in ("msb", "lsb"):
            pattern = np.array(_bits(sync, order), dtype=float) * 2 - 1
            for rate in rates:
                best = np.zeros(count)
                signed = np.zeros(count)
                scales = np.zeros(count)
                for scale in np.linspace(0.97, 1.03, 13):
                    sp = RATE / _DECIMATION / (rate * scale)
                    length = round(32 * sp)
                    if length >= count:
                        continue
                    template = pattern[np.minimum((np.arange(length) / sp).astype(int), 31)]
                    template = template - template.mean()
                    numerator = np.fft.irfft(spectrum * np.conj(np.fft.rfft(template, fft_size)), fft_size)[
                        : count - length + 1
                    ]
                    variance = (
                        squares[length:]
                        - squares[: count - length + 1]
                        - (sums[length:] - sums[: count - length + 1]) ** 2 / length
                    )
                    correlation = numerator / (np.sqrt(np.maximum(variance, 1600 * length)) * np.linalg.norm(template))
                    positions = np.flatnonzero(np.abs(correlation) > best[: len(correlation)])
                    best[positions] = np.abs(correlation[positions])
                    signed[positions] = correlation[positions]
                    scales[positions] = scale
                indices = np.flatnonzero(best > 0.5)
                if not len(indices):
                    continue
                groups = np.split(indices, np.flatnonzero(np.diff(indices) > 6 * RATE / _DECIMATION / rate) + 1)
                for group in groups:
                    i = int(group[np.argmax(best[group])])
                    found.append(
                        {
                            "kind": kind,
                            "order": order,
                            "rate": rate,
                            "start": i * _DECIMATION,
                            "period": RATE / (rate * scales[i]),
                            "sign": 1 if signed[i] > 0 else -1,
                            "correlation": float(best[i]),
                        }
                    )
    return found


def _decode_levels(levels: list[float], order: str, kind: str) -> list[dict]:
    bits = [int(value > 0) for value in levels]
    if kind == "k5":
        raw = _pack(bits[:592], order)
        return [{"raw": raw, "result": decode_k5(raw), "order": order, "word": "normal"}]
    candidates = []
    for bit_order in (order, "lsb" if order == "msb" else "msb"):
        air = _pack(bits[:256], bit_order)
        for word in ("normal", "swapped"):
            raw = air if word == "normal" else bytes(v for i in range(0, len(air), 2) for v in air[i : i + 2][::-1])
            result = decode_5rm(raw)
            anchors = int(raw[0] == 0x10) + int(raw[30] == 0x7E) + int(raw[31] == 0x03)
            if raw[0] == 0x60:
                anchors = max(anchors, 1)
            strength = (
                2
                if result.get("ok") is True
                else 1
                if result.get("format") == "aes" and result.get("ok") is None
                else 0
            )
            candidates.append(
                {
                    "raw": raw,
                    "result": result,
                    "order": bit_order,
                    "word": word,
                    "rank": (strength, anchors, bit_order == order, word == "normal"),
                }
            )
    return sorted(candidates, key=lambda frame: frame["rank"], reverse=True)


def _candidate(signal: _Signal, candidate: dict) -> dict | None:
    kind, order, sign = candidate["kind"], candidate["order"], candidate["sign"]
    sync = _bits(SYNC_WORDS[kind], order)
    expected = [(2 * bit - 1) * sign for bit in sync]
    start, period = candidate["start"], candidate["period"]
    data_bits = 592 if kind == "k5" else 256

    def measure(a: float, p: float) -> tuple[float, float, int]:
        values = [signal.mean(a + (i + 0.25) * p, a + (i + 0.75) * p) for i in range(32)]
        high = np.mean([v for v, e in zip(values, expected, strict=True) if e > 0])
        low = np.mean([v for v, e in zip(values, expected, strict=True) if e < 0])
        centre, deviation = float((high + low) / 2), float((high - low) / 2)
        return centre, deviation, sum((v - centre) * e <= 0 for v, e in zip(values, expected, strict=True))

    centre, deviation, errors = measure(start, period)
    if deviation < 80 or errors > 4:
        return None
    width = max(1, round(period / 4))
    crossings = signal.crossings(centre, width, start - 40 * period, start + (data_bits + 56) * period)
    edges = [i for i in range(1, 32) if sync[i] != sync[i - 1]]
    fit = _fit(crossings, start, period, edges)
    if fit and abs(fit[1] / period - 1) <= 0.02:
        start, period = fit
    centre, deviation, errors = measure(start, period)

    def preamble(a: float, p: float) -> int:
        previous = 0
        for k in range(1, 301):
            pos = a - (k - 0.5) * p
            local = signal.mean(pos - 8 * p, pos + 8 * p)
            value = signal.mean(pos - 0.25 * p, pos + 0.25 * p) - local
            direction = 1 if value > 0 else -1
            if abs(value) < 0.5 * deviation or direction == previous or pos - 0.25 * p < 0:
                return k - 1
            previous = direction
        return 300

    pre = preamble(start, period)
    if pre >= 4:
        crossings = signal.crossings(centre, width, start - (pre + 4) * period, start + (data_bits + 56) * period)
        fit = _fit(crossings, start, period, edges + list(range(-(pre - 1), 1)))
        if fit and abs(fit[1] / period - 1) < 0.01:
            start, period = fit
            centre, deviation, errors = measure(start, period)
            pre = preamble(start, period)
    if deviation < 80 or errors > 2 or candidate["correlation"] < 0.6:
        return None
    crossings = signal.crossings(centre, width, start - 2 * period, start + (data_bits + 56) * period)

    def slice_data(p: float) -> list[float]:
        values = []
        base = start
        previous = sync[-1]
        for i in range(data_bits + 16):
            edge = base + (32 + i) * p
            value = sign * (signal.mean(edge + 0.25 * p, edge + 0.75 * p) - centre) / deviation
            values.append(value)
            bit = int(value > 0)
            if bit != previous:
                hit = _nearest(crossings, edge, 0.3 * p)
                if hit is not None:
                    base += 0.15 * (hit - edge)
            previous = bit
        return values

    levels = slice_data(period)
    frames = _decode_levels(levels, order, kind)
    fine = False
    if kind == "5rm" and frames[0]["rank"][0] == 0:
        for delta in range(1, 11):
            for factor in (1 + delta / 1000, 1 - delta / 1000):
                trial = slice_data(period * factor)
                alternatives = _decode_levels(trial, order, kind)
                if alternatives[0]["rank"][0]:
                    levels, frames, period, fine = trial, alternatives, period * factor, True
                    break
            if fine:
                break
    best = frames[0]
    margin = round(float(np.percentile(np.abs(levels[:data_bits]), 5)), 3)
    tail = levels[data_bits:]
    tail_start = start + (32 + data_bits) * period
    local = signal.mean(tail_start - 16 * period, tail_start + 16 * period)
    tail = [v + sign * (centre - local) / deviation for v in tail]
    count = next((i for i, v in enumerate(tail) if abs(v) < 0.5), len(tail))
    after = {
        "kind": "fsk" if count >= 8 else "carrier",
        "bits": count if count >= 8 else 0,
        "byte": _pack([int(v > 0) for v in tail[:8]], best["order"])[0] if count == 8 else None,
    }
    truncated = start + (32 + data_bits) * period > len(signal.samples)
    result = best["result"]
    weak = kind == "5rm" and result.get("ok") is True and (margin < 0.5 or errors > 0 or fine)
    end = min(len(signal.samples), start + (32 + data_bits + after["bits"]) * period)
    packet = {
        "kind": kind,
        "t_sync_s": start / RATE,
        "t_start_s": max(0, start - pre * period) / RATE,
        "t_end_s": end / RATE,
        "bit_rate": RATE / period,
        "rate_nominal": candidate["rate"],
        "bit_order": best["order"],
        "word_order": best["word"],
        "polarity": "high tone = 1" if sign > 0 else "high tone = 0",
        "deviation_hz": deviation,
        "centre_hz": centre,
        "preamble_bits": pre,
        "after": after,
        "sync_errors": errors,
        "corr": candidate["correlation"],
        "margin": margin,
        "fine_scale": fine,
        "weak": weak,
        "truncated": truncated,
        "result": result,
    }
    if truncated:
        packet["notes"] = ["The key-up ends inside this packet"]
    if best["word"] == "swapped":
        packet.setdefault("notes", []).append("valid after pairs swapped" if result.get("ok") else "pairs swapped")
    if kind == "5rm" and result.get("ok") is False:
        finding = find_transform(best["raw"])
        if finding:
            packet.setdefault("notes", []).append(finding)
    if kind != "5rm" or result.get("format") != "aes":
        packet["raw_hex"] = best["raw"].hex()
    packet["rank"] = (int(result.get("ok") is True), -errors, candidate["correlation"])
    return packet


def scan(freq: np.ndarray, rates: tuple[float, ...] = DEFAULT_RATES) -> list[dict]:
    """Find packets of either format in the first 20 seconds of frequency samples in Hz."""
    if any(not 150 <= rate <= 4800 for rate in rates):
        raise ValueError("TEXT rates must be between 150 and 4800 baud")
    samples = np.asarray(freq[: MAX_SECONDS * RATE], dtype=np.float64)
    if len(samples) < RATE // 10 or not rates:
        return []
    signal = _Signal(samples)
    packets = [
        packet
        for candidate in _candidates(samples, tuple(sorted(set(rates))))
        if (packet := _candidate(signal, candidate)) is not None
    ]
    packets.sort(key=lambda packet: packet["rank"], reverse=True)
    selected = []
    for packet in packets:
        if any(
            packet["t_sync_s"] - 8 / 450 < other["t_end_s"] and packet["t_end_s"] > other["t_sync_s"] - 8 / 450
            for other in selected
        ):
            continue
        selected.append(packet)
    selected.sort(key=lambda packet: packet["t_sync_s"])
    for packet in selected:
        del packet["rank"]
    return selected
