# Quick look: a free run

Record for a while, key up, and see what is there. Nothing is set up in advance. Use it to find out what a radio
does before you write a test for it.

About 3 minutes · desktop or phone · a project with no timeline (the Default project), or press **Free run
instead** on a project that has one.

**You are here:** the Bench, idle, in the Default project.

![The Bench, idle: the Run card on the left, the strip at IDLE](img/idle.png)

## Steps

1. In **Run**, choose a channel or type a frequency, such as `433.4M`. Leave gain on **Auto** for a first look; if
   the strip says **CLIP** later, lower it by hand. A label helps you find the run later.
2. Press **Start**. The strip goes teal, **LISTENING**, and the clock counts. The card now says "Key up when you are
   ready".

   ![A free run listening: the strip, the free-run card and the live readouts](img/strip-free.png)

3. Key the radio. The strip turns orange, **ON AIR**, and the waterfall paints the signal. A key-up is listed when it
   ends. Press a numbered marker (or **1** to **9**) to stamp what you just did.

   ![ON AIR: the strip orange, a key-up painted in the waterfall](img/live-on-air.png)

4. Press **Stop** on the strip. The workbench analyses the run; a line at the top says **Results updated**.
5. Press **Show**. The results take the left column.

## You should now see

The run header (the project, "Free run", the run's name, **Re-analyse**, **New run**), the verdict card and one row
per key-up: time, length, level, SNR, offset, deviation, decode and flags. Click a row to open the Inspector.

![A finished free run in the review layout](img/bench-results.png)

## On a phone

**Start** is on the **Steps** tab, the readouts and markers are on **Live**, the key-up list is on **Results**.

![A free run on a phone: the small banner, the card and the markers row](img/strip-free-phone.png)

## If it went wrong

| You see | It means | Do |
| --- | --- | --- |
| Red **NOT RECORDING** | The recorder could not start | Read the card on the left; **Try again** |
| **CLIP** | The receiver is overloaded | Lower the gain or add attenuation |
| No **Start** button | The Bench is showing results | **New run** |
| **Start guided run** instead of **Start** | The project has a timeline | **Free run instead** |

## Next

[Review results](review-results.md), [Run a guided run](guided-run.md).
