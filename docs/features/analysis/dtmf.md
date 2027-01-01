# DTMF analysis

The opt-in `dtmf` analyser reads dual-tone digits from the shared FM discriminator for each key-up. Set `"dtmf": {"mode": "detect"}` in the project's `analysers`, or choose **Analyse as → dtmf** for one key-up. An absent entry is off; an explicit `off` blocks a whole-run named request but allows an individual key-up choice. `expect` reports an empty observation when no digit is found. DTMF does not have a checksum and a detected sequence is not proof of its meaning.

The Inspector displays the sequence, a link to the FM player, and expandable digit measurements: capture-relative start and exclusive end, duration, each tone's RMS deviation in Hz, high/low twist in dB, and cut-off or uncertain flags. The analysis result stores `dtmf_digits`, `dtmf_count` and a per-digit table in the revision. It reports an empty string and zero count when no DTMF is found. The Decode column shows a detected sequence unless a framed protocol has already claimed that key-up. Analysis errors are shown separately in the card. A key-up over 120 seconds is cut at the analysis limit and noted.

The input is the centred 48 kHz FM discriminator over the key-up, without its surrounding playback context. Times are estimates on a 5 ms grid. The detector measures the two tone groups, rejects weak or competing tones and checks twist and frequency; its per-tone floor is about 69 Hz RMS deviation. It does not resample the signal. Interruption and timing boundaries are approximate.

## Measured limits

Synthetic sweeps over all 16 keys, three phases and three alignments rejected 20 ms tones, accepted 40 ms tones at ±1.5% frequency offset and rejected them at ±3.5%. Ten-millisecond interruptions and 40 ms repeated-digit gaps were tested. On 40 seeded white-noise trials of one 120 ms tone, there were no substitutions, insertions or misses at 10 and 20 dB signal-to-noise ratio; all 40 were missed at 0 and −5 dB. The real recorded fixture produces `D661D`. These are limited samples, not a guarantee or a Q.24 compliance claim.

## Known gaps

- This implementation has not been tested against a representative labelled speech or recorded music corpus. The earlier prototype's speech sample was small and does not bound false positives here.
- AM and SSB audio are not supported. Frequency offsets, timing, clipping and noise outside the tested combinations can change results; short inter-digit gaps may be merged or dropped.

See the [analysis hub](README.md), [project format](../../reference/project-format.md) and [analyser sidecar](../../../src/workbench/analysis/builtins/dtmf.md).
