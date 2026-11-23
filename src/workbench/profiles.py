"""Decode profiles: the data a 2-FSK decoder needs (sync word, lengths, CRC, bit order, fields).

A profile is a JSON file `<name>@<version>.json`. `resolve_profile` looks for it in the project's
`decode-profiles/`, then the shared `<data>/decode-profiles/`, then the built-ins that ship with the workbench.
The format is described in docs/reference/decode-profile.md.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

BUILTIN_DIR = Path(__file__).parent / "builtin" / "decode-profiles"
STATUSES = ("inferred", "verified")
FIELD_TYPES = {"u8": 1, "u16le": 2, "u16be": 2, "u32le": 4, "u32be": 4}
ENDIAN = {"u16le": "little", "u16be": "big", "u32le": "little", "u32be": "big"}
BIT_ORDERS = ("msb", "lsb")
POLARITIES = ("high_is_1", "high_is_0")
CRC_BYTE_ORDERS = ("be", "le")
_REF = re.compile(r"([a-z0-9][a-z0-9_-]*)@([0-9]+)")
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")


class ProfileError(ValueError):
    """A profile is missing, unreadable or invalid. The message is in plain words."""


@dataclass(frozen=True)
class CrcSpec:
    name: str
    poly: int
    init: int
    reflect: bool
    over: str = "frame"
    appended_by: str | None = None


@dataclass(frozen=True)
class FieldSpec:
    name: str
    at: int
    type: str
    to: str | int | None = None
    expect: int | None = None
    gate: bool = False
    note: str | None = None


@dataclass(frozen=True)
class Profile:
    name: str
    version: int
    status: str
    verified_by: str | None
    modulation: str
    bit_rates: tuple[int, ...]
    preamble_byte: int
    preamble_min_bits: int
    sync: bytes
    length_field: str | None
    length_one_of: tuple[int, ...]
    length_excludes_crc: bool
    crc: tuple[CrcSpec, ...]
    bit_orders: tuple[str, ...]
    polarities: tuple[str, ...]
    crc_byte_orders: tuple[str, ...]
    fields: tuple[FieldSpec, ...]
    source: str = ""

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def inferred(self) -> bool:
        return self.status != "verified"


def _fail(where: str, message: str):
    raise ProfileError(f"Decode profile {where}: {message}")


def _check_keys(where: str, body, allowed: set[str], required: set[str] = frozenset()) -> None:
    if not isinstance(body, dict):
        _fail(where, "must be an object")
    unknown = sorted(set(body) - allowed)
    if unknown:
        _fail(where, f"unknown key {', '.join(repr(key) for key in unknown)}")
    missing = sorted(required - set(body))
    if missing:
        _fail(where, f"missing {', '.join(repr(key) for key in missing)}")


def _integer(where: str, value, *, low: int = 0, high: int = 0xFFFFFFFF) -> int:
    if isinstance(value, bool):
        _fail(where, "must be a number")
    if isinstance(value, str):
        try:
            value = int(value, 0)
        except ValueError:
            _fail(where, f"{value!r} is not a number (use 0x.. for hex)")
    if not isinstance(value, int) or not low <= value <= high:
        _fail(where, f"must be a whole number from {low} to {high}")
    return value


def _choices(where: str, value, allowed: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or any(item not in allowed for item in value):
        _fail(where, f"must be a list from {', '.join(allowed)}")
    return tuple(dict.fromkeys(value))


def _crc(index: int, body) -> CrcSpec:
    where = f"crc[{index}]"
    _check_keys(where, body, {"name", "poly", "init", "reflect", "over", "appended_by"}, {"name", "poly", "init"})
    if not isinstance(body["name"], str) or not _NAME.fullmatch(body["name"]):
        _fail(where, "name must be lower-case letters, digits, - or _")
    reflect = body.get("reflect", False)
    if not isinstance(reflect, bool):
        _fail(where, "reflect must be true or false")
    if body.get("over", "frame") != "frame":
        _fail(where, "over must be 'frame'")
    chip = body.get("appended_by")
    if chip is not None and not isinstance(chip, str):
        _fail(where, "appended_by must be text")
    return CrcSpec(
        body["name"],
        _integer(f"{where}.poly", body["poly"], high=0xFFFF),
        _integer(f"{where}.init", body["init"], high=0xFFFF),
        reflect,
        "frame",
        chip,
    )


def _field(index: int, body) -> FieldSpec:
    where = f"fields[{index}]"
    _check_keys(where, body, {"name", "at", "type", "to", "expect", "gate", "note"}, {"name", "at", "type"})
    if not isinstance(body["name"], str) or not _NAME.fullmatch(body["name"].lower()):
        _fail(where, "name must be letters, digits, - or _")
    kind = body["type"]
    if kind not in (*FIELD_TYPES, "ascii", "hex"):
        _fail(where, f"type must be one of {', '.join([*FIELD_TYPES, 'ascii', 'hex'])}")
    to = body.get("to")
    if to is not None and kind not in ("ascii", "hex"):
        _fail(where, "'to' belongs to ascii and hex fields")
    if to is not None and not isinstance(to, str):
        to = _integer(f"{where}.to", to, high=1 << 16)
    gate = body.get("gate", False)
    if not isinstance(gate, bool):
        _fail(where, "gate must be true or false")
    expect = body.get("expect")
    if expect is not None:
        expect = _integer(f"{where}.expect", expect)
    if gate and expect is None:
        _fail(where, "gate needs an expect value")
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        _fail(where, "note must be text")
    return FieldSpec(body["name"], _integer(f"{where}.at", body["at"], high=1 << 16), kind, to, expect, gate, note)


def load_profile(path: str | Path) -> Profile:
    """Read and validate one profile file. Raises ProfileError."""
    path = Path(path)
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ProfileError(f"Decode profile {path.name} could not be read: {error.strerror or error}") from error
    except ValueError as error:
        raise ProfileError(f"Decode profile {path.name} is not valid JSON: {error}") from error
    return parse_profile(body, source=str(path), where=path.name)


def parse_profile(body: dict, *, source: str = "", where: str = "profile") -> Profile:
    keys = {
        "name",
        "version",
        "status",
        "verified_by",
        "modulation",
        "bit_rates",
        "preamble",
        "sync",
        "length",
        "crc",
        "try",
        "fields",
    }
    _check_keys(where, body, keys, {"name", "version", "status", "modulation", "bit_rates", "sync", "length", "crc"})
    if not isinstance(body["name"], str) or not _NAME.fullmatch(body["name"]):
        _fail(where, "name must be lower-case letters, digits, - or _")
    version = _integer(f"{where}.version", body["version"], low=1, high=10_000)
    if body["status"] not in STATUSES:
        _fail(where, "status must be 'inferred' or 'verified'")
    verified_by = body.get("verified_by")
    if body["status"] == "verified" and not (isinstance(verified_by, str) and verified_by):
        _fail(where, "a verified profile names the run that verified it in 'verified_by'")
    if body["modulation"] != "2fsk":
        _fail(where, "modulation must be '2fsk'")
    rates = body["bit_rates"]
    if not isinstance(rates, list) or not rates:
        _fail(where, "bit_rates must be a list of bit rates")
    bit_rates = tuple(_integer(f"{where}.bit_rates", rate, low=1, high=100_000) for rate in rates)
    preamble = body.get("preamble", {})
    _check_keys(f"{where}.preamble", preamble, {"byte", "min_bits"})
    sync_text = body["sync"]
    if not isinstance(sync_text, str):
        _fail(where, "sync must be hex text")
    try:
        sync = bytes.fromhex(sync_text)
    except ValueError:
        _fail(where, "sync must be hex text such as '3072576C'")
    if not sync:
        _fail(where, "sync must not be empty")
    length = body["length"]
    _check_keys(f"{where}.length", length, {"field", "one_of", "excludes"}, {"one_of"})
    one_of = length["one_of"]
    if not isinstance(one_of, list) or not one_of:
        _fail(where, "length.one_of must be a list of frame lengths")
    lengths = tuple(_integer(f"{where}.length.one_of", item, low=1, high=65_535) for item in one_of)
    excludes = length.get("excludes")
    if excludes not in (None, "crc"):
        _fail(where, "length.excludes must be 'crc' or left out")
    if not isinstance(body["crc"], list) or not body["crc"]:
        _fail(where, "crc must be a list with at least one entry")
    crc = tuple(_crc(index, entry) for index, entry in enumerate(body["crc"]))
    attempts = body.get("try", {})
    _check_keys(f"{where}.try", attempts, {"bit_orders", "polarities", "crc_byte_order"})
    fields = tuple(_field(index, entry) for index, entry in enumerate(body.get("fields", [])))
    names = [field.name for field in fields]
    if len(set(names)) != len(names):
        _fail(where, "field names must be unique")
    length_field = length.get("field")
    if length_field is None and "frame_len" in names:
        length_field = "frame_len"
    if length_field is None and len(lengths) != 1:
        _fail(where, "length.field names the field that holds the frame length (or give a single fixed length)")
    if length_field is not None:
        match = [field for field in fields if field.name == length_field]
        if not match or match[0].type not in FIELD_TYPES:
            _fail(where, f"length.field {length_field!r} must be a number field in 'fields'")
    for field in fields:
        if isinstance(field.to, str) and field.to not in names:
            _fail(where, f"field {field.name!r} ends at unknown field {field.to!r}")
    return Profile(
        name=body["name"],
        version=version,
        status=body["status"],
        verified_by=verified_by,
        modulation="2fsk",
        bit_rates=bit_rates,
        preamble_byte=_integer(f"{where}.preamble.byte", preamble.get("byte", 0x55), high=255),
        preamble_min_bits=_integer(f"{where}.preamble.min_bits", preamble.get("min_bits", 0), high=100_000),
        sync=sync,
        length_field=length_field,
        length_one_of=lengths,
        length_excludes_crc=excludes == "crc",
        crc=crc,
        bit_orders=_choices(f"{where}.try.bit_orders", attempts.get("bit_orders", ["msb", "lsb"]), BIT_ORDERS),
        polarities=_choices(f"{where}.try.polarities", attempts.get("polarities", list(POLARITIES)), POLARITIES),
        crc_byte_orders=_choices(
            f"{where}.try.crc_byte_order", attempts.get("crc_byte_order", ["be", "le"]), CRC_BYTE_ORDERS
        ),
        fields=fields,
        source=source,
    )


def search_path(project_dir: Path | None = None, data_dir: Path | None = None) -> list[Path]:
    """Folders searched, in order: project, shared, built-in."""
    folders = []
    if project_dir is not None:
        folders.append(Path(project_dir) / "decode-profiles")
    if data_dir is not None:
        folders.append(Path(data_dir) / "decode-profiles")
    folders.append(BUILTIN_DIR)
    return folders


def resolve_profile(ref: str, project_dir: Path | None = None, data_dir: Path | None = None) -> Profile:
    """Find `name@version` in the project, then the shared folder, then the built-ins."""
    match = _REF.fullmatch(ref) if isinstance(ref, str) else None
    if match is None:
        raise ProfileError(f"Decode profile reference {ref!r} must look like name@1")
    folders = search_path(project_dir, data_dir)
    for folder in folders:
        path = folder / f"{ref}.json"
        if path.is_file():
            profile = load_profile(path)
            if profile.ref != ref:
                raise ProfileError(f"Decode profile {path} says it is {profile.ref}, not {ref}")
            return profile
    searched = ", ".join(str(folder) for folder in folders)
    raise ProfileError(f"Decode profile {ref} was not found. Searched: {searched}")
