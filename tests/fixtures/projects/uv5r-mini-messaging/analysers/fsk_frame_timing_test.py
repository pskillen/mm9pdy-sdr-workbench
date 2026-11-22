from fsk_frame_timing import VERSION, run


def test_stub_runs():
    assert VERSION
    assert run({})["status"] == "ok"
