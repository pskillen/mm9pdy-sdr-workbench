# The Bench run column

What the owner sees and presses while a timeline runs. The code is `web/views/run-column.js` (the column),
`step-card.js`, `clock.js`, `up-next.js`, `rail.js` and the keyboard in `web/keyboard.js`.

## The rule: everything you press is above the fold

At 1440 × 900 the tags bar, the current step's card with all its buttons, and **up next** are fully visible without
scrolling, for every block type, beside the Live column (the waterfall stays visible but is secondary). Long prompts
wrap; the hint is capped and scrolls, so it never pushes the buttons down. `tests/e2e/test_run_column.py` measures
the bounding boxes of the card's buttons and of up next for each block.

## Before Start: the Ready card

In a project that has a timeline the Bench opens on a **Ready card**, not a form. Its heading is **Guided run**: the
state line "READY not recording yet" with the timeline's facts on the right ("7 steps · 2 key-ups · 1 question"), the
timeline's name as the title, one line saying that the steps tell you when to key up and what to change, a settings line
(channel, gain, sample rate, "up to 10 min"), **Change settings…** (it unfolds gain, digital AGC, PPM correction, sample
rate and the label), and two buttons: **Start guided run** (primary, **Enter**) and **Free run instead**. Under it the
**Steps** panel lists every step, groups all open, with no times. Nothing records until **Start guided run** is pressed.

- With more than one timeline the title is a select named Timeline. The last timeline started in this browser (or
  chosen with **Run on the Bench** in the Project view) opens first; the choice is kept per browser, per project.
- **Free run instead** shows the free-run form, with a **Back to the guided run** link; a free run records no steps.
- **Try again** after a recorder error sends the same guided run again, and the Ready card returns with that timeline
  selected.
- On a phone the two buttons are the fixed dock above the tab bar, **Free run instead** beside **Start guided run**,
  where Next and Stop appear once the run starts.
- A project with no timeline keeps the plain Run card.
- The rule above applies here too: at 1440 × 900 **Start guided run** and the first five step rows are on screen
  without scrolling (`tests/e2e/test_guided_ready.py` measures them).

## Desktop, top to bottom

| Part | What it shows |
| --- | --- |
| Tags bar | The tags in force as chips (`radio = A`). A tag that has just changed is lit for two seconds. |
| Step card | The block, the group, "Step n of N" and "k of m in group", the text large, the hint, then the block's own body (below), then **Skip**, **Redo** and **Abort…**. From attempt 2 a "Redo 2" badge shows. |
| Up next | The next three steps with their number, block and group, and how many more follow. |
| All steps | The whole timeline. Consecutive steps with the same `group` fold into one row with done / total; the current group is open and the others open on a click. Each row shows its status (done, skipped, now, to do, redone), the answer typed for an input step, and its time on the capture clock. The list takes the column's remaining height, fades at the bottom and keeps the current step in view. |

The card's body by block:

- **prompt**: "1 key-up expected", which becomes "Key-up #38 heard" as soon as a key-up that started during this step
  has ended. **Next**. With `auto_advance` a line says "Moves on 2 s after key-up 2 of 2", then "Moving on in 1.6 s"
  once the key-ups are heard ("Paused while the radio is keyed" while it is), with **Hold** (key **H**). Too many
  key-ups turn the heard line amber: "3 of 2 heard: check, then Next or Redo".
- **timer**: **Start** (none with `auto_start`: the clock is already running), then the clock counts down ("00:07 left of 10 s") with a bar of the time since the start.
  **Next** stays disabled until zero. With `auto_advance` a line under the clock says "Moves on by itself at zero"
  with **Hold** (key **H**); if the radio is keyed at zero it reads "Paused while the radio is keyed" and moves on once
  the radio is quiet. After Hold it reads "Held: press Next when the clock reaches zero". The countdown follows the server's clock (the run state carries `now`), not
  the browser's, so a phone with a wrong clock still agrees with the server.
