# LAN access

**Status:** Done

Run the workbench on the loopback interface for local use, or bind it to one private address assigned to the
computer to pair a phone on the LAN. Keep the listener off the internet.

## Pairing and authentication

- The CLI and server share a 32-character token stored in the data directory. `sdr-workbench token` prints it for
  headless use, including over SSH.
- A pairing link carries the token in `?t=`. A valid link returns a pairing confirmation page with `Cache-Control: no-store`
  and sets the `wb` cookie. The page refreshes to the same path without `t` and provides a **Paired. Continue** link
  to that address. The cookie holds an HMAC derived from the token and is issued with `HttpOnly`, `SameSite=Strict`
  and `Path=/`.
- Scripts can send `Authorization: Bearer <token>`. Every device needs authentication, including localhost.
- Rotation replaces the secret. Existing cookies and Bearer tokens stop working on the next request. Pair again
  with the new link.

## Request checks

| Check | Rule |
| --- | --- |
| Bind | Defaults to `127.0.0.1:8766`. `--lan ADDRESS` or config `bind` selects one numeric private or loopback address. Wildcards and public addresses are refused. The OS bind must succeed on the selected address. |
| Host | Must match the bind address, `localhost` or `127.0.0.1`, optionally with a port. Invalid hosts get 400. |
| Token | A pairing GET needs the current query token. Other requests need the Bearer token or the derived cookie. Missing or invalid credentials get 401. |
| Origin | Cookie-authenticated POST, PUT, PATCH, DELETE and WebSocket upgrades require an Origin whose host and port match Host. Missing or foreign origins get 403. Bearer authentication uses Host and token checks. |
| WebSocket rotation | The workbench checks the token every second and closes sockets using a revoked token with code 4401. |
| CORS | Preflights get 403. The server offers no cross-origin access. |
| Response headers | Responses include `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and a Content Security Policy for same-origin resources. |

`GET /api/health` returns the package version and source commit when available. `GET /api/pair` returns the
pairing URL and `GET /api/pair.svg` renders its QR code. `POST /api/token/rotate` rotates the token and returns 204.

## CLI

- `sdr-workbench serve` starts the server and prints the pairing URL. Pass `--lan ADDRESS` for a phone or
  `--port 0` for a free port.
- `sdr-workbench pair` prints the URL and terminal QR code. Use `--no-qr` for just the URL on stdout or
  `--json` for the URL, host, port and token. The CLI uses the running server's address if available and
  writes address and LAN status notes to stderr.
- `sdr-workbench open` opens the running server's loopback pairing URL in the default browser. Start the server
  first with `sdr-workbench serve`. For a LAN bind, use the link from `sdr-workbench pair`.
- `sdr-workbench token --rotate` prompts for confirmation. Use `--yes` in a script.

Pass global `--config` and `--data` before the subcommand. The default config is
`~/.config/sdr-workbench/config.json`. Paths in that file are relative to its directory unless absolute.
`--data` overrides the config's data directory.

## Storage

The default data directory is `~/.local/share/sdr-workbench`. A missing directory is created with mode `0700`.

| File | Contents and lifetime |
| --- | --- |
| `secret` | One lowercase hexadecimal token and a newline. Must be a regular file owned by the current user with mode `0600`. Rotation replaces it atomically. |
| `server.json` | Host, actual port, PID and start time. Published atomically at startup and removed on shutdown. |
| `workbench.lock` | An advisory lock held by the server to prevent a second server using the same directory. The file records the holder's PID while the lock is held. |

## Manual verification

```bash
D=$(mktemp -d)
WB=.venv/bin/sdr-workbench
"$WB" --config "$D/config.json" --data "$D" token
ls -l "$D/secret"
"$WB" --config "$D/config.json" --data "$D" pair --no-qr
"$WB" --config "$D/config.json" --data "$D" serve --port 0 &
PID=$!
```

Wait for the pairing URL, then check that the secret mode is `-rw-------` and that both requests behave as shown.

```bash
cat "$D/server.json"
PORT=$(.venv/bin/python -c 'import json, sys; print(json.load(open(sys.argv[1]))["port"])' "$D/server.json")
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:$PORT/api/health"   # 401
curl --noproxy '*' -s -H "Authorization: Bearer $("$WB" --config "$D/config.json" --data "$D" token)" \
  "http://127.0.0.1:$PORT/api/health"                                                        # version and git_sha
kill "$PID"
wait "$PID"
test ! -e "$D/server.json"
"$WB" --config "$D/config.json" --data "$D" serve --lan 0.0.0.0                              # exit 2
```

## Known gaps

LAN connections use plain HTTP. Someone able to monitor the Wi-Fi traffic can read the token. HTTPS is planned.

Browsers send the `wb` cookie to every port on the same host, so another local web service could read it.

The test bind can accept an address the host does not own when `ip_nonlocal_bind` is enabled.
