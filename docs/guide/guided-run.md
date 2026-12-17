# Run a guided run

A project can carry a timeline: a script for a bench session. Key up, change a setting on the radio, key up again,
say what you heard. The workbench shows one step at a time, listens for each key-up and files it under the setting it
was made with, so the results come out as a table of before against after.

About 5 minutes · desktop or phone · a project with a timeline. The built-in **Demo project** has several, and with
the test source they run with no radio.

**You are here:** the Bench, with a project that has a timeline selected. The left column is the **Guided run** card.

![The Guided run card: the timeline's name, its facts, Start guided run and every step listed](img/guided-ready.png)

## Steps

1. Read the steps listed under the card. Press **Start guided run** (or **Enter**). **Free run instead** is for a
   plain recording. With several timelines the card's title is a select: choose first.
2. A step that only records a setting ("Radio is on mic gain LOW") needs nothing from the radio. Put the radio in
   that state and press **Next** (or **Enter**). The **Tags now** line shows what the next key-up will be filed under.

   ![The first step: a set-tags step, the strip LISTENING, Up next and All steps below](img/strip-guided.png)

3. A step that wants a key-up says "N key-ups expected". Key up. The strip turns orange and, when you let go, the line
   turns green: **Key-up #1 heard**. Press **Next**. Only a key-up that starts while the step is on screen counts.
   **Next** is not held back if nothing was heard; only a timer holds it. A key-up you missed is simply not in the
   results. If the step says "Moves on 2 s after the key-up", you need not press anything: once the key-ups are
   heard it counts down ("Moving on in 1.6 s") and moves on; press **Hold** (or **H**) to stay. If it hears more
   key-ups than it expects it stops and says so: check, then **Next** or **Redo**.
   One direct-mode DMR press counts as one key-up. A press in the wrong mode also counts.
   Use **Redo** to repeat that step if you keyed up in the wrong mode.

   ![A prompt step with its key-up heard](img/run-prompt.png)

   ![A key-up prompt that moves on by itself: its key-up heard, "Moving on in 1.9 s" and Hold](img/run-auto-advance.png)

4. A timer step has **Start**, a countdown and a bar; **Next** stays grey until zero. A timer the project marks
   `auto_start` is already counting down when it appears. One marked `auto_advance` says "Moves on by itself at
   zero" and does, but waits for the radio to stop transmitting if it is keyed then; press **Hold** (or **H**) to keep it on screen, then **Next** when you are ready.
5. An input step asks what you saw. Tap an answer (or its letter), fill the rest, **Submit**. The line "For key-up
   #2" says which key-up the answer belongs to; **Change key-up...** picks another.

   ![An input step: the answer buttons, the bound key-up and Submit](img/run-input.png)

   If the answer is a radio's screen log, the input is a screen-log panel; see
   [screen logs](../features/screen-logs/README.md). Check and action steps run a project's commands; see
   [actions](../features/actions/README.md).
6. **Skip** (**S**) leaves a step out. **Redo** (**R**) does it again; the first attempt's key-ups are set aside.
   **Abort...** stops the run and asks why. **Stop** on the strip also ends it as an abort.
7. After the last step the card says **Run complete** and the analysis starts. When the line at the top says
   **Results updated**, press **Show results**.

## You should now see

The review layout: the run header with **Re-analyse** and **New run**, and the **Results** panel on the left, by tag
when the project groups key-ups. **New run** brings the controls back. After an abort the card says "Run aborted" and
offers **Show results** for what was recorded.

![An aborted run: the card with its reason and Show results](img/strip-ended.png)

## On a phone

The **Steps** tab shows the same card. **Stop** and the main button (**Next**) are docked above the tab bar, so one
thumb runs the whole timeline. The markers are on the same tab and **Live** shows the waterfall. A phone and a
desktop paired to one workbench move together: press **Next** on either.

![A guided run on a phone: the card, the markers row, Stop and Next docked](img/guided-run-phone.png)

## If it went wrong

| You see | It means | Do |
| --- | --- | --- |
| **Free run** card, no steps | The project has no timeline, or you chose **Free run instead** | **Stop**, then pick the project or **Start guided run** |
| "1 key-up expected" never changes | The key-up began before the step, or the signal is weak | Key up again; check **Live** shows it |
| Red **NOT RECORDING** | The recorder could not start | The card says why |
| **CLIP** on the strip | The receiver is overloaded | **Abort...**, lower the gain, run again |
| An answer went to the wrong key-up | You keyed up again before answering | **Change key-up...** before **Submit**, or **Redo** |
| A check step is red | Its command failed | **Override...**, **Redo**, **Skip** or **Abort...** |

## Next

[Review results](review-results.md). To write a timeline see [writing a project](writing-a-project.md), and for every
part of the run column see [the run column](../features/timelines/bench.md).
