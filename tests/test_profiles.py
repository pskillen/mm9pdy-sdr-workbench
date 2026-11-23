import json
from pathlib import Path

import pytest

from workbench.profiles import BUILTIN_DIR, ProfileError, load_profile, resolve_profile

# The UV-5R `@2` profile as design section 6.6 gives it. It is a project's custom block, never a built-in.
UV5R_V2 = {
    "name": "bk4819-2fsk",
    "version": 2,
    "status": "inferred",
    "modulation": "2fsk",
    "bit_rates": [450, 700, 1200],
    "preamble": {"byte": "0x55", "min_bits": 32},
    "sync": "3072576C",
    "length": {"one_of": [16, 44, 128], "excludes": "crc"},
    "crc": [
        {
            "name": "ccitt-false",
            "poly": "0x1021",
            "init": "0xFFFF",
            "reflect": False,
            "over": "frame",
            "appended_by": "chip",
        }
    ],
    "try": {"bit_orders": ["msb", "lsb"], "polarities": ["high_is_1", "high_is_0"], "crc_byte_order": ["be", "le"]},
    "fields": [
        {"name": "version", "at": 0, "type": "u8", "expect": 1},
        {"name": "frame_len", "at": 1, "type": "u8", "note": "total frame length, 16/44/128; not payload length"},
        {"name": "seq", "at": 2, "type": "u16le", "note": "per sending radio; restarts on power cycle"},
        {"name": "text", "at": 4, "type": "ascii", "to": "frame_len", "note": "'MM9PDY TEST nnn', space-padded"},
    ],
}


def _write(folder: Path, body: dict, name: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name or body['name'] + '@' + str(body['version'])}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_builtin_profile_is_the_prototype_frame():
    profile = resolve_profile("bk4819-2fsk@1")
    assert profile.ref == "bk4819-2fsk@1"
    assert profile.inferred
    assert profile.sync == bytes.fromhex("3072576C")
    assert profile.length_one_of == (16, 44, 128)
    assert profile.length_field == "frame_len"
    assert [c.name for c in profile.crc] == ["ccitt-false", "xmodem", "aug-ccitt", "kermit"]
    assert [c.reflect for c in profile.crc] == [False, False, False, True]
    assert profile.bit_orders == ("msb", "lsb")
    assert profile.polarities == ("high_is_1", "high_is_0")
    assert profile.crc_byte_orders == ("be", "le")
    assert next(f for f in profile.fields if f.name == "version").gate


def test_only_version_one_ships_built_in():
    assert sorted(p.name for p in BUILTIN_DIR.glob("*.json")) == ["bk4819-2fsk@1.json"]


def test_uv5r_v2_profile_loads(tmp_path):
    path = _write(tmp_path / "decode-profiles", UV5R_V2)
    profile = load_profile(path)
    assert profile.ref == "bk4819-2fsk@2"
    assert profile.crc[0].appended_by == "chip"
    assert profile.length_field == "frame_len"
    assert [f.note is not None for f in profile.fields] == [False, True, True, True]
    assert not next(f for f in profile.fields if f.name == "version").gate


def test_resolve_order_is_project_then_shared_then_built_in(tmp_path):
    project, data = tmp_path / "project", tmp_path / "data"
    shared = dict(UV5R_V2, version=1, status="verified", verified_by="run-a")
    mine = dict(UV5R_V2, version=1, status="verified", verified_by="run-b")
    assert resolve_profile("bk4819-2fsk@1", project, data).verified_by is None  # the built-in
    _write(data / "decode-profiles", shared)
    assert resolve_profile("bk4819-2fsk@1", project, data).verified_by == "run-a"
    _write(project / "decode-profiles", mine)
    assert resolve_profile("bk4819-2fsk@1", project, data).verified_by == "run-b"
    assert resolve_profile("bk4819-2fsk@1", None, data).verified_by == "run-a"
    assert resolve_profile("bk4819-2fsk@1").verified_by is None


def test_missing_profile_names_the_search_path(tmp_path):
    project, data = tmp_path / "project", tmp_path / "data"
    with pytest.raises(ProfileError) as error:
        resolve_profile("nope@3", project, data)
    message = str(error.value)
    assert "nope@3" in message
    assert str(project / "decode-profiles") in message
    assert str(data / "decode-profiles") in message
    assert str(BUILTIN_DIR) in message


@pytest.mark.parametrize("ref", ["nope", "../x@1", "a@b", "bk4819-2fsk@1.json", ""])
def test_bad_references_are_refused(ref):
    with pytest.raises(ProfileError):
        resolve_profile(ref)


def test_unknown_key_is_refused(tmp_path):
    path = _write(tmp_path, dict(UV5R_V2, colour="red"))
    with pytest.raises(ProfileError, match="unknown key 'colour'"):
        load_profile(path)
    nested = json.loads(json.dumps(UV5R_V2))
    nested["fields"][0]["bogus"] = 1
    with pytest.raises(ProfileError, match=r"fields\[0\].*bogus"):
        load_profile(_write(tmp_path / "n", nested))


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"status": "maybe"}, "status"),
        ({"status": "verified"}, "verified_by"),
        ({"modulation": "4fsk"}, "modulation"),
        ({"sync": "zz"}, "sync"),
        ({"crc": []}, "crc"),
        ({"bit_rates": []}, "bit_rates"),
        ({"length": {"one_of": []}}, "one_of"),
        ({"try": {"polarities": ["sideways"]}}, "polarities"),
    ],
)
def test_invalid_values_are_refused_in_plain_words(tmp_path, change, text):
    with pytest.raises(ProfileError, match=text):
        load_profile(_write(tmp_path, dict(UV5R_V2, **change)))


def test_a_profile_file_that_is_not_json_is_refused(tmp_path):
    path = tmp_path / "bk4819-2fsk@1.json"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(ProfileError, match="not valid JSON"):
        load_profile(path)


def test_the_file_name_must_match_the_profile(tmp_path):
    _write(tmp_path / "decode-profiles", UV5R_V2, name="bk4819-2fsk@5")
    with pytest.raises(ProfileError, match="bk4819-2fsk@2"):
        resolve_profile("bk4819-2fsk@5", tmp_path)
