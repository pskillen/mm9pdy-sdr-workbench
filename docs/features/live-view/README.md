# Live view

**Status:** In progress

The desktop Bench shows Live beside the Run card. On a phone, the **Live** tab has the full controls and
a thin waterfall stays under the sticky recording band during capture. The FFT trace shows the latest
normalized spectrum with a dashed, decaying peak. The waterfall covers approximately ±25 kHz around the
channel and puts the newest row at the top. Older rows move down. Green marks in the left gutter cover
completed key-ups. The SNR meter holds its highest reading for the run. **Automatic gain** and **Clip**
show the recorder's gain mode and clipping above 1% in the latest counter window.

The detector checks each 20 ms hop against an estimate of the noise floor from the adjacent band.
**ON AIR** starts at 10 dB above the floor and clears at 7 dB. Bursts under 50 ms are dropped and gaps
under 60 ms are joined. The band follows the on-air transitions. The strip waits for the join window,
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
