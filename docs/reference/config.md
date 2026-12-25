# Workbench config

`~/.config/sdr-workbench/config.json` (or the file named by `--config`). Every key is optional. Unknown keys are an
error. The commands that write it (`projects add`, `decoder set`) keep every other key as it was.

| Key | Default | Meaning |
| --- | --- | --- |
| `bind`, `port` | `127.0.0.1`, `8766` | Where `serve` listens (`--lan` and `--port` override) |
| `tls` | `auto` | `auto`, `on` or `off`: HTTPS on a LAN bind, plain HTTP on loopback |
| `public_url` | none | The https address a reverse proxy serves the workbench at; see [public URL](../features/public-url/README.md) |
| `auth` | `token` | How a request to `public_url` signs in: `token`, `cloudflare` (Cloudflare Access) or `off`; see [sign-in modes](../features/public-url/README.md#sign-in-modes) |
| `cloudflare` | `{}` | For `auth` `cloudflare`: `team` (the `<team>` of `<team>.cloudflareaccess.com`) and `aud` (the Access application's AUD tag) |
| `cookie_days` | `365` | Lifetime of the pairing cookie, 1 to 3650 days |
| `data_dir` | `~/.local/share/sdr-workbench` | Where runs and the pairing secret live (`--data` overrides) |
| `disk_cap_bytes` | 10 GiB | Recording refuses to start above this much run data |
| `recorder` | `librtlsdr` | `librtlsdr` or `rtl_sdr` |
| `dongle` | | Defaults for `gain_db`, `digital_agc`, `ppm`, `sample_rate`, `offset_hz` |
| `default_frequency_hz` | 433.4 MHz | Starting frequency of a free run |
| `projects` | `[]` | Registered project folders (`sdr-workbench projects add`) |
| `plugin_memory_bytes` | 2 GiB | Address-space limit of each project analyser |
| `screen_reader` | off | The screen-log reader: `engine`, `delay_s`, `anthropic` (see [readers](../features/screen-logs/readers.md)) |
| `mesh_keys` | `{}` | Names of owner channel keys and public MeshCore hashtags; see below |
| `decoders` | `{}` | The owner's own voice decoders, one per mode: `dmr`, `p25`, `nxdn`, `dpmr`. Any other key is an error |

## `decoders.dmr`, `decoders.p25`, `decoders.nxdn`, `decoders.dpmr`

```json
{"decoders": {"dmr": {"argv": ["/abs/path/to/program", "{frames}", "{wav}"], "timeout_s": 60}}}
```

Every mode has the same shape. Each is optional; a mode with none set leaves its key-ups at "Voice not decoded".

| Field | Meaning |
| --- | --- |
| `argv` | The program and its arguments. `argv[0]` must be an absolute path to an existing executable file. `{frames}` and `{wav}` are replaced inside any later argument and each must appear at least once |
| `timeout_s` | Seconds before the program is stopped. Above 0 and up to 600; default 60 |

It is checked when the config loads, so a program that has been moved stops the server with a plain message; repair it
with `sdr-workbench decoder set` or `decoder clear` (they work on a config that no longer loads). Set it with
`sdr-workbench decoder set <mode> -- <argv>`; the contract is in [Voice decoder](../guide/voice-decoder.md). It is read
only from this file, never from a project, and the analysis worker uses the setting the server started with.

## `mesh_keys`

```json
{"mesh_keys": {
  "meshtastic": [{"name": "home", "key_env": "WORKBENCH_MT_HOME", "channel": "Home"}],
  "meshcore": [{"name": "club", "key_env": "WORKBENCH_MC_CLUB"}],
  "meshcore_hashtags": ["#scotland"]
}}
```

Each protocol accepts up to eight keys. Names are unique within each protocol and use lowercase letters,
digits, underscores or hyphens, starting with a letter or digit (up to 32 characters). `key_env` names an
environment variable; it contains the key value, not the config file. Meshtastic accepts app-style base64
of one, 16 or 32 bytes, or 32 or 64 hex characters. The optional `channel` matches the channel hash.
MeshCore accepts base64 or hex of 16 bytes. Hashtag names are public and require no secret.

For example, configure a systemd service with `EnvironmentFile=/path/to/workbench-keys.env`, and put
`WORKBENCH_MT_HOME=<base64 key>` in that file. Restart the server after changing its environment or config,
then re-analyse. Anyone who can read that file or the server environment can read the key. A project action
that names the same variable receives it, as with any other secret. Results can contain decrypted messages;
the key values themselves are not stored in results or exports.
