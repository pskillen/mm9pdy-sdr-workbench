"""One owner voice decoder per mode (dmr, p25, nxdn, dpmr): the table, validation, record sizes, the config, the CLI, the
shared voice hook and the voice route's folders. Fake decoders only: nothing here names or needs a real one."""

import json
import wave

import pytest

from tests.decoder_helpers import fake_decoder, frames_file, setting, write_config
from workbench import decoders
from workbench.analysis import voice_hook
from workbench.cli import main
from workbench.config import ConfigError, load_config
from workbench.decoders import DecoderError

RECORDS = {"dmr": 10, "p25": 19, "nxdn": 10, "dpmr": 10}
FORMATS = {"dmr": "dmr-ambe72-v1", "p25": "p25-imbe144-v1", "nxdn": "nxdn-ambe72-v1", "dpmr": "dpmr-ambe72-v1"}


def test_the_mode_table():
    assert list(decoders.MODES) == ["dmr", "p25", "nxdn", "dpmr"]
    assert decoders.MODES["dpmr"]["label"] == "dPMR"
    for mode, info in decoders.MODES.items():
        assert (info["record"], info["format"], info["folder"]) == (RECORDS[mode], FORMATS[mode], mode)
        assert decoders.mode_of_format(info["format"]) == mode
    assert decoders.mode_of_format("gsm-v1") is None


@pytest.mark.parametrize("mode", list(RECORDS))
def test_validate_takes_the_same_shape_for_every_mode(tmp_path, mode):
    script = fake_decoder(tmp_path)
    assert decoders.validate(mode, setting(script)) == {"argv": [str(script), "{frames}", "{wav}"], "timeout_s": 60}
    with pytest.raises(ValueError, match="argv must be a list"):
        decoders.validate(mode, {"argv": []})


def test_validate_refuses_an_unknown_mode(tmp_path):
    with pytest.raises(ValueError, match="unknown mode gsm"):
        decoders.validate("gsm", setting(fake_decoder(tmp_path)))
    with pytest.raises(DecoderError, match="no voice decoder mode gsm"):
        decoders.run(setting(fake_decoder(tmp_path)), tmp_path / "x.frames", "gsm")


@pytest.mark.parametrize("mode", list(RECORDS))
def test_read_frames_uses_the_modes_record_size(tmp_path, mode):
    record = RECORDS[mode]
    path = frames_file(tmp_path / "1.frames", "..x.", record)
    slots = decoders.read_frames(path, decoders.MODES[mode]["record"])
    assert [slot is None for slot in slots] == [False, False, True, False]
    assert all(len(slot) == record - 1 for slot in slots if slot)
    if record != 10:
        with pytest.raises(DecoderError, match="whole number of 10-byte records"):
            decoders.read_frames(path, 10)  # 19-byte records are not whole 10-byte ones


@pytest.mark.parametrize("mode", list(RECORDS))
def test_run_decodes_each_modes_frames(tmp_path, mode):
    script = fake_decoder(tmp_path, record=RECORDS[mode])
    frames = frames_file(tmp_path / "1.frames", "..x...", RECORDS[mode])
    done = decoders.run(decoders.validate(mode, setting(script, 30)), frames, mode)
    assert len(done.slots) == 6 and done.slots[2] is None and done.note is None
    assert len(done.pcm) == 6 * 160


def test_a_failure_names_the_mode(tmp_path):
    script = fake_decoder(tmp_path, "exit", record=19)
    frames = frames_file(tmp_path / "1.frames", "..", 19)
    with pytest.raises(DecoderError, match=r"The P25 voice decoder \(fake-dmr-exit\) exited with code 3"):
        decoders.run(decoders.validate("p25", setting(script, 30)), frames, "p25")


