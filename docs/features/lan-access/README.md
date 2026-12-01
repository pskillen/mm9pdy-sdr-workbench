# LAN access

**Status:** Done

Run the workbench on the loopback interface for local use, or bind it to one private address assigned to the
computer to pair a phone on the LAN. Keep the listener off the internet; to reach the workbench from outside, use a
[reverse proxy and a public address](../public-url/README.md).

## Pairing and authentication

- The CLI and server share a 32-character token stored in the data directory. `sdr-workbench token` prints it for
  headless use, including over SSH.
- A pairing link carries the token in `?t=`. A valid link returns a pairing confirmation page with `Cache-Control: no-store`
  and sets the `wb` cookie. The page refreshes to the same path without `t` and provides a **Paired. Continue** link
  to that address. The cookie holds an HMAC derived from the token and is issued with `HttpOnly`, `SameSite=Strict`
  and `Path=/`, with `Max-Age` of `cookie_days` days (default 365), and with `Secure` when the pairing request
  arrived over HTTPS.
- Scripts can send `Authorization: Bearer <token>`. Every device needs authentication, including localhost.
- Rotation replaces the secret. Existing cookies and Bearer tokens stop working on the next request. Pair again
  with the new link.

## HTTPS

A phone's browser offers the camera only on a secure page, so a listener on a LAN address serves **HTTPS by
default**; a loopback listener stays plain HTTP. The config key `tls` is `auto` (the default: on for a LAN bind, off
for loopback), `on` or `off`, and `serve --tls` / `--no-tls` overrides it for one run. `serve` prints one line
to stderr when HTTPS is on. There is one listener: a plain-HTTP request to an HTTPS port fails, and the workbench
never redirects it (a redirect would be one more unauthenticated endpoint).

Copy buttons work on loopback and on HTTPS with the CA installed; on plain HTTP or before the CA is trusted they fall
back to a box with the text selected ([copy-reference](../copy-reference/README.md)).

The certificates come from the workbench itself (made in-process; no `openssl` or other command):

- **A private CA**, made on first use: EC P-256, valid 10 years, `CA:true` with path length 0, key usage limited to
  signing certificates, and **critical name constraints** that permit only `10.0.0.0/8`, `172.16.0.0/12`,
  `192.168.0.0/16`, `127.0.0.0/8`, `::1`, `fd00::/8` and the DNS name `localhost`. A stolen CA key can therefore
  vouch for no public site. The owner installs the CA on each phone (and desktop browser) once; see the
  [phone camera guide](../../guide/phone-camera.md).
- **A server certificate** signed by it: EC P-256, 397 days, names the bind address, `127.0.0.1` and `localhost`,
  `serverAuth` only. It is **reissued at start** when the bind address is not among its names (a new DHCP lease) or
  it expires within 30 days. The CA is never changed by that, so the phone needs nothing new. An address outside the
  CA's constraints (for example `169.254.x.x`) is refused with a plain message; use `--no-tls` for it.
- `sdr-workbench tls setup` makes both for the configured bind address and prints the CA path and fingerprint;
  `tls ca [--json]` prints the CA path, SHA-256 fingerprint (colon-separated, as Android and Chrome show it) and
  expiry; `tls rotate-ca --yes` makes a new CA, which every phone must install again (restart a running workbench).

