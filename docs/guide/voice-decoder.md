# Hear DMR, P25, NXDN, dPMR and YSF with your own voice decoder

The workbench decodes M17 voice itself. It does **not** decode DMR, P25, NXDN or dPMR voice: that needs an AMBE+2 (DMR,
NXDN, dPMR) or IMBE (P25) decoder, and the workbench ships none, names none and links none. If you have one, you can plug it
in, one program per mode. The workbench then hands it each over's voice frames and treats the WAV it writes exactly
like M17 voice: the **Decoded voice** row with a player and downloads, the level readings and warning badges, and the
Results list.

[Yaesu System Fusion](../features/analysis/ysf.md) uses two of those settings. Set **dmr** for V/D 1 and V/D 2
(DN), and **p25** for Voice FR (VW). If you already use those decoders, re-analyse your YSF recording.
The Inspector shows **Decoded voice** with playback and WAV and MP3 downloads. Data FR carries no speech.
With no matching decoder, the frame files are still saved and the YSF card names the setting you need.

## Decoder settings and frame formats

| Mode | Frames | Record | Format name | Written by |
| --- | --- | --- | --- | --- |
| `dmr` | AMBE+2, 72 bits per 20 ms | 10 bytes | `dmr-ambe72-v1`, [DMR frames file](../reference/dmr-frames.md) | `dmr`, YSF V/D 1 and V/D 2 |
| `p25` | IMBE, 144 bits per 20 ms | 19 bytes | `p25-imbe144-v1`, [P25 frames file](../reference/p25-frames.md) | [`p25`](../features/analysis/p25.md), YSF Voice FR |
| `nxdn` | AMBE+2, 72 bits per 20 ms | 10 bytes | `nxdn-ambe72-v1`, [NXDN frames file](../reference/nxdn-frames.md) | [`nxdn`](../features/analysis/nxdn.md) (NXDN48 and half-rate NXDN96) |
| `dpmr` | AMBE+2, 72 bits per 20 ms | 10 bytes | `dpmr-ambe72-v1`, [dPMR frames file](../reference/dpmr-frames.md) | [`dpmr`](../features/analysis/dpmr.md) (direct voice) |

An encrypted P25 call's or a ciphered NXDN call's frames are
written but never handed to the decoder; nor are those of a dPMR call that is not marked as standard content.
Full-rate NXDN96 voice is unsupported. A decoder that reads the DMR frames file reads the NXDN and dPMR ones
unchanged: the record is the same.

## What your decoder must do

It is a program that reads one file and writes one file.

| | |
| --- | --- |
| **Input** | The mode's frames file for the over being decoded: one record per 20 ms voice frame (10 bytes for DMR, NXDN and dPMR, 19 for P25), erasures marked. The formats are in the table above. |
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
sdr-workbench decoder set p25 --timeout 120 -- /absolute/path/to/program --in {frames} --out={wav}
sdr-workbench decoder set nxdn -- /absolute/path/to/program {frames} {wav}
sdr-workbench decoder set dpmr -- /absolute/path/to/program {frames} {wav}
```

The setting goes in your workbench config (`~/.config/sdr-workbench/config.json`, key `decoders.dmr`, `decoders.p25`,
`decoders.nxdn` or `decoders.dpmr`), never in a project, and its other keys are kept. They can be the same program or different ones. Each of the two placeholders must appear in an argument. Restart a running
workbench to make it use a new setting.

Check it before you rely on it. `test` takes a frames file, or a run folder (it picks the first key-up of the newest
analysis revision that has frames, DMR first). It reads the mode from the `format` in the `{n}.json` beside the frames
file; a frames file with no `.json` is taken as DMR, and `--mode` says it outright:

```bash
sdr-workbench decoder test ~/.local/share/sdr-workbench/runs/<project>/<run>
sdr-workbench decoder test path/to/3.frames --out heard.wav   # keep the WAV to listen to
sdr-workbench decoder test path/to/3.frames --mode p25
```

It prints the frames and erasures, the WAV length, the level, and the end of the decoder's error output, and exits
non-zero with the reason when the decoder fails.

```bash
sdr-workbench decoder show        # every mode: set or not
sdr-workbench decoder clear p25   # that mode goes back to "Voice not decoded"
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

The header's **⋯** menu has one line per mode: "DMR voice: <program name>" or "P25 voice: not set".

Use the main Inspector player to listen across a joined digital key-up. The decoder runs for each eligible over.
Playback keeps quiet gaps and failed overs silent and continues into later decoded voice. A single over uses its
primary WAV at the saved voice start.

Open the mode card for the Decoded voice row. Its WAV and MP3 describe the primary over and are stored in the
revision folder named for the mode. Older combined DMR and M17 results play from their original `fsk4/` folder.
