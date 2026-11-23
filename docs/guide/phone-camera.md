# Phone camera: install the workbench certificate once

A phone's browser offers the camera only on a page it treats as secure. When the workbench listens on a LAN address
it serves HTTPS with a certificate signed by its own private certificate authority (CA). Install that CA on the
phone once; after that the pairing link has a clean padlock and the page can ask for the camera.

The CA can only vouch for private addresses (`10.x`, `172.16-31.x`, `192.168.x`, `127.x`, `::1`, `fd00::/8`) and
`localhost`, so installing it does not let anyone impersonate a public site.

## Once per phone

1. Start the workbench on your LAN address: `sdr-workbench serve --lan <address>`. The terminal prints an
   `https://` pairing link. Run `sdr-workbench tls ca` to see the CA's fingerprint.
2. **First check, Android 17 and later:** Chrome needs the system **Local network** permission (Settings, Apps,
   Chrome, Permissions; some phones call it **Nearby devices**) to reach any computer on your Wi-Fi. Without it
   Chrome shows `ERR_TOO_MANY_RETRIES` and nothing reaches the workbench. If it looks on but fails, switch it off and
   on again.
3. Open the pairing link on the phone (scan the QR code under **Pair phone**). The browser warns that the connection
   is not private. Choose **Advanced**, then **Proceed**. This is only for the first visit.
4. The page shows **Install the workbench certificate to use the camera**. Choose **Download certificate**. (The
   `.crt` file is the one Android's picker accepts; **PEM copy** is the same certificate as `.pem`.)
5. Open Settings and search for "certificate". Choose **Install a certificate**, then **CA certificate**, and pick
   the downloaded file. Android warns that the network may be monitored: that is expected for any CA you install.
6. Compare the fingerprint Android shows with the one printed by `sdr-workbench tls ca` on the computer. They must
   match. The fingerprint on the page is only a convenience after the connection is trusted.
7. Reload the workbench page. The banner turns into a short confirmation you can **Dismiss**; the padlock is clean.

Chrome keeps a camera permission you grant to the page across reloads. Firefox on Android reaches the workbench but
offers no zoom or focus controls (the workbench zooms digitally instead) and asks for the camera again on every load,
so use Chrome. If the camera is blocked later, Chrome's padlock, Permissions, Camera lets you allow it again.

## What uses the camera

The workbench asks for the rear camera only when you tap **Open camera** on a screen-log step, and stops it when you
leave the sheet or the page is hidden. See [the phone capture sheet](../features/screen-logs/capture.md) for what the
sheet does and what it says when the camera is not available. A page that is not secure gets **Take a photo** (the
phone's camera app) instead of the live camera.

## On a desktop browser

A desktop browser that opens the workbench by its LAN address needs the same CA once. In Chrome on Linux: Settings,
Privacy and security, Security, **Manage certificates**, **Authorities**, **Import**, and pick `ca.pem` from
`sdr-workbench tls ca` (the path it prints). A desktop browser on loopback (`http://127.0.0.1`) needs nothing.

## When the address changes

A new DHCP lease changes your computer's address. The workbench makes a new server certificate for the new address
at start; the CA stays the same, so the phone needs nothing new. Pair again with the new link.

## Removing it

Delete the certificate on the phone (Settings, search "trusted credentials", User, tap the workbench CA, Remove).
`sdr-workbench tls rotate-ca --yes` makes a new CA and invalidates the old one on every device: each phone then needs
the new CA.

## Developer stop-gap

For development only, without installing anything, Chrome can treat one HTTP origin as secure through
`chrome://flags/#unsafely-treat-insecure-origin-as-secure`. It weakens that browser; prefer the CA.

See [LAN access](../features/lan-access/README.md) for the HTTPS details and troubleshooting.
