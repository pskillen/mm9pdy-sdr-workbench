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

`delay_s` is how long the fake reader waits (0–30 s); only the fake engine uses it. With `serve --demo`, set
`WORKBENCH_DEMO_ANTHROPIC_LINE=1` to show the Claude API reader line in screenshots without calling the API.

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
computer"** on every draft that uses this reader. Shot thumbnails show the whole frame; a server crop of the rows band is
available at `GET …/{id}.jpg?part=rows` when the reader extra is installed (not sent to Claude).

### Models

Only **`claude-sonnet-5-5`** (default) and **`claude-opus-5-5`** are accepted. Haiku is not accurate enough to read
radio screens: use Sonnet or Opus.

### Cost (indicative)

About one D890 screen ≈ **$0.01** on Sonnet 5.5 (spike K2 measured ~$0.004 per photo on whole frames); a 13-screen
dPMR log is on the order of **$0.10**. Opus is roughly double. A failed or timed-out call may retry once, so one read
can take up to about 60 s and count as two API requests.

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
| Photos not allowed | The Claude reader sends photos to the Claude API: set screen_reader.anthropic.send_photos to true to allow it |

### Known confusion marks

After the API answer, the server marks **lookalike letters** in rows that look like hex (only digits, A–F and those
lookalikes, with at least one digit and at most two lookalikes): **O**, **l**, **I**, **S**, and **B** when every other
letter in the row is A–F. Real digits are not marked. They show as wavy
underlines like the reader's own `unsure` marks. Em dash, en dash and Cyrillic п from the model are folded to `-` and
`n`.

### Local reader

A local on-machine reader is planned later; it is not part of this release.