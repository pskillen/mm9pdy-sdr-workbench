# First look, no radio needed

Start the workbench on its test source, pair a browser and learn the screen. You do this once, before you trust it
with a real radio.

About 5 minutes · desktop · Python 3.14, `uv` and this repository checked out. No dongle needed.

**You are here:** a terminal in the repository.

## Steps

1. Install:

   ```bash
   uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e .
   source .venv/bin/activate
   ```

2. Start the workbench on the test source, with a temporary data folder so nothing of yours is touched (see
   [the test source](test-source.md)):

   ```bash
   dir=$(mktemp -d)
   sdr-workbench --config "$dir/config.json" --data "$dir" serve --port 0 --demo-scenario scenarios/two-keyups.json
   ```

   It prints an address with a token. Open it in a browser. The header says **Connected: this browser** and **Demo**.
   Every browser needs the token; nothing else is listening. A second terminal on the same computer can run
   `sdr-workbench open`.

   ![The Bench, idle, in the Default project](img/idle.png)

3. Read the screen. On the left is the **Run** card. On the right, the recorder strip (**IDLE**), then **Live**:
   three readouts, a spectrum, a waterfall and the numbered markers.

   | On the screen | What it is |
   | --- | --- |
   | **PROJECT** button, tabs | The project in use, then **Bench**, **Project**, **Runs**, **Compare**, **Catalog** |
   | **Run** card (or **Guided run** card) | What you press to record: **Start** or **Start guided run** |
   | Recorder strip | What the recorder is doing now |
   | **Live** | Level, SNR, clipping, spectrum, waterfall (newest row at the top), markers, the key-ups heard |
   | **Results** | The key-up list, once you press **Show** after a run |
   | **Inspector** | One key-up in detail: numbers and time-aligned lanes |
   | **Pair phone**, **⋯** | Pairing; the menu holds **Forget all devices** |

4. Press **Start**, wait for **ON AIR** to appear, then **Stop**. The test source plays two key-ups on a loop. The
   full walk is in [Quick look](quick-look.md).

## You should now see

The Bench with a teal **LISTENING** strip that turns orange **ON AIR** when the test source keys up.

![The strip on ON AIR, the waterfall painting a key-up](img/live-on-air.png)

## On a phone

A phone has the same pieces as tabs along the bottom: **Steps**, **Live**, **Results**, **Project**, **Runs**,
**Catalog**. Pairing is in [Pair your phone](pair-phone.md).

## If it went wrong

| You see | It means | Do |
| --- | --- | --- |
| "Dongle busy" or **NOT RECORDING** on real hardware | Another program has the dongle | Close it, re-plug the dongle. See the [bench quick start](bench-quick-start.md) |
| The page asks you to pair or sign in | The token is missing | Open the link the server printed, or run `sdr-workbench open` |

## Next

[Pair your phone](pair-phone.md), [Choose or switch a project](projects.md), [Quick look](quick-look.md).
