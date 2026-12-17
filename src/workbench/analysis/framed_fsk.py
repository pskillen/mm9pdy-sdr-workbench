"""Independent receive contexts for framed four-level FSK modes."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from workbench.analysis import framed_voice, voice_hook
from workbench.analysis.builtins.fsk4 import MIN_CLOCK_S, MIN_S, Fsk4Analyser, Skipped
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.transmissions import TransmissionCandidate
from workbench.dsp import fsk4 as dsp


@dataclass
class FrameSync:
    matched_view: tuple
    instants: np.ndarray
    found: dict | None
    symbols: int
    sps: int = dsp.SPS
    protocol_rate: int | None = None
    shaping: dict | None = None  # a mode that reads the key-up through more than one receive filter says how


@dataclass
class Acquisition:
    candidate: TransmissionCandidate | None
    clock_skip: Skipped | None
    context_start: int = 0
    rate: float | None = None
    line: float = 0.0
    offset: float = 0.0
    core: np.ndarray | None = None
    sync: FrameSync | None = None

    @property
    def found(self) -> dict | None:
        return self.sync.found if self.sync else None

    def keyup_instants(self) -> np.ndarray:
        """Symbol centres on the key-up clock, in 192 kHz samples."""
        return self.sync.instants + self.context_start * (dsp.F4 // dsp.IN_RATE) + dsp.FRONT_END_ADVANCE


class FramedFskAnalyser(Fsk4Analyser):
    """Acquire each RF candidate and retain one capped fallback for inconclusive evidence."""

    def run(
        self,
        audio: KeyAudio,
        *,
        near_gap: bool = False,
        expect: bool = False,
        progress=None,
        n: int | None = None,
        voice_dir: Path | None = None,
        frames_dir: Path | None = None,
        decoder: dict | None = None,
    ) -> dict | Skipped:
        say = progress or (lambda frac: None)
        say(0.0)
        acquired, analysed_s, capped = self.acquire(audio, expect=expect)
        primary = self.primary(acquired)
        result = self.project(primary, audio, analysed_s, capped, near_gap, expect, lambda f: say(min(f, 0.8)))
        if isinstance(result, Skipped):
            return result
        measured = "ber_bits" in result["values"]
        voice_map, values, notes = framed_voice.analyse_voice(
            self.name,
            audio,
            analysed_s,
            acquired,
            primary,
            describe=self.describe_voice,
            write_frames=self.write_over_frames,
            n=n if measured else None,
            frames_dir=frames_dir,
            voice_dir=voice_dir,
            decoder=decoder,
            capped=capped,
            max_analysed_s=self.max_analysed_s,
            count_key=self.voice_count_key,
        )
        if measured:
            result["values"].update(values)
            result["units"].update({key: unit for key, unit in self.units.items() if key in values})
            result["notes"].extend(notes)
            result["series"].extend(voice_hook.playback_spectrogram(voice_dir, values, voice_map))
        if voice_map["transmissions"]:
            result["voice_map"] = voice_map
        say(1.0)
        return result

    def acquire(self, audio: KeyAudio, *, expect: bool) -> tuple[list[Acquisition], float, bool]:
        n_cap = min(int(self.max_analysed_s * audio.rate), len(audio.core_freq))
        candidates = audio.transmission_candidates(n_cap)
        count = audio.capped_sample_count(n_cap)
        capped = count < audio.a1 - audio.a0 or audio.truncated_s is not None
        acquired = [self.acquire_one(audio, n_cap, candidate, expect=expect) for candidate in candidates]
        if any(over.found for over in acquired):
            # Search only the unclaimed regions so a later recovery cannot duplicate confirmed frames.
            stops = [0, *(candidate.context_stop for candidate in candidates)]
            starts = [*(candidate.context_start for candidate in candidates), count]
            for start, stop in zip(stops, starts, strict=True):
                if stop - start > MIN_S * audio.rate:
                    fallback = self.recover(audio, n_cap, expect=False, region=(start, stop))
                    if fallback.found:
                        acquired.append(fallback)
        else:
            # A candidate covering the prefix already performed this same fit.
            covers_prefix = len(candidates) == 1 and (candidates[0].start, candidates[0].stop) == (0, count)
            # A rejected P25 clock returned before the NID could be checked.
            if not covers_prefix or (self.name == "p25" and acquired[0].clock_skip and not expect):
                fallback = self.recover(audio, n_cap, expect=expect)
                if fallback.found or not acquired:
                    acquired.append(fallback)
        acquired.sort(key=lambda over: over.context_start)
        return acquired, count / audio.rate, capped

    def primary(self, acquired: list[Acquisition]) -> Acquisition:
        confirmed = [over for over in acquired if over.found]
        if confirmed:
            return next((over for over in confirmed if self.has_voice(over)), confirmed[0])
        return max(acquired, key=lambda over: (over.sync is not None, over.core is not None))

    def recover(self, audio, n_cap, *, expect, region=None) -> Acquisition:
        if not expect and n_cap < MIN_S * audio.rate:
            return Acquisition(None, Skipped(f"too short ({n_cap / audio.rate:.2f} s)"))
        over = self.acquire_one(audio, n_cap, None, expect=True, region=region)
        # Quiet samples can drown the clock line. In Detect, require independently checked voice evidence
        # before accepting a recovery through a rejected clock.
        if (
            over.clock_skip is not None
            and not expect
            and not (over.found and self.has_voice(over) and self.verified_sync(over))
        ):
            return Acquisition(None, over.clock_skip, over.context_start)
        return over

    def acquire_one(self, audio, n_cap, candidate, *, expect, region=None) -> Acquisition:
        bb, _, _ = self.capped_baseband(audio, n_cap, candidate=candidate)
        start = candidate.context_start if candidate else 0
        if region is not None:
            start, stop = region
            bb = bb[start:stop]
        rf_start, rf_stop = (0, len(bb))
        if candidate is not None:
            rf_start = candidate.start - start
            rf_stop = candidate.stop - start
        clock = audio.core_freq[start + rf_start : min(start + rf_stop - 1, n_cap)]
        if len(clock) < (MIN_CLOCK_S if expect else MIN_S) * audio.rate:
            return Acquisition(candidate, Skipped(f"too short ({len(clock) / audio.rate:.2f} s)"), start)
        skipped, clocks = self.clock_candidates(clock, audio.rate, expect=expect)
        over = Acquisition(candidate, skipped, start)
        if skipped is not None and not expect:
            return over
        over.offset, full, over.core = self.discriminator(bb)
        fit = None
        if (rf_start, rf_stop) != (0, len(bb)):
            scale = dsp.F4 // audio.rate
            fit = slice(max(0, rf_start * scale - dsp.FRONT_END_ADVANCE), rf_stop * scale - dsp.FRONT_END_ADVANCE)
            over.core = full[max(dsp.TRIM, fit.start) : min(len(full) - dsp.TRIM, fit.stop)]
        over.sync = self.sync_eye(full, over.core, clocks, fit=fit)
        reading = clocks[0]
        if over.sync is not None and over.sync.protocol_rate is not None:
            reading = next(item for item in clocks if item[0] == over.sync.protocol_rate)
        over.rate, over.line = self.clock_reading(clock, audio.rate, reading)
        return over

    @staticmethod
    def clock_reading(clock, sample_rate, reading):
        return reading
