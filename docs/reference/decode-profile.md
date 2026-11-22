# Decode profile

A decode profile tells the `fsk2` analyser what a 2-FSK frame looks like: the sync word, the frame lengths, the CRC
variants, the bit order and tone polarity to try, and the fields to read. It replaces the constants the bench
prototype had hard-coded. A profile is one JSON file named `<name>@<version>.json`.

## Where profiles are found

`workbench.profiles.resolve_profile(ref, project_dir=None, data_dir=None)` looks for `<name>@<version>.json` in this
order and takes the first match:

1. `<project>/decode-profiles/` (a project's own profiles; the analysis worker passes the run's project folder from
   its `project_snapshot`, and the project's `decode_profiles` list names the refs to try)
2. `<data>/decode-profiles/` (shared by every project on this computer)
3. `src/workbench/builtin/decode-profiles/` (shipped with the workbench: only `bk4819-2fsk@1`)

A missing profile raises `ProfileError` whose message lists the folders searched. A file whose JSON says another
`name@version` than its file name is refused. `fsk2` turns a profile error into an error result for each key-up
rather than failing the run.

## Inferred and verified

`status: "inferred"` puts an **inferred** badge on every decode and the note `inferred` on the `fsk2` result.
Set `status: "verified"` and `"verified_by": "<run id>"` once a real capture has decoded with that profile. A
verified profile names the run, so a reader can look it up.

## Format

```json
{"name": "bk4819-2fsk", "version": 1, "status": "inferred",
 "modulation": "2fsk", "bit_rates": [450, 700, 1200],
 "preamble": {"byte": "0x55", "min_bits": 32},
 "sync": "3072576C",
 "length": {"field": "frame_len", "one_of": [16, 44, 128], "excludes": "crc"},
 "crc": [{"name": "ccitt-false", "poly": "0x1021", "init": "0xFFFF", "reflect": false, "over": "frame"},
         {"name": "xmodem", "poly": "0x1021", "init": "0x0000", "reflect": false, "over": "frame"},
         {"name": "aug-ccitt", "poly": "0x1021", "init": "0x1D0F", "reflect": false, "over": "frame"},
         {"name": "kermit", "poly": "0x1021", "init": "0x0000", "reflect": true, "over": "frame"}],
 "try": {"bit_orders": ["msb", "lsb"], "polarities": ["high_is_1", "high_is_0"], "crc_byte_order": ["be", "le"]},
 "fields": [{"name": "version", "at": 0, "type": "u8", "expect": 1, "gate": true},
            {"name": "frame_len", "at": 1, "type": "u8"},
            {"name": "seq", "at": 2, "type": "u16le"},
            {"name": "text", "at": 4, "type": "ascii", "to": "frame_len"}]}
```

That is the built-in `bk4819-2fsk@1` in full. It reproduces the prototype exactly.

| Key | Meaning |
| --- | --- |
| `name`, `version` | Lower-case letters, digits, `-` and `_`; a whole number from 1 |
| `status`, `verified_by` | `inferred` or `verified`; a verified profile needs `verified_by` |
| `modulation` | `2fsk` (the only one) |
| `bit_rates` | The nominal bit rates. `fsk2` reports the nearest as `bit_rate_nominal`; the search itself measures the rate |
| `preamble` | `byte` and `min_bits` of the preamble. Documentation for now: the decoder looks for the sync word and does not check the preamble |
| `sync` | The sync word as hex, taken from the bits in the order being tried |
| `length` | `one_of`: the allowed frame lengths in bytes. `field`: the field holding the length (default `frame_len` when there is a field of that name; a profile with one fixed length may leave it out). `excludes: "crc"` means the length does not count the two CRC bytes that follow |
| `crc` | CRC-16 variants tried in order: `name`, `poly`, `init`, `reflect`, `over` (`frame`: the frame bytes), and optionally `appended_by` (a note, for example `chip`). Numbers are integers or `0x` strings |
| `try` | What to try: `bit_orders` (`msb`, `lsb`), `polarities` (`high_is_1`, `high_is_0`) and `crc_byte_order` (`be`, `le`: the two CRC bytes big- or little-endian). A CRC that matches little-endian is reported as `<name>-le` |
| `fields` | The frame's fields, offsets in bytes from the first byte after the sync word |

### Fields

`name`, `at`, `type`, and optionally `to`, `expect`, `gate` and `note`.

- Types: `u8`, `u16le`, `u16be`, `u32le`, `u32be` (numbers), `ascii` (printable characters, anything else a dot) and
  `hex`. `ascii` and `hex` run from `at` to `to`, which is a field name (its value is a byte index) or a byte index;
  without `to` they run to the end of the frame.
- `expect` is the value a reader would expect. A mismatch adds a note ("version 2, expected 1") and never a verdict.
- `gate: true` (needs `expect`) makes a mismatch reject the candidate frame instead. The prototype's
  `raw[0] == 1` check is the `version` gate in `@1`.
- `note` is free text for people.

Unknown keys are refused at every level, with the key named. A project's own `@2` (the UV-5R messaging frame, with
`appended_by: "chip"` on its CRC entry and a `note` on its fields) loads: both keys are accepted. It is a custom
block in that project and is not built in.

## What `fsk2` returns

`fsk2` runs the profile on each key-up and returns `looks_like_fsk`, `sync_found`, `crc_ok`, `crc`, `bit_rate`,
`bit_rate_nominal`, the tones, `bit_order`, `polarity`, `length`, `payload_hex`, `text`, `text_stripped`, `profile`
(`name@version`), `profile_status` and `fields` (the field values, for example `fields.seq`; empty unless a frame of
an allowed length was found). A project's tests read `crc_ok` and `fields.<name>`. See
[fsk2](../features/analysis/README.md).
