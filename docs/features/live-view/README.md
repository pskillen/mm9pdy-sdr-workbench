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

## Steadied readings

A DMR handset sends 30 ms of carrier and 30 ms of gap. The feed has a row every 20 ms, so one row in three falls in
a gap and the raw SNR of a DMR key-up reads 35, 36, 0, 35, 36, 0 dB. The **RX level** and **SNR** readouts and the
SNR meter are therefore steadied before they are shown:

- A rise shows at once.
- A fall is held for 300 ms: the page shows the highest reading of the last 300 ms. A gap shorter than that is not
  seen, so a bursty signal reads as its burst level.
- After the hold the number eases down in a straight line at 60 dB a second until it meets the current reading. A
  35 dB signal reads idle about 0.9 s after its last burst, a 55 dB one after about 1.2 s.

On the looped DMR key-up of a D890 the shown SNR moved over 37.6 dB and changed 18 times a second before; it now
stays within 4.3 dB (the radio's own drift over the key-up) and changes about 6 times a second. RX level went from
35.5 dB to 4.0 dB, and both read idle 0.75 to 0.8 s after the last burst. On a steady signal the shown value is the
highest reading of the last 300 ms, so it sits a little above the average. On an FM voice key-up from a UV-5R the SNR
reads about 0.6 dB high and the RX level about 0.2 dB high, and the shown SNR changes 5 times a second instead of 46.
With no signal, where the readings are noise, the offset is larger: about 1.0 to 1.2 dB on the SNR and 0.7 to 0.9 dB
on the RX level. On a clean carrier the RX level is within 0.1 dB of the server's `level_dbfs`. **ON AIR** has its own, shorter hold (200 ms), so the band
returns to **LISTENING** about half a second before the numbers finish falling.

The steadying works on elapsed time, so the phone's thinned feed behaves the same. It starts afresh when a recording
starts or stops and when the run, frequency or project changes. A missing reading still shows as "—". With the
system's reduced-motion setting the number is held and then steps down without the ease. Both numbers are taken from
the newest waterfall row (its SNR and its in-channel power), so the readouts and the meter always agree and move with
the plots.

This is for display only (`web/steady-model.js`, applied once in `web/views/live.js`). The run's peak SNR, the FFT
trace, the waterfall, ON AIR and key-up detection, the guided run, the API, the saved capture and every result use
the raw readings. **Clip 1 s** is already a one-second figure and is not steadied.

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
