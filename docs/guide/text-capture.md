# Capture Open UV5R Mini text

Enable `text5rm` and/or `textk5` in your project's `analysers`, for example `"text5rm": {"mode": "detect"}`. They are off when absent, so existing free runs are unchanged. Record a message as a normal receive-only run and open its key-up in Results. The Decode column and Inspector show the message and check; a weak 5RM result needs extra care. AES TEXT shows its clear header only.

For an existing free run, open a key-up and choose the mode under **Analyse as**, then press **Re-analyse** and **Show**. The separate DTMF wake-up before a message is not a TEXT packet. The generic FSK panel may show no sync even when the TEXT card decoded a message. See [TEXT analysis](../features/analysis/text.md) for limits and [project format](../reference/project-format.md) for rate options.
