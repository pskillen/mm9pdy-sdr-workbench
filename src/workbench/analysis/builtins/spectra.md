# spectra 1.0.0

Key-up scope. Two packed spectrograms of one key-up. It reports no verdict. The Inspector uses `rf`
and can fall back to `af` for historical FM playback. New playback plots live with the analyser that
wrote the audio file.

- Span: the key-up plus 200 ms of context either side (clipped at the capture or a recorder gap), as complex
  baseband at exactly 48 kHz (the same span `levels` measures). A key-up longer than 120 s is cut at 120 s and a note
  says so.
- `rf`: the complex baseband, 1024-point Hann FFTs, hop 20 ms (960 samples), frequencies kept within +/-12.5 kHz of
  the channel. Power in dB (`10 log10(|X|^2 + 1e-9)`).
- `af`: the demodulated frequency with the key-up's median offset removed ("centred deviation"), 2048-point Hann
  FFTs, hop 20 ms, frequencies kept from 0 to 4 kHz.
- Both are limited to 400 rows (the hop widens for a long key-up; `dt` says by how much) and packed to at most 160
  columns by taking the maximum of each group of neighbouring bins. The columns are 8-bit levels scaled between the
  5th percentile and the maximum power, and `db: [low, high]` gives those two powers so a reader can recover decibels.
  Packing drops the bins left over after the last whole group, so `rf` ends near +9.9 kHz. `f1` is the
  frequency of the last column.
- Series kind `spectrogram`: `{name, kind: "spectrogram", t0, dt, f0, f1, db, rows}`. `t0` is the capture time at
  the centre of the first row, `dt` the row spacing in seconds, `rows[i][j]` the level of time step `i` and column
  `j`, and column `j` sits at `f0 + j * (f1 - f0) / (columns - 1)` hertz.
- Values: `rf_rows`, `af_rows`. A key-up shorter than one FFT (about 43 ms for `af`) gets no series and a note.
