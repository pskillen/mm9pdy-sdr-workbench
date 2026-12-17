# Message and packet cards

The Inspector keeps the selected analyser open and uses the stored result for that revision.
A shared message card puts the decoded text or DTMF digits first. 5RM and K5 retain their check,
two-level eyes and histogram. DTMF keeps the link to FM playback and the per-digit measurements.
The packet card gives LoRa, Meshtastic and MeshCore a common summary and table. LoRa keeps
its chirp plot and CRC counts. Each mesh protocol supplies its own routing and payload fields.
A failed or stale analysis uses the existing diagnostic and re-run controls.

On a desktop each row lines up under column headings. On a phone each row becomes a vertical
list of labelled values so messages, flags and long packet bytes can wrap. The same row limit,
units and precision apply at both widths. The eyes and player stay in their existing positions.
