"""`sdr-workbench decoder set | show | clear | test` on a temporary --config, with the fake decoder."""

import json

import pytest

from tests.decoder_helpers import fake_decoder, frames_file, write_config
from workbench.cli import main


def run(tmp_path, *args):
    return main(["--config", str(tmp_path / "config.json"), "--data", str(tmp_path / "data"), "decoder", *args])


def stored(tmp_path):
    return json.loads((tmp_path / "config.json").read_text())


def test_set_writes_the_setting_and_keeps_every_other_key(tmp_path, capsys):
    write_config(tmp_path / "config.json", public_url="https://example.org/bench/", decoders={"other": 1}, port=9001)
    script = fake_decoder(tmp_path)
    assert run(tmp_path, "set", "dmr", "--timeout", "20", "--", str(script), "-i", "{frames}", "--out={wav}") == 0
    config = stored(tmp_path)
    assert config["decoders"]["dmr"] == {
        "argv": [str(script), "-i", "{frames}", "--out={wav}"],
        "timeout_s": 20.0,
    }
    assert config["decoders"]["other"] == 1 and config["port"] == 9001
    assert config["public_url"] == "https://example.org/bench/"
    assert "restarted" in capsys.readouterr().out


def test_set_creates_the_config_and_refuses_a_bad_command_without_writing(tmp_path, capsys):
    script = fake_decoder(tmp_path)
    assert run(tmp_path, "set", "dmr", "--", "relative-prog", "{frames}", "{wav}") == 2
    assert "absolute path" in capsys.readouterr().err and not (tmp_path / "config.json").exists()
    assert run(tmp_path, "set", "dmr", "--", str(script), "{frames}") == 2
    assert "{wav}" in capsys.readouterr().err
    assert run(tmp_path, "set", "dmr") == 2
    assert run(tmp_path, "set", "dmr", "--", str(script), "{frames}", "{wav}") == 0
    assert stored(tmp_path)["decoders"]["dmr"]["timeout_s"] == 60


def test_show_and_clear(tmp_path, capsys):
    assert run(tmp_path, "show") == 0 and "not set" in capsys.readouterr().out
    script = fake_decoder(tmp_path)
    write_config(tmp_path / "config.json", port=9001, decoders={"dmr": {"argv": [str(script), "{frames}", "{wav}"]}})
    assert run(tmp_path, "show") == 0
    shown = capsys.readouterr().out
    assert "set (fake-dmr-ok)" in shown and "60 s" in shown
    assert run(tmp_path, "clear", "dmr") == 0
    assert stored(tmp_path) == {"port": 9001}
    assert run(tmp_path, "clear", "dmr") == 0 and "was not set" in capsys.readouterr().out


def test_a_decoder_that_no_longer_exists_can_still_be_cleared(tmp_path, capsys):
    write_config(tmp_path / "config.json", decoders={"dmr": {"argv": ["/gone/prog", "{frames}", "{wav}"]}})
    assert run(tmp_path, "show") == 2 and "not usable" in capsys.readouterr().err
    assert run(tmp_path, "clear", "dmr") == 0


def test_test_prints_the_readings_and_keeps_the_wav(tmp_path, capsys):
    script = fake_decoder(tmp_path)
    assert run(tmp_path, "set", "dmr", "--", str(script), "{frames}", "{wav}") == 0
    capsys.readouterr()
    frames = frames_file(tmp_path / "1.frames", "..x...")
    assert run(tmp_path, "test", str(frames), "--out", str(tmp_path / "kept.wav")) == 0
    out = capsys.readouterr().out
    assert "6 (1 erasures)" in out and "0.12 s" in out and "dBFS RMS" in out and "decoded 6 frames" in out
    assert (tmp_path / "kept.wav").stat().st_size > 1000


def test_test_takes_a_run_folders_first_key_up_of_its_newest_revision(tmp_path, capsys):
    script = fake_decoder(tmp_path)
    run(tmp_path, "set", "dmr", "--", str(script), "{frames}", "{wav}")
    for rev, statuses in ((1, "..."), (2, "....")):
        folder = tmp_path / "run" / "analysis" / f"rev-{rev}" / "dmr"
        folder.mkdir(parents=True)
        frames_file(folder / "3.frames", statuses)
        frames_file(folder / "2.frames", statuses + ".")
    capsys.readouterr()
    assert run(tmp_path, "test", str(tmp_path / "run")) == 0
    out = capsys.readouterr().out
    assert "rev-2/dmr/2.frames" in out and "Frames:      5" in out


@pytest.mark.parametrize("mode", ["exit", "no-output"])
def test_test_fails_with_the_reason_and_the_stderr_tail(tmp_path, capsys, mode):
    script = fake_decoder(tmp_path, mode)
    run(tmp_path, "set", "dmr", "--", str(script), "{frames}", "{wav}")
    capsys.readouterr()
    assert run(tmp_path, "test", str(frames_file(tmp_path / "1.frames", "..."))) == 1
    err = capsys.readouterr().err
    assert "FAILED" in err and ("no good" in err if mode == "exit" else "without writing" in err)


def test_test_without_a_decoder_says_how_to_set_one(tmp_path, capsys):
    assert run(tmp_path, "test", str(frames_file(tmp_path / "1.frames", "."))) == 2
    assert "decoder set dmr --" in capsys.readouterr().err


def test_test_aligns_audio_of_another_length_instead_of_crashing(tmp_path, capsys):
    run(tmp_path, "set", "dmr", "--", str(fake_decoder(tmp_path, "short")), "{frames}", "{wav}")
    capsys.readouterr()
    assert run(tmp_path, "test", str(frames_file(tmp_path / "1.frames", "......."))) == 0
    out = capsys.readouterr().out
    assert "padded with silence" in out and "Frames:      7" in out


def test_test_takes_a_relative_path(tmp_path, capsys, monkeypatch):
    run(tmp_path, "set", "dmr", "--", str(fake_decoder(tmp_path)), "{frames}", "{wav}")
    frames_file(tmp_path / "rel.frames", "....")
    capsys.readouterr()
    monkeypatch.chdir(tmp_path)
    assert run(tmp_path, "test", "rel.frames", "--out", "heard.wav") == 0
    assert (tmp_path / "heard.wav").is_file() and "Frames:      4" in capsys.readouterr().out


def test_test_prints_the_decoders_stdout_tail(tmp_path, capsys):
    run(tmp_path, "set", "dmr", "--", str(fake_decoder(tmp_path, "flood")), "{frames}", "{wav}")
    capsys.readouterr()
    assert run(tmp_path, "test", str(frames_file(tmp_path / "1.frames", ".."))) == 0
    assert "OUT-END" in capsys.readouterr().out
