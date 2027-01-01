# ysf 1.0.0

The **Yaesu System Fusion** analyser reads 4800 Bd C4FM key-ups. Detect requires a symbol clock and at least
one sync word followed by a checked frame information channel (FICH). Expect also reports a diagnostic when
the search fails. Choose **Analyse as → ysf** for a weak or short transmission.

The matched eye uses a root-raised cosine filter with roll-off 0.2. Nominal outer and inner deviations come
from the FICH width flag, ±2700 and ±900 Hz for wide or ±1350 and ±450 Hz for narrow. Below 6 dB eye SNR,
treat the fitted levels as unreliable. The raw discriminator eye is for comparison.

The card shows the first over with voice, falling back to the first confirmed over. Mode and DG-ID come from the first communication frame when available.
Callsigns require a separate CRC. The frame count includes a final checked FICH even if the payload is cut off.
Expected slots span only the first to last checked frame. The signalling error estimate compares 240 bits per
accepted frame against sync and the re-encoded FICH. Lost frames and payload bits are outside it.

The full result includes a frame log for each over and received bytes for complete frames. For decoded voice,
configure the DMR decoder for V/D 1 and V/D 2 and the P25 decoder for Voice FR. Data FR carries no speech.
Use the Inspector timeline to hear a joined span. The card plays the primary voice segment.
