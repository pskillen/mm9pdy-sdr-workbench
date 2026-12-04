"""The decoded WAV starts at the first retained voice in capture time."""

import json
import wave

import numpy as np
import pytest
from scipy import signal

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import lab_capture
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import dmr, m17, nxdn, p25
from workbench.analysis.stream import detect
from workbench.dsp import codec2
from workbench.sdk import synthetic


@pytest.mark.parametrize(
    ("analyser", "capture", "payload_offset", "record_size"),
    [
        (dmr, lambda: synthetic.dmr_voice(3, drop=(1, 2, 3)), 0, 10),
        (p25, lambda: synthetic.p25_voice(2), 0.011875, 19),
        (nxdn, lambda: synthetic.nxdn_voice(2, rate=48), 0.02, 10),
        (nxdn, lambda: synthetic.nxdn_voice(2, rate=96, mode=2), 0.01, 10),
        (m17, lab_capture, 0, None),
    ],
    ids=["DMR", "P25", "NXDN48", "NXDN96", "M17"],
)
def test_digital_voice_t0_is_the_capture_time_of_sample_zero(
    tmp_path, monkeypatch, analyser, capture, payload_offset, record_size
):
    path = tmp_path / "iq.u8"
    capture().tofile(path)
    det = detect(path, 240_000, 50_000)
    keyup = det.keyups[0]
    audio = keyup_audio.load(det, keyup, path)
    folder = tmp_path / analyser.NAME
    options = {}
    if record_size:
        decoder = decoders.validate(analyser.NAME, setting(fake_decoder(tmp_path, record=record_size)))
        options.update(frames_dir=folder, decoder=decoder)
    else:
        monkeypatch.setattr(codec2, "available", lambda: (True, None))
        monkeypatch.setattr(codec2, "decode", lambda slots, rate: np.zeros(len(slots) * 160))
    result = analyser.run(audio, n=1, voice_dir=folder, **options)
    assert isinstance(result, dict)
    v = result["values"]
    assert v["voice_decoded"]
    if record_size:
        origin = json.loads((folder / "1.json").read_text())["t0"] + payload_offset
    else:
        bb = audio.bb[audio.a0 : audio.a1]
        _, full, _ = m17.M17Analyser.discriminator(bb)
        found = m17.m17.inspect(signal.resample_poly(full, 1, 4).astype(np.float32), m17.dsp.IN_RATE)
        origin = next(frame["time_s"] for frame in found["frames"] if frame["kind"] == "stream")
        origin += m17.dsp.FRONT_END_ADVANCE / m17.dsp.F4
    assert audio.t0 < keyup.t0 and origin > 0
    assert v["voice_t0_s"] == pytest.approx(keyup.t0 + origin, abs=0.00005)
    with wave.open(str(tmp_path / v["voice_file"])) as wav:
        assert wav.getframerate() == 8000
        assert wav.getnframes() / wav.getframerate() == pytest.approx(v["voice_s"], abs=0.001)
