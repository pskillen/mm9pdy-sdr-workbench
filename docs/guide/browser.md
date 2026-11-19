# Open the workbench in a browser

Start the workbench with `sdr-workbench serve`. Open the pairing link printed in the terminal, or run
`sdr-workbench open` from a second terminal for a server running on loopback. The header shows
**Connected: this browser** when the page is ready. The page follows your system's light or dark appearance.

On desktop, **Bench** shows Run, Live, Results and Inspector together. **Project**, **Runs** and **Compare**
have their own views. On a phone, use the bottom tabs to move between **Steps**, **Live**, **Results**,
**Project** and **Runs**. These views currently show placeholders.

On a phone, the header shows **Connected** when the page is ready. Open **Device options** (⋯) to see the
current project.

## Pair a phone

1. Start the workbench with `sdr-workbench serve --lan <address>`, using the computer's private LAN address.
2. Open the printed link on the computer and choose **Pair phone**.
3. On the same Wi-Fi, scan the QR code or open the displayed link on the phone. The desktop header shows the
   phone once it connects.

To revoke access, open **Device options** (⋯) and choose **Forget all devices**. Confirm to sign out every
paired browser, including the one you're using. Run `sdr-workbench pair` to get the new link and QR code.

See the [LAN access guide](../features/lan-access/README.md) for bind options and command-line pairing.
