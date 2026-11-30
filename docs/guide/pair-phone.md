# Pair your phone

A phone at the bench lets you follow the steps, stamp markers and photograph a radio's screen while the radio is in
your other hand. A phone and a desktop paired to one workbench move together.

About 2 minutes · desktop and phone on the same Wi-Fi · the workbench started with `--lan`.

**You are here:** the Bench on the desktop, with a workbench that listens on the LAN.

## Steps

1. Start the workbench with your computer's private LAN address:

   ```bash
   sdr-workbench serve --lan 192.168.1.20
   ```

   The link it prints is `https://`; the workbench makes its own certificate. The first time, the browser warns:
   choose Advanced, then Proceed. To install the certificate once (the phone camera needs it) see
   [the phone camera guide](phone-camera.md).

2. On the desktop, press **Pair phone** in the header (or run `sdr-workbench pair`).

   ![The Pair phone dialog. This test server is not on the LAN, so it says to start with --lan; on a LAN server it shows a QR code and the link](img/pair-phone.png)

   On a LAN server the dialog says "scan this code with your phone's camera" and shows the code and the link.

3. Scan the code with the phone. It opens the same workbench and keeps a cookie, so the token leaves the address bar.

## You should now see

The phone with the Bench's tabs along the bottom, and **Connected** in its header. Press **Start guided run** on one
device and the other follows.

![The phone during a guided run: the Steps tab, the main button and Stop docked above the tab bar](img/guided-run-phone.png)

## On a phone

There is no **Pair phone** button on a phone; pairing starts on the desktop. **⋯** on the phone holds **Forget all
devices**.

## If it went wrong

| You see | It means | Do |
| --- | --- | --- |
| The dialog says "Start the workbench with --lan" | The server listens on this computer only | Restart with `--lan <your LAN address>` |
| The phone cannot open the link | Not on the same Wi-Fi, or a firewall | Check both are on the same network |
| A certificate warning | The workbench's own certificate | Proceed once, or install it: [phone camera](phone-camera.md) |
| You need to cut a device off | | **⋯**, **Forget all devices**; every browser needs a new link (`sdr-workbench pair`) |

## Next

[Choose or switch a project](projects.md), [Run a guided run](guided-run.md). For bind options see
[LAN access](../features/lan-access/README.md).
