"""The full revision result retains voice coverage without growing the shared summary."""

import json
from types import SimpleNamespace

from workbench.analysis.worker import _offload_series


def test_voice_map_is_only_in_full_result(tmp_path):
    voice_map = {"analysed_t0_s": 1.0, "transmissions": [{"id": "1"}]}
    result = {"status": "ok", "series": [], "voice_map": voice_map}

    light = _offload_series(result, SimpleNamespace(path=tmp_path), 1, "p25")

    assert "voice_map" not in light
    assert json.loads((tmp_path / light["series_file"]).read_text())["voice_map"] == voice_map
