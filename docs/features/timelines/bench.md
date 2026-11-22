# The Bench run column

What the owner sees and presses while a timeline runs. The code is `web/views/run-column.js` (the column),
`step-card.js`, `clock.js`, `up-next.js`, `rail.js` and the keyboard in `web/keyboard.js`.

## The rule: everything you press is above the fold

At 1440 × 900 the tags bar, the current step's card with all its buttons, and **up next** are fully visible without
scrolling, for every block type, beside the Live column (the waterfall stays visible but is secondary). Long prompts
wrap; the hint is capped and scrolls, so it never pushes the buttons down. `tests/e2e/test_run_column.py` measures
the bounding boxes of the card's buttons and of up next for each block.

## Desktop, top to bottom

| Part | What it shows |
| --- | --- |
| Tags bar | The tags in force as chips (`radio = A`). A tag that has just changed is lit for two seconds. |
| Step card | The block, the group, "Step n of N" and "k of m in group", the text large, the hint, then the block's own body (below), then **Skip**, **Redo** and **Abort…**. From attempt 2 a "Redo 2" badge shows. |
| Up next | The next three steps with their number, block and group, and how many more follow. |
| All steps | The whole timeline. Consecutive steps with the same `group` fold into one row with done / total; the current group is open and the others open on a click. Each row shows its status (done, skipped, now, to do, redone), the answer typed for an input step, and its time on the capture clock. The list takes the column's remaining height, fades at the bottom and keeps the current step in view. |

The card's body by block:

- **prompt**: "1 key-up expected", which becomes "Key-up #38 heard" as soon as a key-up that started during this step
  has ended. **Next**.
- **timer**: **Start**, then the clock counts down ("00:07 left of 10 s") with a bar of the time since the start.
  **Next** stays disabled until zero. The countdown follows the server's clock (the run state carries `now`), not
  the browser's, so a phone with a wrong clock still agrees with the server.
- **input**: the fields (a choice with up to five options is a row of buttons with a letter key each; others are a
  select; a whole number asks for the numeric keyboard), required fields starred, errors shown beside the field. The
  line "For key-up #38 · 21:34.4 · 0.48 s" says which key-up the answer is bound to; **Change key-up…** opens a
  picker of this run's live key-ups and the chosen key-up is the one the answer binds to (for `bind: latest-keyup`
  and `bind: pick`). `bind: run` says "This answer is for the whole run". While the form is open the bound row in the
  live key-up list says "typing now"; afterwards its **Typed** column shows the answer.
- **set-tags** with `choose`: one large button per value. Without `choose`: the tags it sets, and **Next**.
- **analyse**: the step finishes at once; the card then says the recording is finishing and shows the analysis
  progress.

**Abort…** opens a dialog asking why, with quick picks ("Voice failed", "Radio crashed"); the reason is stored with
the run. After the run the card says how it ended and offers **Analyse**.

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

On a phone the **Steps** tab leads when a timeline runs: the sticky state band with the thin waterfall under it, the
card with **Skip** and **Redo**, up next and a compact rail. A **dock** above the tab bar holds **Stop** (it asks for a
reason, like Abort) and the primary button (Next, Start or Submit, greyed until it may be pressed). The card has room
under it so the last up-next row can be scrolled clear of the dock.

## Known gaps

- Superseded key-ups are not greyed in the lists and there is no Restore button yet.
- Check and action steps, the action console and the running clock with a cue come with the actions version.
- A phone paired to a project with no timeline still opens on **Steps**, because that tab holds the Run card that
  starts a free run.
