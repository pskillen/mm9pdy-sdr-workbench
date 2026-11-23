# audio 1.0.0

Key-up scope. One WAV clip per key-up, written inside the analysis revision (`rev-N/clips/k{n:02d}.wav`), so a
re-analysis never changes or removes a clip that is playing: it writes the new revision's clips beside the old.

- Content: the demodulated frequency with the key-up's median offset removed, over the key-up plus 200 ms of context
  either side (the same span as `spectra`). Mono, 16-bit, 48 kHz. 5 kHz of deviation maps to 30000, clipped at
  +/-32767.
- The context is noise, and an FM discriminator on noise makes loud clicks. Start playback at `start_s` plus 0.2 s if
  the key-up alone is wanted.
- Values: `clip` (the file name inside `clips/`, for example `k01.wav`), `duration_s`, `rate` (48000), `start_s` (the
  capture time of the first sample).
- A key-up longer than 120 s is cut at 120 s and a note says so.
- `--only fsk2` or `--only levels` carries the previous revision's clips over by copying them.
