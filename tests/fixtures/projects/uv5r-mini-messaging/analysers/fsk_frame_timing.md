# fsk_frame_timing

Measures how long the preamble lasts before the sync word, in bits, for each key-up that decodes as a 2-FSK frame.
Returns `preamble_bits` (a number, or null when no frame was found). Option `min_preamble_bits` is the shortest
preamble that counts as healthy.
