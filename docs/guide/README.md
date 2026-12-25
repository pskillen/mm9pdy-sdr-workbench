# SDR Workbench user guide

The workbench is a receive-only RF bench for narrowband radios. It records from an RTL-SDR dongle, finds each
key-up and measures it. It cannot key a radio. This guide follows the jobs you do at the bench; each page is
short, has a picture for each step and says what to do when it goes wrong.

All the pictures were taken from the built-in test source (a fake dongle), so you can follow every page with no radio.
See [First look](first-look.md).

## Which page do I read?

| I want to... | Read | Time |
| --- | --- | --- |
| Start the workbench and learn the screen | [First look, no radio needed](first-look.md) | 5 min |
| Use it from a phone while the radio is in my hand | [Pair your phone](pair-phone.md) | 2 min |
| Pick the project that holds my frequencies, tests and timelines | [Choose or switch a project](projects.md) | 2 min |
| Capture and read LoRa frames | [Capture LoRa](lora-capture.md) | 5 min |
| Record and see what is there | [Quick look: a free run](quick-look.md) | 3 min |
| Have the workbench walk me through key-ups and radio changes | [Run a guided run](guided-run.md) | 5 min |
| Read, re-analyse or compare runs already made | [Review results](review-results.md) | 5 min |
| Find a spur or a fixed line beside a carrier | [Spur hunting](spur-hunting.md) | 5 min |

Other pages: [the browser reference](browser.md), [the phone camera](phone-camera.md),
[the 4FSK, M17 and DMR eye](m17-eye.md), [writing a project](writing-a-project.md),
[writing an analyser](writing-an-analyser.md), [reading results without a browser](agents-reading-results.md),
[the test source](test-source.md) and [hearing DMR, P25, NXDN and dPMR voice with your own decoder](voice-decoder.md). [The old bench quick start](bench-quick-start.md) has the set-up for real
hardware and the bench checks.

## Three things that trip people up

### 1. A project switch clears the Bench

The **PROJECT** button in the header picks the project. When it changes, from this browser or from another paired
device, the Bench is cleared: it only shows the selected project. A notice says so and offers **Back to ...**.
Nothing is lost. The runs are in **Runs**, and the project's last run is one line away on the Bench. You cannot
switch while a run records. See [Choose or switch a project](projects.md).

![The Bench just after a project switch: a notice with Back to Default project, and the new project's guided run ready](img/project-switch.png)

### 2. Results take the left column

When you press **Show** after a run, the results take the whole left column and the controls step aside. That is the
review layout, and it is why the **Start** button is "gone". The run header above names the run; **New run** brings
the controls back. See [Review results](review-results.md).

![The review layout: the run header with Re-analyse and New run, results on the left, the Inspector on the right](img/bench-results.png)

### 3. The strip at the top of the Live column is a recorder strip

It shows what the recorder is doing now, not the name of a run: grey **IDLE**, teal **LISTENING** (recording, no
transmission heard), orange **ON AIR** (a key-up is being heard), red **NOT RECORDING** (the recorder could not
start; the card on the left says why). It also holds the capture clock, the time left, the disk used, **Analyse now**
and **Stop**. During a guided run it adds the timeline's name and the step.

![The recorder strip, teal and listening, in the first step of a guided run](img/strip-guided.png)
