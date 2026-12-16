# Open UV5R Mini TEXT

`text5rm` and `textk5` decode messages from FM discriminator audio. Both are opt-in: a project must name the mode, or use Analyse as on a key-up. The generic `fsk2` panel can still report no sync alongside a successful TEXT card. The first 20 seconds of a key-up are searched.

5RM checks an 8-bit sum and frame anchors. An otherwise OK packet is weak if its margin is below 0.5, sync has errors or the fine rate grid was needed. Weak packets are not shown green. AES TEXT shares the sync but only its clear header is reported: text, raw bytes, nonce, ciphertext and tag are withheld and it is never decrypted. K5 uses CRC-16/CCITT-FALSE; if the normal scrambler seed 0x1B fails, other seeds are tried and a successful alternate seed is reported. K5 has been checked on air from two radios, one with a BK4819 chip and one with an FD6818B.

For a 5RM reply, `text5rm_sender` is the radio that heard and acknowledged the message. `text5rm_reply_to_sender` and `text5rm_reply_to_number` identify the original message.

The 5RM sender id is a random number from 1 to 255 that the radio picks each time its TEXT app opens. It changes when TEXT is reopened, and two radios can share one, so it does not identify a radio for long.

The radios send D 6 6 1 D as a DTMF wake-up before messages, unless the sender's key 4 is set to CALLS NOBODY or it heard TEXT in the last 60 seconds; on K5 this is a separate key-up about 0.3 seconds earlier. The 5RM frame has nine trailing FSK bits after byte 31; K5 has one after its CRC. These are not decoded. The measured deviations were about ±2.1 kHz for 5RM and ±2.25 kHz for K5.

In synthetic white-noise sweeps, using 40 seeds at each noise level, no wrong OK was left unflagged as weak. At frequency-noise standard deviations of 1800 Hz and 3000 Hz, 5RM decoded correctly with OK in 40/40 and 40/40 cases; K5 did so in 40/40 and 24/40 cases. These measurements use synthetic white noise only, not real near-squelch noise.

## Eyes

Both cards draw the first packet's two eyes (the raw discriminator and the decoder's half-bit mean), a figures table (low and high tone, separation, eye SNR, opening) and the symbol histogram up front, through the shared mode card. The tones are the fitted cluster means, so a wrong deviation or a smeared (ISI) eye shows where a failed message went wrong. Under 6 dB eye SNR the card says the levels are unreliable and strikes them through. There is no nominal tone mark: the profiles do not fix tone positions. The helper is shared with `fsk2` (`workbench.dsp.eye2`).

## Known gaps

- Parts are joined only within one key-up. Real two-part and 1200 Bd 5RM messages have not yet been seen.
- The 5RM checksum is weak and cannot guarantee that a message is correct.
- The two-level eye has no nominal tone marks: the decode profiles carry no tone positions.

See the [analysis hub](README.md), [5RM sidecar](../../../src/workbench/analysis/builtins/text5rm.md), [K5 sidecar](../../../src/workbench/analysis/builtins/textk5.md), and [capture guide](../../guide/text-capture.md).