def test_the_config_validates_every_mode(tmp_path):
    script = fake_decoder(tmp_path)
    block = {mode: setting(script) for mode in RECORDS}
    loaded = load_config(write_config(tmp_path / "config.json", decoders=block)).decoders
    assert set(loaded) == set(RECORDS) and all(v["timeout_s"] == 60 for v in loaded.values())
    for bad, message in (
        ({"p25": {"argv": ["/nonexistent/prog", "{frames}", "{wav}"]}}, "decoders.p25: argv[0]"),
        ({"nxdn": "text"}, "decoders.nxdn: must be a JSON object"),
        ({"ysf": {}}, "Unknown decoders key: ysf"),
    ):
        with pytest.raises(ConfigError, match=message.replace("[", r"\[").replace("]", r"\]")):
            load_config(write_config(tmp_path / "bad.json", decoders=bad))


def cli(tmp_path, *args):
    return main(["--config", str(tmp_path / "config.json"), "--data", str(tmp_path / "data"), "decoder", *args])


def stored(tmp_path):
    return json.loads((tmp_path / "config.json").read_text())


def test_set_and_clear_each_mode_keep_the_others(tmp_path, capsys):
    script = fake_decoder(tmp_path, record=19)
    assert cli(tmp_path, "set", "p25", "--", str(script), "{frames}", "{wav}") == 0
    assert cli(tmp_path, "set", "nxdn", "--timeout", "9", "--", str(script), "{frames}", "{wav}") == 0
    assert "P25 voice decoder set" in capsys.readouterr().out
    assert (
        set(stored(tmp_path)["decoders"]) == {"p25", "nxdn"} and stored(tmp_path)["decoders"]["nxdn"]["timeout_s"] == 9
    )
    assert cli(tmp_path, "clear", "p25") == 0 and "P25 voice decoder cleared" in capsys.readouterr().out
    assert set(stored(tmp_path)["decoders"]) == {"nxdn"}
    assert cli(tmp_path, "clear", "p25") == 0 and "P25 voice decoder was not set" in capsys.readouterr().out
    with pytest.raises(SystemExit):  # argparse refuses an unknown mode
        cli(tmp_path, "set", "gsm", "--", str(script), "{frames}", "{wav}")


def test_show_lists_every_mode(tmp_path, capsys):
    script = fake_decoder(tmp_path)
    write_config(tmp_path / "config.json", decoders={"p25": setting(script)})
    assert cli(tmp_path, "show") == 0
    out = capsys.readouterr().out
    assert "DMR voice decoder: not set" in out
    assert "P25 voice decoder: set (fake-dmr-ok)" in out
    assert "NXDN voice decoder: not set" in out


def describe(frames, mode):
    frames.with_suffix(".json").write_text(json.dumps({"format": FORMATS[mode]}), encoding="utf-8")


@pytest.mark.parametrize("mode", ["p25", "nxdn", "dpmr"])
def test_test_takes_the_mode_from_the_json_beside_the_frames(tmp_path, capsys, mode):
    script = fake_decoder(tmp_path, record=RECORDS[mode])
    assert cli(tmp_path, "set", mode, "--", str(script), "{frames}", "{wav}") == 0
    frames = frames_file(tmp_path / "2.frames", "...x", RECORDS[mode])
    describe(frames, mode)
    capsys.readouterr()
    assert cli(tmp_path, "test", str(frames)) == 0
    out = capsys.readouterr().out
    assert f"Mode:        {decoders.MODES[mode]['label']}" in out and "4 (1 erasures)" in out


def test_test_takes_a_mode_flag_and_reports_a_mode_that_is_not_set(tmp_path, capsys):
    script = fake_decoder(tmp_path, record=19)
    cli(tmp_path, "set", "p25", "--", str(script), "{frames}", "{wav}")
    frames = frames_file(tmp_path / "3.frames", "...", 19)
    capsys.readouterr()
    assert cli(tmp_path, "test", str(frames), "--mode", "p25") == 0
    assert cli(tmp_path, "test", str(frames), "--mode", "nxdn") == 2
    assert "No NXDN voice decoder is set" in capsys.readouterr().err
    describe(frames, "nxdn")
    assert cli(tmp_path, "test", str(frames)) == 2  # the .json says nxdn, and none is set
    assert "decoder set nxdn --" in capsys.readouterr().err


