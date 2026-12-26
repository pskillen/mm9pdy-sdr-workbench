# Transmission candidates

The analysis worker makes RF candidates available to P25, NXDN and dPMR. Each candidate describes a stretch of detected
signal and the samples available for filtering and sync acquisition within the key-up.

## Detector evidence

- The full pass keeps the hot flags from the detector's 10 ms grid before applying the project hang setting. A flag
  comes from power above the capture's noise floor or from the nearest 20 ms SNR reading when the detector uses an SNR floor.
- A targeted **Analyse as** pass measures the capped prefix from the pinned IQ on the same segment grid. Revision
  geometry records the floor source and the exact SNR baseline. Older revisions can supply the floor and source
  from the stored detector result. When the SNR baseline is missing, the worker estimates it from the bounded IQ read.
- Candidates join gaps under 60 ms and need at least five hot windows. Only complete windows contribute evidence.
  If the last complete window is hot, its candidate extends through any partial window at the cap.
- Each side gets up to 60 ms of decode context, bounded by the capped key-up. When contexts would overlap, they
  meet at the midpoint between the RF intervals. Each key-up belongs to one recorder segment.

## Analyser API

`KeyAudio.transmission_candidates(n_cap)` returns candidates in capture order, where `n_cap` is the capped
discriminator sample count used by `Fsk4Analyser.capped_baseband`. An empty list indicates insufficient RF evidence.
Each candidate has capture-clock RF bounds (`t0_s`, `t1_s`), capture-clock context bounds (`context_t0_s`,
`context_t1_s`) and the evidence source (`power` or `snr`) with a hot-window count. The corresponding
`start`, `stop`, `context_start` and `context_stop` are half-open 48 kHz sample offsets from the key-up start.

`capped_baseband(audio, n_cap, candidate=candidate)` slices the candidate's context. The duration and cap flag
describe the analysed prefix of the key-up. Use `context_t0_s` to convert decode-local times to capture times and
the half-open context interval to assign a frame by its sync time.

## Known gaps

- P25 and NXDN still acquire a single clock and decode over the capped key-up.
- In older revisions without the exact detector floor or baseline, windows close to the threshold can differ.
