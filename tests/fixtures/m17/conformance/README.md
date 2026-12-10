# M17 conformance vectors (subset)

A small subset of the official M17 conformance suite, `M17-Project/m17-conformance` at commit `f11283b`, which targets
M17 spec 2.2.0. The files keep the suite's paths (`lsf/decode/...`, `callsign/decode/...`, `baseband/...`).
The vectors are released under CC0 (see `LICENSE`).

`tests/test_m17_conformance.py` reads them. They cover Layer 2 frame decode (LSF, stream, packet), the hash and
reserved address vectors, one encrypted packet transmission (`robust/type/packet-encrypted`, rendered to baseband with
`baseband/rrc-taps.json`) and one clean 48 kHz voice baseband file (`voice-48k-span8-p000`).
