# Public address through a reverse proxy

**Status:** Done

Opt in to reach the workbench from outside the LAN, at an HTTPS address that a reverse proxy of your own serves,
for example `https://tools.example.com/sdr/`. It is off unless `public_url` is set. The workbench still listens only
on loopback or a private address, still asks every device for the pairing token, and has no accounts of its own.

**What you are responsible for.** Whatever stands in front of the proxy decides who on the internet can try the
workbench. Put a sign-in there (a Cloudflare Access policy, for example). A paired browser can start recordings,
delete runs and run a project's allow-listed commands, and those commands may make equipment transmit.

## Set it up

1. Add the address to `config.json`, with the base path the proxy serves it under:

   ```json
   {"public_url": "https://tools.example.com/sdr/"}
   ```

2. Start the workbench on the address the proxy forwards to:

   ```bash
   sdr-workbench serve --lan 127.0.0.1 --port 9701
   ```

3. Run `sdr-workbench pair` (or use **Pair phone**) and open the link. It points at the public address.

The proxy has to:

| Do | Why |
| --- | --- |
| Serve the address over HTTPS | The cookie is `Secure`, and the Origin check expects `https://`. |
| Strip the base path before forwarding | The workbench serves from `/`. |
| Send `Host` as the public host name | Any other name is refused with 400. |
| Pass WebSocket upgrades | The page's live state comes over `api/ws`. |
| Redirect `/sdr` to `/sdr/` | The page's links are relative to the trailing slash. |
| Allow request bodies of 8 MB | Screen-log photos; nginx stops at 1 MB by default. |

An nginx location that does this, with TLS handled in front of it:

```nginx
location /sdr/ {
    proxy_pass http://127.0.0.1:9701/;            # the trailing slash strips /sdr
    proxy_http_version 1.1;
    proxy_set_header Host tools.example.com;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;  # needs the usual `map $http_upgrade` block
    proxy_read_timeout 1h;
    client_max_body_size 8m;
}
```

The pairing link carries the token in its query, so keep it out of the proxy's access log (or protect the log).

## How it behaves

`public_url` is `https://`, a host name (not an IP address or `localhost`), an optional port and an optional path.
The workbench reads it at start; restart after changing it. A **public request** is one whose `Host` is that host
name (and port). The workbench does not read forwarded headers; the configured address says how the browser sees it.

| For a public request | Elsewhere (loopback, LAN) |
| --- | --- |
| A write or WebSocket upgrade needs `Origin` to be exactly the public origin | `Origin` must match `Host` |
| The pairing cookie is `Secure` with `Path` set to the base path (`/sdr/`) | `Path=/`, `Secure` over HTTPS |
| After pairing, the page goes to the public address | The same address, without the token |
| The LAN certificate banner and downloads are off | On when the listener serves HTTPS |

With `public_url` set, every pairing link (`serve`'s output, `sdr-workbench pair`, **Pair phone** and its QR code)
is the public one, whichever address the page was opened on. `sdr-workbench open` still opens the loopback address,
and the loopback or LAN address keeps working. `pair` follows the running server, not a config edited since.

Every URL the page asks for is relative, so it works at `/` and under a base path alike. The browser stores its
preferences under keys starting `sdr-workbench.`, so another tool on the same origin does not collide with them.

## One workbench per data directory

Only one server can use a data directory, and it has one listener. To publish a workbench that you also use on the
LAN, either point the proxy at the LAN listener's address, or serve on loopback and use the public address from the
phone. A second server on another data directory has its own token, runs and projects.

## Known gaps

- A browser keeps one cookie jar per host, so a tool at the root of the same host that also sets a cookie called
  `wb` would displace this one.
- Other tools on the same origin are not isolated from this one: their scripts can call it with the browser's
  cookie. Only share a host name with tools you trust.
- A slash added to the end of an API path is a 404, not a redirect.
