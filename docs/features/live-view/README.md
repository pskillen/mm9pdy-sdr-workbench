# Live view

**Status:** In progress

The desktop Bench shows Live beside the Run card. On a phone, the **Live** tab has the full controls and
a thin waterfall stays under the small sticky recording banner during capture. The project's markers are also on
the phone's **Steps** tab, as one row of 44 px buttons and **+ note**, while a run records. The FFT trace shows the latest
normalized spectrum with a dashed, decaying peak. The waterfall covers approximately ±25 kHz around the
channel and puts the newest row at the top. Older rows move down. Green marks in the left gutter cover
completed key-ups. While a run is recording, three large readouts sit at the top of the panel: **RX level**
(dBFS, the channel's level against full scale from the same 4096-sample window as the SNR), **SNR** (dB) and
**Clip 1 s** (the share of I/Q bytes clipped in the last second, red above 1%). The numerals scale with the panel
for a 4K screen or a phone. There is no level readout while idle (there is no Monitor mode). The SNR meter under the
plots holds its highest reading for the run. **Automatic gain** shows the recorder's gain mode.

The detector checks each 20 ms hop against an estimate of the noise floor from the adjacent band.
**ON AIR** starts at 10 dB above the floor and clears at 7 dB. The detector joins bursts across gaps
under 60 ms, then requires at least 50 ms on air in total. Quiet gaps do not count towards that minimum.
This lets the short slots of a direct-mode DMR transmission count as one key-up.
The band follows the on-air transitions. The strip waits for the join window,
then appends each completed key-up with its number, start time, duration, nearest preceding marker and
**live** status.

The marker grid uses the current project's labels. Click or tap a numbered marker, press its key on
the desktop Bench, or type a free-text marker. Shortcuts are suspended while typing. A marker is saved
on the capture clock in `run.json`. Each press sends a fresh nonce. **Retry marker** reuses that nonce
and recording ID so the server can recognise a saved marker or reject a retry aimed at a different run.

The [live feed reference](../../reference/live-feed.md) specifies the 153-byte waterfall frame, phone
thinning, and the snapshot and event fields. The [browser guide](../../guide/browser.md#watch-and-mark-a-live-run)
covers the controls.

## Known gaps

Live numbers are provisional. The [analysis](../analysis/README.md) pass measures the saved capture and its
results list is the reference. Live key-ups and plot history stay in memory and are lost when the server restarts.
If recording ends during a burst or before the join window elapses, the live strip can omit that
final key-up.
