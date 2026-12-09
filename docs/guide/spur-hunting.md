# Spur hunting

A spur is a line that should not be there: a pair beside a carrier, a fixed line that never moves, a comb that
appears when the key goes down. The [Waterfall](review-results.md#explore-the-whole-capture) shows the whole width the
dongle recorded, so you can see them without a script. This page is a short routine for telling what is the radio's
and what is the dongle's. Receive only: nothing here transmits.

## 1. Record so the picture can be trusted

- **Fix the gain.** Automatic gain moves every level while you watch, so a spur seems to appear and fade. Set a gain
  by hand (the Run card's **Gain**) and keep it for every run you want to compare.
- **Do not overload the dongle.** A clipped carrier makes spurs of its own. If a key-up shows a `clip` badge in
  Results, move the radio away or fit a short antenna and record again.
- **Key the radio more than once.** A spur that drifts over each key-up (a pair that moves inward as the radio warms
  up) shows best with a few key-ups in one run.

## 2. Open the waterfall on a key-up

Press **Waterfall** on the Inspector's RF lane. The key-up is the bright column at 0 Hz from the carrier, with its
start and end as dashed lines. Look for:

- a **pair** of lines equally far either side of the carrier, sliding in or out with time;
- a **fixed line** at the same frequency for the whole run, key-up or not;
- a **comb** of lines at regular spacing that appears only while the key is down.

Hover on a line to read its offset from the carrier and its level in dBFS and **dBc** (against the carrier in the
same row). Use **Peak** in **Rows** to keep a brief line that **Average** would smooth away. Press **Lock** once the
colours are right, so the next key-up opens on the same scale and the same FFT size.

## 3. Is it the radio or the dongle?

- **Attenuation test.** Put 10 dB between the radio and the dongle (or move the radio further away) and record again at
  the same gain. A spur made by the dongle's front end falls faster than the carrier: it drops by about 20 dB for the
  carrier's 10. A line that falls by only 10 dB with the carrier came from the radio.
- **Move the tuning.** Record a second run at another `offset_hz` (the dongle is tuned that far below the channel, so the
  channel moves across the dongle's width while the dongle's own lines stay put). A line that stays at the same distance from the carrier is the
  radio's. A line that stays at the same frequency in the dongle's own scale, or sits on **DC** or the **mirror**
  mark, is the dongle's.
- **Harmonics are separate timelines.** The waterfall shows what is inside the dongle's width, about ±120 kHz at
  240 kS/s. A harmonic of a 433 MHz carrier is at 866 MHz and needs its own run tuned there; compare the two runs'
  key-ups by time.

## What the picture does not show

- The edge of the span, where the dongle's filter rolls off, is not marked. Treat the outer tenth of the width as
  unreliable.
- A long view is sampled, not read whole: the note line says "Sampled 12 % of the capture" when it is. A brief event
  between frames can be missed; zoom in on the time to read all of it.
- The finest resolution is a 65536-point FFT (3.7 Hz bins at 240 kS/s); below the bin width the picture repeats the
  nearest bin.
