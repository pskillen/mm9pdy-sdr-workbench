# Open the workbench in a browser

Start the workbench with `sdr-workbench serve`. Open the pairing link printed in the terminal, or run
`sdr-workbench open` from a second terminal for a server running on loopback. The header shows
**Connected: this browser** when the page is ready. The page follows your system's light or dark appearance.

On desktop, **Bench** shows Run, Live, Results and Inspector together. **Project**, **Runs** and **Compare**
have their own views. On a phone, use the bottom tabs to move between **Steps**, **Live**, **Results**,
**Project** and **Runs**. The free-run controls are in **Run** on the desktop and **Steps** on a phone.

On a phone, the header shows **Connected** when the page is ready. Open **Device options** (⋯) to see the
current project.

## Record a free run

1. In **Run**, enter the channel frequency. For example, `433.4M` means 433.400 MHz.
2. Choose **Auto** or **Manual** gain. For manual gain, enter a value in dB. A gain of 0 selects Auto.
   Digital AGC is a separate checkbox supported by librtlsdr.
3. Set the PPM correction, sample rate and maximum length in seconds. The estimate below the sample rate shows
   how much time will fit on disk at that rate. Add a label if you want the band to show a name for the run.
4. Choose **Start**. The band shows **LISTENING**, **REC** and the capture clock as samples arrive. **CLIP**
   appears when more than 1% of I/Q bytes clip in the latest counter window. When the recorder detects gaps,
   the band shows the total missing time, how many gaps it detected and when the latest gap appeared on the capture clock.
5. Choose **Stop** in the band. The controls return to **IDLE**. **STOPPED** accompanies the saved totals.

If the band turns red and says **NOT RECORDING**, read the Run card for the cause and steps to try.
**Try again** uses the settings already entered. Choose **Edit settings** to change them before retrying.
If the workbench could not save the recording status, check the recording disk. **Try again** saves the previous
run's status before starting a new run.
Use `sdr-workbench serve --demo` to try the controls with synthetic samples.

## Pair a phone

1. Start the workbench with `sdr-workbench serve --lan <address>`, using the computer's private LAN address.
2. Open the printed link on the computer and choose **Pair phone**.
3. On the same Wi-Fi, scan the QR code or open the displayed link on the phone. The desktop header shows the
   phone once it connects.

To revoke access, open **Device options** (⋯) and choose **Forget all devices**. Confirm to sign out every
paired browser, including the one you're using. Run `sdr-workbench pair` to get the new link and QR code.

See the [LAN access guide](../features/lan-access/README.md) for bind options and command-line pairing.
