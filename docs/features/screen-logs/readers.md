# Screen log readers

Screen readers turn each photographed screen into editable rows in the background. The workbench never keys a radio
and never sends anything to a reader until you turn one on in `config.json`.

## Off (default)

`"screen_reader": {"engine": "off"}` or an empty setting. Photos are kept and you type the log. The panel says "No
reader is set up: type the rows" and opens the text box by itself.

## Demo reader

`--demo` uses `fake` when `screen_reader` is not set: sample rows from the preset, four per shot, with one doubtful
character so you can try the panel. For a normal server:

```json
"screen_reader": {"engine": "fake", "delay_s": 0}
```

`delay_s` is how long the fake reader waits (0–30 s); only the fake engine uses it.

## Claude API reader (opt-in)

Reading happens on the server. Install the extra into the server's virtual environment:

```bash
uv pip install --python .venv/bin/python -e '.[reader]'
```

Turn it on in `config.json` (default model Claude Sonnet 5.5):

```json
"screen_reader": {
  "engine": "anthropic",
  "anthropic": {
    "model": "claude-sonnet-5-5",
    "key_env": "ANTHROPIC_API_KEY",
    "send_photos": true
  }
}
```

Start the workbench with the API key in its environment only (never in the config file):

```bash
ANTHROPIC_API_KEY=… sdr-workbench serve
```

The key is read once when the server starts and never sent to a browser, written to `run.json`, `draft.json` or a log
line.

### What leaves the computer

With `send_photos: true`, each read sends **one JPEG of the whole camera frame** for that shot to the Claude API,
with preset instructions. Nothing else leaves the machine. The panel says **"Read by the Claude API: photos leave this
computer"** on every draft that uses this reader. Thumbnails in Review use a server crop of the rows band
(`GET …/{id}.jpg?part=rows`) when the reader extra is installed; that crop is not sent to Claude (per spike K2, the
whole frame reads at least as well).

### Models

- **`claude-sonnet-5-5`** (default) — good balance of speed and accuracy on D890 list screens.
- **`claude-opus-5-5`** — about twice the cost; use when Sonnet misses a difficult screen.

Model id must match `claude-…` (no date suffix). Haiku is not recommended for screen logs.

### Cost (indicative)

About one D890 screen ≈ **$0.01** on Sonnet 5.5 (spike K2 measured ~$0.004 per photo on whole frames); a 13-screen
dPMR log is on the order of **$0.10**. Opus is roughly double; Haiku is much cheaper but less reliable.

### Errors on the page

| Situation | What you see |
| --- | --- |
| API decline | The Claude API declined to read this screen. Type the rows. |
| Output cut off | The reading was cut short. Read again. |
| Bad key | The API key was refused |
| Rate limit | The Claude API is busy. Read again in a minute. |
| Network | Could not reach the Claude API |
| Other API fault | The Claude API could not read this (error …) |
| Over 30 s | Not read: it took too long |
| Reader not installed | The Claude reader needs the reader extra: pip install 'sdr-workbench[reader]' |
| Key missing | `ANTHROPIC_API_KEY is not set` (or your `key_env` name) |
| Photos not allowed | Set `send_photos` to true in config |

### Known confusion marks

After the API answer, the server marks positions that are often confused on radio fonts when the row is otherwise hex
or digits: **0/O**, **1/l/I**, **5/S**, **8/B**. They show as wavy underlines like the reader's own `unsure` marks.
Em dash and en dash from the model are folded to `-`.

### Local reader

A local on-machine reader is planned later; it is not part of this release.