# dmr 1.1.1

Key-up scope. Measures DMR burst eyes, deviation, slot timing, signalling and estimated BER. The nominal deviation
is 1944 Hz outer and 648 Hz inner. The headline eye uses the alpha 0.2 root-raised-cosine view. The [shared four-level
FSK analyser](fsk4.md) supplies the raw and other filtered views and the reliability check.

Automatic detection needs at least two SYNC patterns on a common 30 ms slot grid. For a bursty signal, this
sync train can satisfy the gate when the gaps obscure the 4800 Bd clock line. The sync train also gives a finer
estimate of the symbol rate. Set `analysers.dmr.mode` to `expect` or request a named re-run to attempt a measurement
even when the clock check fails. On a bursty key-up without sync, Expect trims 1.5 ms ramps from the power envelope
before fitting the eye. See [digital diagnostics](fsk4.md#digital-diagnostics).
Synced eyes measure the 132 symbols of each burst. H(f) is available on continuous key-ups and uses alpha 0.2.

The decode reports the SYNC family, colour code, burst counts and link control, including source and destination IDs.
The call comes from the header, terminator, or most common checksum-good embedded link control in that order.
Expected bursts use the analysed time and the 60 ms direct-mode or 30 ms continuous cadence.

For BER the SYNC timing comes from the fitted slot clock, with gain and DC measured there. The decode
still uses the best SYNC fit. If the slot instant cannot cover the burst or its gain is nonpositive, the
48 SYNC bits are excluded. With few SYNCs the clock can still favour their timing. One hit sets its own
clock. Re-analyse older runs before comparing BERs.
The BER estimate counts protected SYNC, slot type, BPTC payload, EMB, embedded link control and Null burst F
bits. It excludes the 216 vocoder bits in each voice burst. A burst can be missing from the estimate if sync or a
code check fails. The card calls out coverage below 80% of expected bursts or a sample below 2000 bits.

TDMA voice records and their format description are written to `dmr/{n}.frames` and `dmr/{n}.json`.
Discriminator phase jumps across zero-amplitude gaps are suppressed before clock acquisition.

The [frames format](../../../../docs/reference/dmr-frames.md) gives the record layout. A continuous key-up can
interleave two logical channels, so voice frame files are only written for separable streams. With `decoders.dmr`
configured in the workbench, the frames can produce an 8 kHz mono WAV and an MP3 in the same revision folder.
See `voice_reason` if the configured program fails. Audio statistics ignore silence inserted for missing frames.

The decoder setting uses `{frames}` for input and `{wav}` for output. The WAV contract is 16-bit, 8 kHz mono.
Erasures stay silent and audio with a different duration is padded or trimmed against the frame count. The result
records the configured program's file identity and a plain reason for failures.
