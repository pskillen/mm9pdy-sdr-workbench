# Voice decoder: hear DMR voice with your own decoder

The workbench decodes M17 voice itself. It does **not** decode DMR voice: that needs an AMBE+2 decoder, and the
workbench ships none, names none and links none. If you have one, you can plug it in. The workbench then hands it each
DMR key-up's voice frames and treats the WAV it writes exactly like M17 voice: the **Decoded voice** row with a player
and downloads, the level readings and warning badges, and the Results list.

With no decoder set, nothing changes: the DMR card says "Voice not decoded".

## What your decoder must do

It is a program that reads one file and writes one file.

| | |
| --- | --- |
| **Input** | A DMR frames file, `analysis/rev-N/dmr/{n}.frames`: 10-byte records, one per 20 ms AMBE+2 frame, erasures marked. The format is in [the DMR frames file](../reference/dmr-frames.md). |
| **Output** | A WAV file: **mono, 16-bit, 8000 Hz**. One 20 ms block (160 samples) per input record, in order, with silence for an erasure, so the audio lines up with the frames. A WAV of another length is cut or padded and a note says so. Any other format is refused with a plain reason. |
| **Exit code** | 0 on success. Anything else is a failure. |
| **Time** | 60 s by default. Slower is stopped (change it with `--timeout`). |

It runs with no stdin and no shell, in a temporary folder. The workbench keeps the last 4 KB of what it prints on
stdout and stderr. It never fails the analysis: a decoder that crashes, hangs or writes a bad WAV gives that key-up
"Voice not decoded" with the reason, and everything else about the key-up is unchanged.

## Set it up

Give the program as an absolute path, then its arguments. `{frames}` and `{wav}` are replaced, inside any argument,
by the input path and the output path:

```bash
sdr-workbench decoder set dmr -- /absolute/path/to/program {frames} {wav}
sdr-workbench decoder set dmr --timeout 120 -- /absolute/path/to/program --in {frames} --out={wav}
```

The setting goes in your workbench config (`~/.config/sdr-workbench/config.json`, key `decoders.dmr`), never in a
project, and its other keys are kept. Each of the two placeholders must appear in an argument. Restart a running
workbench to make it use a new setting.

Check it before you rely on it. `test` takes a frames file, or a run folder (it picks the first DMR key-up of the
newest analysis revision that has one):

```bash
sdr-workbench decoder test ~/.local/share/sdr-workbench/runs/<project>/<run>
sdr-workbench decoder test path/to/3.frames --out heard.wav   # keep the WAV to listen to
```

It prints the frames and erasures, the WAV length, the level, and the end of the decoder's error output, and exits
non-zero with the reason when the decoder fails.

```bash
sdr-workbench decoder show        # what is set
sdr-workbench decoder clear dmr   # go back to "Voice not decoded"
```

## What the card shows

With the decoder set, a DMR key-up that has voice frames shows the **Decoded voice** row as M17 does: play, the time,
the level line (`AMBE+2 · -19 dBFS · 12 % under 300 Hz`), warning badges for silent, quiet or bass-heavy voice,
and WAV and MP3 downloads. The Codec 2 readings (energy, first LSP) are empty for AMBE+2. Frames that were erasures
are silent and never counted as speech; a note says how many.

The result also records which program decoded it (`voice_decoder`) and the SHA-256 of that program file
(`voice_decoder_sha256`). Change the setting, press **Re-analyse**, and the new result is a new revision.

If the decoder fails, the row says why in plain words ("The DMR voice decoder (name) exited with code 1.") and a
note shows the last line it printed.

The header's **⋯** menu says whether it is set: "DMR voice decoder: set (program name)" or "not set".