The page has three token-checked routes for the CA: `GET /api/tls` returns `{"on", "fingerprint", "not_after"}`, and
`GET /api/tls/ca.crt` (DER, `application/x-x509-ca-cert`, which Android's certificate picker accepts) and
`GET /api/tls/ca.pem` (PEM) return the CA certificate as an attachment with `Cache-Control: no-store`. Both
download routes answer 404 when HTTPS is off. No route serves a key or takes a file name. On an HTTPS page that its
browser does not yet trust, a **certificate banner** offers the download, the fingerprint to compare with
`sdr-workbench tls ca` on the computer (the value on the page is a convenience once the connection is trusted), and
the Android steps; a browser that already trusts the workbench sees a one-time hint it can dismiss (remembered per
browser).

## Request checks

| Check | Rule |
| --- | --- |
| Bind | Defaults to `127.0.0.1:8766`. `--lan ADDRESS` or config `bind` selects one numeric private or loopback address. Wildcards and public addresses are refused. The OS bind must succeed on the selected address. |
| Host | Must match the bind address, `localhost` or `127.0.0.1`, optionally with a port, or the host of a configured [`public_url`](../public-url/README.md). Invalid hosts get 400. |
| Token | A pairing GET needs the current query token. Other requests need the Bearer token or the derived cookie. Missing or invalid credentials get 401. On the public address with `auth` `cloudflare` or `off` the [sign-in mode](../public-url/README.md#sign-in-modes) applies instead. |
| Origin | Cookie-authenticated POST, PUT, PATCH, DELETE and WebSocket upgrades require an Origin whose host and port match Host (for the public host, exactly the public origin). Missing or foreign origins get 403. Bearer authentication uses Host and token checks. |
| WebSocket rotation | The workbench checks the token every second and closes sockets using a revoked token with code 4401 (not sockets the gateway signed in on the public address). |
| CORS | Preflights get 403. The server offers no cross-origin access. |
| Response headers | Responses include `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and a Content Security Policy for same-origin resources. |

`GET /api/health` returns the package version and source commit when available. `GET /api/pair` returns `{"url", "auth"}` and
`"public": true` when the link is at the public address: the pairing URL (the public address when `public_url` is set
and `auth` is `token`, else `https://` when the page was served over HTTPS), and `auth`, the
[sign-in mode](../public-url/README.md#sign-in-modes) of the public address. `GET /api/pair.svg` renders its QR code.
Both are refused (403) on a public address that signs in through the gateway.
`POST /api/token/rotate` rotates the token and returns 204.

## CLI

- `sdr-workbench serve` starts the server and prints the pairing URL. Pass `--lan ADDRESS` for a phone or
  `--port 0` for a free port. `--tls` / `--no-tls` chooses HTTPS or plain HTTP for the run (default: HTTPS on a LAN
  address, HTTP on loopback).
- `sdr-workbench pair` prints the URL and terminal QR code. Use `--no-qr` for just the URL on stdout or
  `--json` for the URL, host, port, token and `auth`. The CLI uses the running server's address if available and
  writes address and LAN status notes to stderr. The link is `https://` when the running server serves HTTPS (or,
  with no server running, when the config would).
- `sdr-workbench open` opens the running server's loopback pairing URL in the default browser. Start the server
  first with `sdr-workbench serve`. For a LAN bind, use the link from `sdr-workbench pair`.
- `sdr-workbench tls setup | ca | rotate-ca`: the workbench CA, as described under HTTPS.
- `sdr-workbench token --rotate` prompts for confirmation. Use `--yes` in a script.

Pass global `--config` and `--data` before the subcommand. The default config is
`~/.config/sdr-workbench/config.json`. Paths in that file are relative to its directory unless absolute.
`--data` overrides the config's data directory.

## Storage

The default data directory is `~/.local/share/sdr-workbench`. A missing directory is created with mode `0700`.

| File | Contents and lifetime |
| --- | --- |
| `secret` | One lowercase hexadecimal token and a newline. Must be a regular file owned by the current user with mode `0600`. Rotation replaces it atomically. |
| `server.json` | Host, actual port, whether it serves HTTPS, the public address if any, PID and start time. Published atomically at startup and removed on shutdown. |
| `tls/` | Mode `0700`. `ca.pem` and `server.pem` (public), `ca-key.pem` and `server-key.pem` (mode `0600`, checked like `secret`: a regular file owned by the current user, else the server refuses to start and names the fix). Made on first HTTPS start. |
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

For HTTPS, serve on a private address and trust the workbench CA (this uses loopback, which `--tls` allows):

```bash
"$WB" --config "$D/config.json" --data "$D" serve --lan 127.0.0.1 --port 0 --tls &
PID=$!
```

Wait for the `https://` pairing URL, then:

```bash
PORT=$(.venv/bin/python -c 'import json, sys; print(json.load(open(sys.argv[1]))["port"])' "$D/server.json")
curl --noproxy '*' --cacert "$D/tls/ca.pem" -s -w '\n%{http_code}\n' "https://127.0.0.1:$PORT/api/health"  # 401 JSON
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:$PORT/api/health"               # fails, no redirect
openssl x509 -in "$D/tls/ca.pem" -noout -text   # CA:TRUE, pathlen:0, critical Name Constraints (a manual check only)
kill "$PID"
```

## Troubleshooting

- **Android Chrome shows `ERR_TOO_MANY_RETRIES` and nothing reaches the server.** Check this first: Android 17's
  Chrome needs the system **Local network** permission (Settings, Apps, Chrome, Permissions; some phones call it
  **Nearby devices**) to reach any LAN address, HTTP or HTTPS. If it is already on, switch it off and on again.
- The browser warns that the connection is not private: install the CA ([phone camera guide](../../guide/phone-camera.md)),
  or choose Advanced, then Proceed for the first visit.
- The camera is still missing after installing the CA: reload, and compare Android's fingerprint with the one from
  `sdr-workbench tls ca` on the computer.
- After switching a paired phone back to `--no-tls` on the same address, clear site data for that address so the
  browser can pair again.

## Known gaps

HTTPS covers the LAN listener when the CA is installed; until a browser trusts it, a person on the Wi-Fi who can
intercept the first visit could read the pairing link. Install the CA before pairing from a shared network.

Browsers send the `wb` cookie to every port on the same host, so another local web service could read it.

The test bind can accept an address the host does not own when `ip_nonlocal_bind` is enabled.
