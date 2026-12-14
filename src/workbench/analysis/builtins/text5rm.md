# 5RM TEXT

Reads 5RM messages and clear AES TEXT headers. This mode is off unless a project enables it; Analyse as can request it on a key-up. `rates` defaults to 450 and 1200 Bd. Only the first 20 seconds are searched.

The 8-bit check can pass damaged data. An OK packet is weak when its margin is low, sync has errors or a fine rate search was needed; weak results are not green. AES TEXT is never decrypted and its text and raw bytes are withheld. See [TEXT analysis](../../../../docs/features/analysis/text.md).