def test_test_refuses_a_format_no_decoder_reads(tmp_path, capsys):
    frames = frames_file(tmp_path / "1.frames", ".")
    frames.with_suffix(".json").write_text(json.dumps({"format": "other-v9"}), encoding="utf-8")
    assert cli(tmp_path, "test", str(frames)) == 2
    assert "other-v9" in capsys.readouterr().err


def test_test_takes_a_run_folders_p25_key_up(tmp_path, capsys):
    script = fake_decoder(tmp_path, record=19)
    cli(tmp_path, "set", "p25", "--", str(script), "{frames}", "{wav}")
    folder = tmp_path / "run" / "analysis" / "rev-1" / "p25"
    folder.mkdir(parents=True)
    frames = frames_file(folder / "1.frames", "....", 19)
    describe(frames, "p25")
    capsys.readouterr()
    assert cli(tmp_path, "test", str(tmp_path / "run")) == 0
    assert "rev-1/p25/1.frames" in capsys.readouterr().out
    assert cli(tmp_path, "test", str(tmp_path / "run"), "--mode", "nxdn") == 2  # no NXDN frames there
    assert "no NXDN frames file" in capsys.readouterr().err


@pytest.mark.parametrize("mode", list(RECORDS))
def test_the_voice_hook_gives_the_voice_values_for_each_mode(tmp_path, mode):
    script = fake_decoder(tmp_path, record=RECORDS[mode])
    frames = frames_file(tmp_path / "1.frames", "..x....", RECORDS[mode])
    voice_dir = tmp_path / decoders.MODES[mode]["folder"]
    values, notes = voice_hook.decode(mode, decoders.validate(mode, setting(script, 30)), frames, 3, voice_dir, False)
    assert values["voice_decoded"] is True and values["voice_reason"] is None
    assert values["voice_decoder"] == "fake-dmr-ok" and len(values["voice_decoder_sha256"]) == 64
    assert values["voice_codec"] == voice_hook.RATES[mode]
    assert (values["voice_frames"], values["voice_frames_missing"]) == (6, 1)
    assert values["voice_s"] == 0.14
    assert values["voice_file"] == f"{mode}/k03-voice.wav"
    with wave.open(str(voice_dir / "k03-voice.wav")) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (1, 8000, 7 * 160)
    assert any("1 of 7 voice frames were missing" in note for note in notes)
    declared = voice_hook.values_declared(mode)
    extra = {"voice_frames_skipped", "c2_energy_median", "c2_lsp1_min_share"}
    assert set(values) - extra <= set(declared)
    assert (extra <= set(values)) == (mode == "dmr")  # Historical DMR results carry these extra fields.


def test_the_voice_hook_turns_every_failure_into_a_reason(tmp_path):
    frames = frames_file(tmp_path / "1.frames", "...", 19)
    script = fake_decoder(tmp_path, "exit", record=19)
    values, notes = voice_hook.decode("p25", decoders.validate("p25", setting(script, 30)), frames, 1, None, False)
    assert values["voice_decoded"] is False and "P25 voice decoder" in values["voice_reason"]
    assert values["voice_decoder"] == "fake-dmr-exit" and "no good" in notes[0]
    wrong = frames_file(tmp_path / "2.frames", "...", 10)  # DMR-sized records for a P25 decoder
    ok = fake_decoder(tmp_path, record=19, name="ok19")
    values, _ = voice_hook.decode("p25", decoders.validate("p25", setting(ok, 30)), wrong, 1, None, False)
    assert values["voice_decoded"] is False and "19-byte records" in values["voice_reason"]