- **input**: the fields (a choice with up to five options is a row of buttons with a letter key each; others are a
  select; a whole number asks for the numeric keyboard), required fields starred, errors shown beside the field. The
  line "For key-up #38 · 21:34.4 · 0.48 s" says which key-up the answer is bound to; **Change key-up…** opens a
  picker of this run's live key-ups and the chosen key-up is the one the answer binds to (for `bind: latest-keyup`
  and `bind: pick`). `bind: run` says "This answer is for the whole run". While the form is open the bound row in the
  live key-up list says "typing now"; afterwards its **Typed** column shows the answer.
- **input** with a `screen-log` field: the field is the **screen-log panel** in place of a box. From top to bottom:
  a who line ("📱 Phone is capturing · 3 screens · screen 3 reading…", or "No screens yet"); a strip of thumbnails,
  newest on the right, each with its row range and a mark (read, reading, edited, not read); **Add photo…**, **Undo
  last** and **Clear…** (which asks "Clear 3 screens?" and says the photos are deleted); the rows, one editable line
  each with its number, **Drop** and its marks, in a box of fixed height that scrolls; **Edit as plain text**; and the
  reader line ("Read by Demo reader", or "No reader is set up: type the rows", in which case the text box is open
  from the start). A thumbnail opens the photo large in the figure pop-up. **Submit** stays grey until there is text
  and while a row is read two ways. **Skip** and **Redo** on a step that has photos open a small dialog: "This step
  has 3 screens. Skip anyway? The photos stay in the run folder." On a phone the panel stacks in the same order with
  84 × 64 thumbnails and 44 px rows, buttons and targets, and the dock stays above the tab bar. Every part is
  described in [screen logs](../screen-logs/README.md) and [reviewing a screen log](../screen-logs/review.md); the
  rows box is the one thing allowed to sit partly below the fold, because it scrolls.
- **set-tags** with `choose`: one large button per value. Without `choose`: the tags it sets, and **Next**.
- **analyse**: the step finishes at once; the card then says the recording is finishing and shows the analysis
  progress.

**Abort…** opens a dialog asking why, with quick picks ("Voice failed", "Radio crashed"); the reason is stored with
the run. After the run the card says how it ended and offers **Analyse**, and keeps its place until **New run**.
After a project switch the ended card of the old project is still published by the engine; the page ignores it, because
the Bench only shows the run it followed.

## The clock

`clock.js` is the one clock in the card: 52 px monospace on the desktop, 48 px on the phone, against the card's 25 px
title (the state band's clock is 34 px). A timer counts down; the component also counts up from a start time with a
target tick at `cue` seconds, which the action blocks will use. It only displays.

## Keyboard

| Key | Does |
| --- | --- |
| Enter | The primary button (Next, Start or Submit) when it is enabled |
| S | Skip |
| R | Redo |
| 1 to 9 | The markers (Live column) |
| A letter shown on a choice button | That choice, when the first letters are all different |
| Escape | Closes a dialog |

Keys do nothing while you are typing in a field, behind an open dialog, or with a modifier held. Enter pressed on a
focused button presses that button. A button that was just used gives up focus, so the next Enter belongs to the next
step.

## Phone

On a phone the **Steps** tab leads when a timeline runs: the small sticky banner with the thin waterfall under it, the
card with **Skip** and **Redo**, the project's markers as one compact row (while recording), up next and a compact rail. A **dock** above the tab bar holds **Stop** (it asks for a
reason, like Abort) and the primary button (Next, Start or Submit, greyed until it may be pressed). The card has room
under it so the last up-next row can be scrolled clear of the dock. When a run has ended the card's primary button
is **Show results** (or **Analysing** while the analysis runs). The pins line ends the tab.

## Known gaps

- Superseded key-ups are not greyed in the lists and there is no Restore button yet.
- The action console is described in [actions](../actions/README.md).
- The recorder strip has not been designed for tablet widths (700 to 1100 px) beyond wrapping inside the Live column.
- A phone paired to a project with no timeline still opens on **Steps**, because that tab holds the Run card that
  starts a free run.
