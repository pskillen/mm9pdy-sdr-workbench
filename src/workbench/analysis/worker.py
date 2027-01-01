"""Analysis worker: `python -I -m workbench.analysis.worker <run_dir> --rev N [--only NAME] [--upto-bytes B]`.

Prints one JSON progress object per line (`{"phase", "frac"}`), then a last `{"phase": "done", ...}` line. Writes
`analysis/rev-N/{detector,levels,spectra,audio,fsk2,fsk4,dmr,m17,fm,p25,nxdn,dpmr,ysf,am,ssb,lora,meshtastic,meshcore,tests,table,summary}.json` and
`clips/` through `revs.write_rev`, then
rewrites the run's `export/` folder. An analyser that raises gets
`status: error` with the end of its traceback and never stops the others.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
import traceback
from pathlib import Path

import numpy as np

from workbench.analysis import (
    analog_options,
    bind,
    detector_options,
    digital_options,
    external,
    keyup_audio,
    keyup_iq,
    mesh_keys,
    plugins,
    revs,
    table,
    tests_eval,
)
from workbench.analysis.builtins import (
    ANALOG_MODES,
    DIGITAL_MODES,
    LORA_MODES,
    MESH_MODES,
    MODES,
    RRC_EYE_ANALYSERS,
    TEXT_MODES,
    am,
    audio,
    detector,
    dmr,
    dpmr,
    dtmf,
    fm,
    fsk2,
    fsk4,
    intent,
    legacy_explicit_modes,
    levels,
    lora,
    m17,
    meshcore,
    meshtastic,
    nxdn,
    p25,
    snapshot_analyser_settings,
    spectra,
    ssb,
    text5rm,
    textk5,
    ysf,
)
from workbench.analysis.framed_voice import TIMELINE_MODES, listen_name, over_frames_dir
from workbench.analysis.keyup_edits import (
    EDIT_JOB,
    CaptureGrid,
    Choice,
    DetectedIdentity,
    EditError,
    KeyupChange,
    KeyupChoiceJob,
    KeyupEdits,
    ManualIdentity,
    SampleSpan,
    merge_keyups,
)
from workbench.analysis.result import make_result
from workbench.analysis.stream import (
    AUDIO_RATE,
    WINDOW_AUDIO,
    Detection,
    KeyUp,
    detect,
    gap_free_segments,
    keyup_detection,
)
from workbench.profiles import ProfileError, resolve_profile
from workbench.project.loader import discover_analysers
from workbench.store.export import nearest_marker, write_export
from workbench.store.paths import inside

PER_KEYUP = (
    "levels",
    "spectra",
    "audio",
    "fsk2",
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    "dpmr",
    "ysf",
    *ANALOG_MODES,
    *LORA_MODES,
    *TEXT_MODES,
    "dtmf",
)
GATED = (
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    "dpmr",
    "ysf",
    *ANALOG_MODES,
    *LORA_MODES,
    *TEXT_MODES,
    "dtmf",
)  # analysers whose gate can turn a key-up away: their file lists those under `skipped`
ANALYSERS = ("detector", *PER_KEYUP)
_AUDIO_BASED = (
    "spectra",
    "audio",
    "fsk2",
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    "dpmr",
    "ysf",
    *ANALOG_MODES,
    *TEXT_MODES,
    "dtmf",
)
MODULES = {
    "detector": detector,
    "levels": levels,
    "spectra": spectra,
    "audio": audio,
    "fsk2": fsk2,
    "fsk4": fsk4,
    "dmr": dmr,
    "dtmf": dtmf,
    "m17": m17,
    "fm": fm,
    "p25": p25,
    "nxdn": nxdn,
    "dpmr": dpmr,
    "ysf": ysf,
    "am": am,
    "ssb": ssb,
    "lora": lora,
    "meshcore": meshcore,
    "meshtastic": meshtastic,
    "text5rm": text5rm,
    "textk5": textk5,
}
DEFAULT_PROFILES = ("bk4819-2fsk@1",)
SUMMARY_VALUES = ("level_db", "snr_db", "offset_hz", "peak_dev_hz", "rms_dev_audio_hz", "silent", "clip_frac")
DECODE_VALUES = (
    "profile",
    "profile_status",
    "looks_like_fsk",
    "sync_found",
    "crc_ok",
    "bit_rate_nominal",
    "length",
    "text_stripped",
)
# Analysers that also run in expect mode when the key-up's "Analyze as" choice is the key: NXDN48's eye card is
# the generic 4FSK eye at 2400 Bd, so forcing NXDN measures it as well; dPMR is the same signal class.
ALSO_EXPECTED = {"nxdn": ("fsk4",), "dpmr": ("fsk4",)}
_DETECT_SHARE = 0.6  # the rest of the progress bar belongs to the per-key-up analysers


def emit(phase: str, frac: float, **extra) -> None:
    print(json.dumps({"phase": phase, "frac": round(frac, 3), **extra}), flush=True)


def _expected_with(analyser: str) -> set[str]:
    """The analyser a key-up is analysed as, and the ones that go with it."""
    return {analyser, *ALSO_EXPECTED.get(analyser, ())}


def _failure(module, error: BaseException) -> dict:
    tail = "".join(traceback.format_exception(error)).strip().splitlines()[-6:]
    return make_result(
        module.NAME,
        module.VERSION,
        module.SHA256,
        module.SCOPE,
        status="error",
        error="\n".join(tail),
        notes=[f"{module.NAME} failed: {type(error).__name__}: {error}"],
    )


def _load_previous(source: Path | None, name: str):
    return None if source is None else _read_json(inside(source, Path(f"{name}.json")))


def _decode_summary(result: dict | None) -> dict | None:
    if not result or result.get("status") != "ok":
        return None
    values = result["values"]
    summary = {key: values.get(key) for key in DECODE_VALUES}
    summary["seq"] = (values.get("fields") or {}).get("seq")
    summary["inferred"] = values.get("profile_status") != "verified"
    return summary


EYE_VALUES = (
    "mode",
    "outer_hz",
    "inner_hz",
    "ratio",
    "eye_open",
    "eye_snr_db",
    "decisions_reliable",
    "protocol",
    "m17_sync_found",
    "m17_src",
    "m17_dst",
    "m17_lsf_crc_ok",
    "dmr_sync_found",
    "dmr_call",
    "dmr_src",
    "dmr_dst",
    "dmr_colour_code",
    "dmr_lc_ok",
    "matched_view",
    "ber_est",
    "ber_frames",
    "ber_timing",
    "preamble_raw_peak_hz",
    "preamble_raw_rms_hz",
    "preamble_matched_hz",
    "voice_decoded",
    "voice_silent",
    "voice_quiet",
    "voice_bass_heavy",
    "voice_rms_dbfs",
    "voice_low_share",
    "c2_energy_median",
    # The generic 2400 Bd eye through the standard dPMR and NXDN48 receive filter, and which pulse fits.
    "baud",
    "shaped_outer_hz",
    "shaped_inner_hz",
    "shaped_ratio",
    "shaped_eye_open",
    "shaped_eye_snr_db",
    "shaped_decisions_reliable",
    "pulse_fit",
    "nxdn_rate",  # 48 marks an NXDN key-up whose own figures are through that same standard filter
    "nxdn_standard_read",  # set by nxdn 2.0.0 on: its BER is the standard filter's. Absent before: either filter's
)


def _eye_summary(result: dict | None) -> dict | None:
    """Project an analyser result onto the summary row's existing `eye` fields."""
    if not result or result.get("status") != "ok":
        return None
    values = result["values"]
    return {key: values.get(key) for key in EYE_VALUES}


def _own_eye(result: dict | None, mode: str) -> dict | None:
    """A sync-confirmed P25 or NXDN result's matched-filter eye in the summary's `eye` shape.

    The figures are the same fields fsk4's carry, so the Eye column and Compare read them unchanged: `mode` is the eye
    kind ("4fsk", what those views switch on) and `eye_mode` names the protocol the figures were measured for."""
    eye = _eye_summary(result)
    if eye is None or not isinstance(eye["outer_hz"], (int, float)):
        return None
    values = result["values"]
    # The analysers set `sync` only to say there was none (False); on success it is absent and frames were found.
    sync = values.get("sync")
    if not (sync is True or (sync is not False and values.get(f"{mode}_frames", 0) > 0)):
        return None
    return {**eye, "mode": "4fsk", "eye_mode": mode}


def _preferred_eye(by_name: dict, n: str) -> dict | None:
    """Use a sync-confirmed mode for the list and Compare: M17 (as in the historical Decode cell), then DMR, then
    P25 or NXDN with their own matched-filter figures, then the generic fsk4 eye."""
    for mode in ("m17", "dmr"):
        eye = _eye_summary(by_name[mode].get(n))
        if eye and eye[f"{mode}_sync_found"] is True:
            return eye
    for mode in ("p25", "nxdn", "dpmr", "ysf"):
        eye = _own_eye(by_name.get(mode, {}).get(n), mode)
        if eye:
            return eye
    return _eye_summary(by_name["fsk4"].get(n))


def _preferred_decode(by_name: dict, n: str, choice: str | None = None) -> dict | None:
    """Choose a compact, revision-local description without changing the legacy projections."""
    for mode in TEXT_MODES:
        item = by_name.get(mode, {}).get(n)
        if item and item.get("status") == "ok" and item.get("values", {}).get("sync") is True:
            return {"mode": mode, "values": item["values"]}
    decode = _decode_summary(by_name["fsk2"].get(n))
    if decode and decode.get("sync_found") is True:
        return {"mode": "fsk2", "values": decode}
    fields = {
        "m17": ("m17_sync_found", "m17_src", "m17_dst", "m17_lsf_crc_ok"),
        "dmr": ("dmr_sync_found", "dmr_call", "dmr_src", "dmr_dst", "dmr_colour_code", "dmr_lc_ok"),
        "nxdn": ("nxdn_rate", "nxdn_standard_read", "nxdn_ran", "nxdn_call", "nxdn_src", "nxdn_dst"),
        "dpmr": (
            "dpmr_standard_read",
            "dpmr_colour_code",
            "dpmr_colour_number",
            "dpmr_mode",
            "dpmr_format",
            "dpmr_called",
            "dpmr_called_id",
            "dpmr_own",
            "dpmr_own_id",
        ),
        "ysf": ("ysf_mode", "ysf_call", "ysf_dg_id", "ysf_src", "ysf_dst"),
        "p25": ("p25_nac", "p25_call", "p25_src", "p25_dst", "p25_tgid", "p25_lc_ok"),
        "meshtastic": ("meshtastic_from", "meshtastic_to", "meshtastic_port"),
        "meshcore": ("meshcore_payload", "meshcore_advert_name"),
        "lora": ("lora_sf", "lora_bw_hz", "lora_crc_ok", "lora_frames"),
        "ssb": ("sideband",),
        "fm": ("tone_share", "ctcss_hz", "ctcss_measured_hz", "dcs_code", "dcs_inverted", "dcs_alias"),
    }

    def result(mode):
        item = by_name.get(mode, {}).get(n)
        return item.get("values", {}) if item and item.get("status") == "ok" else None

    def compact(mode, values):
        keys = fields.get(mode, ())
        if mode == "nxdn" and "nxdn_start_known" in values:
            keys += ("nxdn_frames", "nxdn_frames_expected", "nxdn_start_known", "nxdn_end_known")
        return {"mode": mode, "values": {key: values[key] for key in keys if key in values}}

    for mode in ("m17", "dmr", "nxdn", "dpmr", "p25", "ysf", *MESH_MODES, "lora"):
        values = result(mode)
        if values is None or values.get("sync") is False:
            continue
        synced = values.get("sync") is True or (
            values.get(f"{mode}_sync_found") is True if mode in ("m17", "dmr") else values.get(f"{mode}_frames", 0) > 0
        )
        if synced:
            return compact(mode, values)
    item = by_name.get("dtmf", {}).get(n)
    values = item.get("values", {}) if item and item.get("status") == "ok" else {}
    digits = values.get("dtmf_digits")
    if (
        isinstance(digits, str)
        and digits
        and all(c in "123A456B789C*0#D" for c in digits)
        and values.get("dtmf_count") == len(digits)
    ):
        return {"mode": "dtmf", "values": {"dtmf_digits": digits, "dtmf_count": len(digits)}}
    for mode in ("am", "ssb"):
        item = by_name[mode].get(n)
        if item and item.get("source") != "plugin" and item.get("auto_mode_match") is True:
            values = result(mode)
            if values is not None:
                return compact(mode, values)
    for mode in ("fm", "am", "ssb"):
        values = result(mode)
        if values is not None:
            return compact(mode, values)
    diagnostics = ("m17", "dmr", "nxdn", "dpmr", "p25", "ysf", *MESH_MODES, "lora")
    order = (choice, *(mode for mode in diagnostics if mode != choice)) if choice in diagnostics else diagnostics
    for mode in order:
        values = result(mode)
        if values is not None and values.get("sync") is False:
            return {**compact(mode, values), "sync": False}
    return None


def _skip_visibility(files: dict, settings: dict, carried: set[str], previous: dict | None) -> list[str]:
    """Freeze relevance alongside the revision, retaining it for carried gate files."""
    eligible = {
        name: entry for name, entry in settings.items() if isinstance(entry, dict) and entry.get("enabled") is not False
    }
    explicit = legacy_explicit_modes(eligible)
    old_visibility = previous.get("skip_visibility") if isinstance(previous, dict) else None
    visible = []
    for name in GATED:
        gate = files.get(f"{name}.json")
        if not gate:
            continue
        if name in carried and isinstance(old_visibility, list):
            relevant = name in old_visibility
        elif name in ANALOG_MODES:
            relevant = (
                name in explicit
                or gate.get("explicit") is True
                or gate.get("expect") is True
                or any(
                    isinstance(item, dict) and item.get("status") == "ok" and item.get("source") != "plugin"
                    for item in gate.get("keyups", {}).values()
                )
            )
        else:
            relevant = name in explicit or name in eligible or bool(gate.get("keyups"))
        if relevant:
            visible.append(name)
    return visible


def _load_profiles(refs, project_dir: Path | None, data_dir: Path | None) -> tuple[list, ProfileError | None]:
    try:
        return [resolve_profile(ref, project_dir, data_dir) for ref in refs], None
    except ProfileError as error:
        return [], error


def _project_settings(record: dict) -> tuple[tuple[str, ...], Path | None, dict]:
    """What the run's own project snapshot says about analysis: its decode profiles, where its folder is (for
    project-local profiles) and the options for the built-in `levels` analyser (`silent_rms_hz`, and the channel
    width from `bandwidth_hz`, else from the run's frequency). A run with no snapshot gets the defaults."""
    snap = record.get("project_snapshot")
    if not isinstance(snap, dict) or not isinstance(snap.get("manifest"), dict):
        return DEFAULT_PROFILES, None, {}
    manifest = snap["manifest"]
    profiles = tuple(manifest.get("decode_profiles") or DEFAULT_PROFILES)
    folder = Path(snap["path"]) if isinstance(snap.get("path"), str) else None
    options: dict = {}
    frequencies = manifest.get("frequencies") or []
    wanted = record.get("frequency_hz")
    match = next((item for item in frequencies if item.get("hz") == wanted), frequencies[0] if frequencies else None)
    if match and match.get("bandwidth_hz"):
        options["bandwidth_hz"] = float(match["bandwidth_hz"])
    given = _options(snapshot_analyser_settings(record), "levels")
    for name in ("silent_rms_hz", "bandwidth_hz"):
        if isinstance(given.get(name), int | float) and not isinstance(given.get(name), bool):
            options[name] = float(given[name])
    return profiles, folder if folder is not None and folder.is_dir() else None, options


def _options(settings: dict, name: str) -> dict:
    entry = settings.get(name)
    given = entry.get("options") if isinstance(entry, dict) else None
    return given if isinstance(given, dict) else {}


def _fm_options(settings: dict) -> dict:
    """The run's project snapshot's `analysers.fm.options`: `channel` and `ctcss_hz`; anything else is ignored
    (validate reports it)."""
    given = _options(settings, "fm")
    options: dict = {}
    channel = given.get("channel")
    if isinstance(channel, str) and channel in fm.CHANNELS:
        options["channel"] = channel
    tone = given.get("ctcss_hz")
    if isinstance(tone, int | float) and not isinstance(tone, bool) and tone > 0:
        options["ctcss_hz"] = float(tone)
    return options


def _more_options(settings: dict, levels_options: dict | None, mesh_key_block: dict | None = None) -> dict:
    """Per-analyser options from the run's snapshot, shared by full and single-key-up analysis. `mesh_key_block` is
    the owner's mesh keys (`--mesh-keys`); its MeshCore hashtags come before the project's."""
    lora_options = _options(settings, "lora")
    more = (
        {
            "fm": _fm_options(settings),
            "lora": lora.scan_options(
                sf=lora_options.get("sf"),
                bw_hz=lora_options.get("bw_hz"),
                bandwidth_hint=(levels_options or {}).get("bandwidth_hz"),
            ),
        }
        | {name: analog_options.normalize(name, _options(settings, name)) for name in ANALOG_MODES}
        | {name: digital_options.normalize(_options(settings, name)) for name in DIGITAL_MODES}
    )
    for name in TEXT_MODES:
        rates = _options(settings, name).get("rates", [450, 1200])
        more[name] = {
            "rates": rates
            if isinstance(rates, list)
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and 150 <= x <= 4800 for x in rates)
            and rates
            else [450, 1200]
        }
    for name in MESH_MODES:
        more[name] = {"decrypt": _options(settings, name).get("decrypt", "public")}
    hashtags = _options(settings, "meshcore").get("hashtags", [])
    more["meshcore"]["hashtags"] = [*(mesh_key_block or {}).get("meshcore_hashtags", []), *hashtags]
    return more


def _candidate_windows(chosen, more_options: dict) -> int:
    """Complete detector windows inside the largest requested digital analysis prefix."""
    limit = max(
        (
            more_options.get(name, {}).get(digital_options.LIMIT, digital_options.DEFAULT_MAX_ANALYSED_S)
            for name in DIGITAL_MODES
            if name in chosen
        ),
        default=0,
    )
    return (int(limit * AUDIO_RATE) + 1) // WINDOW_AUDIO


def _capture(run_dir: Path, record: dict) -> tuple[Path, int, float, list]:
    dongle = record["dongle"]
    rec = _read_json(inside(run_dir, Path("rec.json"))) or {}
    return (
        inside(run_dir, Path("iq.u8")),
        int(dongle["sample_rate"]),
        float(dongle.get("offset_hz") or 0),
        rec.get("gaps", []),
    )


def _geometry(det: Detection) -> dict:
    grid = CaptureGrid.from_detection(det)
    return {
        "sample_rate": det.sample_rate,
        "segments": [list(pair) for pair in det.segments],
        "offset_hz": det.offset_hz,
        "floor": det.floor,
        "floor_from": det.floor_from,
        "quiet_base_db": det.quiet_base_db,
        "windows": {str(keyup.n): grid.span(keyup).model_dump() for keyup in det.keyups},
    }


def _saved_geometry(record: dict, rev: int) -> dict | None:
    return next(
        (item.get("geometry") for item in (record.get("analysis") or {}).get("revs", []) if item.get("rev") == rev),
        None,
    )


def _restore_keyup(grid: CaptureGrid, geometry: dict | None, row: dict) -> KeyUp:
    n = row["n"]
    if geometry is None:
        return grid.legacy_keyup(n, row.get("t0"), row.get("t1"))
    try:
        if geometry["sample_rate"] != grid.sample_rate or geometry["segments"] != [
            list(pair) for pair in grid.segments
        ]:
            raise ValueError("The capture geometry changed.")
        span = geometry["windows"].get(str(n))
        if span is None:
            return grid.legacy_keyup(n, row.get("t0"), row.get("t1"))
        keyup = grid.keyup(n, SampleSpan.model_validate(span))
        if (round(keyup.t0, 3), round(keyup.t1, 3)) != (row.get("t0"), row.get("t1")):
            raise ValueError("The saved row and window geometry differ.")
        return keyup
    except (KeyError, TypeError, ValueError) as error:
        raise EditError("Re-analyse this run to recover the key-up's original bounds.") from error


def _legacy_geometry(grid: CaptureGrid, rows: list[dict], floor: float | None, offset_hz: float) -> dict:
    windows = {}
    for row in rows:
        try:
            keyup = _restore_keyup(grid, None, row)
        except EditError:
            continue
        if _same_gap_flags(row, keyup):
            windows[str(keyup.n)] = grid.span(keyup).model_dump()
    return {
        "sample_rate": grid.sample_rate,
        "segments": [list(pair) for pair in grid.segments],
        "offset_hz": offset_hz,
        "floor": floor,
        "windows": windows,
    }


def _same_geometry(record, rev, summary, det, identities) -> bool:
    if not isinstance(summary, dict) or not isinstance(summary.get("keyups"), list):
        return False
    grid = CaptureGrid.from_detection(det)
    geometry = _saved_geometry(record, rev)
    if geometry is not None and (
        geometry.get("offset_hz") != det.offset_hz
        or geometry.get("sample_rate") != grid.sample_rate
        or geometry.get("segments") != [list(pair) for pair in grid.segments]
    ):
        return False
    old = summary["keyups"]
    try:
        return len(old) == len(det.keyups) and all(
            _restore_keyup(grid, geometry, row) == keyup
            and _same_gap_flags(row, keyup)
            and (
                row.get("manual") == identities[keyup.n].id
                if isinstance(identities[keyup.n], ManualIdentity)
                else not row.get("manual")
            )
            for row, keyup in zip(old, det.keyups, strict=True)
        )
    except (EditError, KeyError, TypeError):
        return False


def _same_gap_flags(row: dict, keyup: KeyUp) -> bool:
    return all(row.get(name, getattr(keyup, name)) == getattr(keyup, name) for name in ("after_gap", "near_gap"))


def _by_name(files: dict) -> dict:
    return {name: files.get(f"{name}.json", {}).get("keyups", {}) for name in PER_KEYUP}


def _row_measurements(by_name: dict, n: str, choice: Choice | None) -> dict:
    values = by_name["levels"].get(n, {}).get("values", {})
    return {
        "values": {name: values.get(name) for name in SUMMARY_VALUES},
        "decode": _decode_summary(by_name["fsk2"].get(n)),
        "decode_mode": _preferred_decode(by_name, n, choice.analyser if choice else None),
        "eye": _preferred_eye(by_name, n),
    }


def _edit_fields(identity: DetectedIdentity | ManualIdentity, choice: Choice | None) -> dict:
    fields = {"manual": identity.id} if isinstance(identity, ManualIdentity) else {}
    if fields or choice is not None:
        fields["identity"] = identity.model_dump(mode="json")
    if choice is not None:
        fields["analyse_as"] = choice.model_dump(mode="json")
    return fields


def _measure_keyup(
    det,
    keyup,
    iq,
    chosen,
    staging,
    profile_list,
    profile_error,
    step,
    levels_options=None,
    expect=(),
    voice_decoders=None,
    more_options=None,
    owner_keys=None,
    key_notes=None,
    retained=None,
) -> dict[str, dict | fsk4.Skipped]:
    """Run the chosen per-key-up analysers on one key-up. An analyser that raises gets an error result.
    `voice_decoders` is the config's `decoders` block: `{mode: setting}`, each mode's own voice decoder."""
    voice_decoders = voice_decoders or {}
    more_options = more_options or {}
    made: dict[str, dict | fsk4.Skipped] = {}

    def attempt(name: str, call, *args, **options) -> None:
        try:
            made[name] = call(*args, **options)
        except Exception as error:  # noqa: BLE001
            made[name] = _failure(MODULES[name], error)

    step("levels" if "levels" in chosen else "spectra", 0.0)
    if "levels" in chosen:
        attempt(
            "levels",
            lambda: levels.run(
                det, keyup, iq, progress=lambda frac: step("levels", 0.7 * frac), **(levels_options or {})
            ),
        )
    lora_modes = [name for name in LORA_MODES if name in chosen]
    if lora_modes:
        step(lora_modes[0], 0.7)
        try:
            key = keyup_iq.load(det, keyup, iq, scan_options=(more_options or {}).get("lora", {}))
        except Exception as error:  # noqa: BLE001
            made.update({name: _failure(MODULES[name], error) for name in lora_modes})
        else:
            for name in lora_modes:
                options = dict((more_options or {}).get(name, {})) if name in MESH_MODES else {}
                if name in MESH_MODES:
                    options["extra_keys"] = (owner_keys or {}).get(name, ())
                attempt(name, MODULES[name].run, key, expect=name in expect, **options)
                if name in MESH_MODES and isinstance(made[name], dict):
                    made[name]["notes"].extend((key_notes or {}).get(name, ()))
    wanted = [name for name in _AUDIO_BASED if name in chosen]
    if not wanted:
        return made
    step("spectra", 0.7)
    try:
        loaded = keyup_audio.load(det, keyup, iq, _candidate_windows(wanted, more_options))
    except Exception as error:  # noqa: BLE001
        return made | {name: _failure(MODULES[name], error) for name in wanted}
    rates = set()
    for name in TEXT_MODES:
        if name in wanted:
            rates.update(more_options.get(name, {}).get("rates", (450, 1200)))
    if rates:
        loaded.text_rates = tuple(sorted(rates))
    for name in TEXT_MODES:
        if name in wanted:
            attempt(name, MODULES[name].run, loaded, expect=name in expect)
    if "dtmf" in wanted:
        attempt("dtmf", dtmf.run, loaded, expect="dtmf" in expect)
    if "spectra" in wanted:
        attempt("spectra", lambda: spectra.run(loaded))
    if "audio" in wanted:
        attempt("audio", lambda: audio.run(keyup.n, loaded, staging.path / "clips"))
    if "fsk2" in wanted:
        if profile_error is not None:
            made["fsk2"] = _failure(fsk2, profile_error)
        else:
            attempt("fsk2", lambda: fsk2.run(loaded, profile_list))
    eye_names = [name for name in RRC_EYE_ANALYSERS if name in wanted]
    for index, name in enumerate(eye_names):
        options = {"near_gap": keyup.near_gap}
        if name in ("dmr", "m17"):
            options.update(
                expect=name in expect, n=keyup.n, voice_dir=staging.path / name, **more_options.get(name, {})
            )
        if name == "fsk4":
            options["expect"] = name in expect
        if name == "dmr":
            options.update(frames_dir=staging.path / name, decoder=voice_decoders.get(name))
        attempt(
            name,
            MODULES[name].run,
            loaded,
            progress=lambda frac, name=name, index=index: step(name, 0.7 + 0.3 * (index + frac) / len(eye_names)),
            **options,
        )
    if "p25" in wanted:
        attempt(
            "p25",
            lambda: p25.run(
                loaded,
                near_gap=keyup.near_gap,
                n=keyup.n,
                frames_dir=staging.path / "p25",
                voice_dir=staging.path / "p25",
                decoder=voice_decoders.get("p25"),
                expect="p25" in expect,
                **more_options.get("p25", {}),
            ),
        )
    if "nxdn" in wanted:
        attempt(
            "nxdn",
            lambda: nxdn.run(
                loaded,
                near_gap=keyup.near_gap,
                n=keyup.n,
                frames_dir=staging.path / "nxdn",
                voice_dir=staging.path / "nxdn",
                decoder=voice_decoders.get("nxdn"),
                expect="nxdn" in expect,
                **more_options.get("nxdn", {}),
            ),
        )
    if "dpmr" in wanted:
        attempt(
            "dpmr",
            lambda: dpmr.run(
                loaded,
                near_gap=keyup.near_gap,
                n=keyup.n,
                frames_dir=staging.path / "dpmr",
                voice_dir=staging.path / "dpmr",
                decoder=voice_decoders.get("dpmr"),
                expect="dpmr" in expect,
                **more_options.get("dpmr", {}),
            ),
        )
    if "ysf" in wanted:
        attempt(
            "ysf",
            ysf.run,
            loaded,
            near_gap=keyup.near_gap,
            expect="ysf" in expect,
            n=keyup.n,
            frames_dir=staging.path / "ysf",
            voice_dir=staging.path / "ysf",
            voice_decoders=voice_decoders,
            **more_options.get("ysf", {}),
        )
    if "fm" in wanted:
        attempt(
            "fm",
            lambda: fm.run(
                loaded,
                near_gap=keyup.near_gap,
                expect="fm" in expect,
                n=keyup.n,
                voice_dir=staging.path / "fm",
                synced_modes=fm.confirmed_sync_modes((retained or {}) | made),
                **more_options.get("fm", {}),
            ),
        )
    for name in ANALOG_MODES:
        if name in wanted:
            attempt(
                name,
                MODULES[name].run,
                loaded,
                near_gap=keyup.near_gap,
                expect=name in expect,
                n=keyup.n,
                voice_dir=staging.path / name,
                playback_plot=True,
                **more_options.get(name, {}),
            )
    return made


def analyse_run(
    run_dir: Path,
    rev: int,
    *,
    only: str | None = None,
    upto_bytes: int | None = None,
    threshold_db: float | None = None,
    point: bool = True,
    profiles: tuple[str, ...] | None = None,
    project_dir: Path | None = None,
    data_dir: Path | None = None,
    export: bool = True,
    plugin_memory_bytes: int | None = None,
    dmr_decoder: dict | None = None,
    voice_decoders: dict | None = None,
    mesh_key_block: dict | None = None,
    edits: KeyupEdits | None = None,
    base_rev: int | None = None,
) -> dict:
    """`voice_decoders` is the config's `decoders` block (`{mode: setting}`); `dmr_decoder` sets its `dmr` alone."""
    voice_decoders = {**(voice_decoders or {}), **({"dmr": dmr_decoder} if dmr_decoder else {})}
    owner_keys, key_notes = mesh_keys.load(mesh_key_block or {})
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    saved_edits = edits if edits is not None else KeyupEdits.from_record(record)
    project_profiles, project_folder, levels_options = _project_settings(record)
    settings = snapshot_analyser_settings(record)
    intents = {name: intent(name, settings, named=name == only) for name in MODES}
    off = {name for name, intent in intents.items() if intent == "off"}
    if only in off:
        raise ValueError(f"The {only} analyser is off for this run.")
    expect = {name for name, intent in intents.items() if intent == "expect"}
    more_options = _more_options(settings, levels_options, mesh_key_block)
    profiles = tuple(profiles) if profiles else project_profiles
    project_dir = project_dir if project_dir is not None else project_folder
    iq, rate, offset_hz, gaps = _capture(run_dir, record)
    provisional = upto_bytes is not None
    if provisional:
        if edits is not None:
            raise EditError("Finish the recording before editing key-ups.")
        saved_edits = KeyupEdits()
    detector_settings = saved_edits.detector or detector_options.RunDetector.project(_options(settings, "detector"))
    if threshold_db is None:
        threshold_db = detector_settings.threshold_db
    previous_rev = revs.current(run_dir)
    if base_rev is not None:
        _pinned_summary(run_dir, base_rev)
    source = None if previous_rev is None else revs.rev_dir(run_dir, previous_rev)
    previous = _load_previous(source, "summary")
    custom = _custom_names(project_dir)
    if only is not None and only not in ANALYSERS and only not in custom:
        known = ", ".join([*ANALYSERS, *custom])
        raise ValueError(f"There is no analyser called {only!r} (the choices are {known})")
    plugin_rows: dict[str, dict] = {}
    files: dict[str, object] = {}
    errors = 0
    keyups: list[dict] = []
    carried: set[str] = set()
    staging = revs.Staging(run_dir, rev)  # clips are written here as they are made
    emit("detect", 0.0)
    try:
        det = detect(
            iq,
            rate,
            offset_hz,
            threshold_db=threshold_db,
            wide_bws=more_options["lora"]["bws"] if any(name not in off for name in LORA_MODES) else (),
            **detector_settings.grouping(),
            upto_bytes=upto_bytes,
            gaps=gaps,
            progress=lambda frac: emit("detect", _DETECT_SHARE * frac),
        )
    except Exception as error:  # noqa: BLE001
        files["detector.json"] = _failure(detector, error)
        errors += 1
        det = None
    geometry, notices = None, []
    suppressed_keyups = []
    if det is not None:
        if not provisional and not detector_settings.whole_capture and det.hot:
            # Exact pre-join evidence. Never infer detections from rounded display traces.
            (staging.path / "hot.bin").write_bytes(b"".join(np.packbits(segment).tobytes() for segment in det.hot))
        merged = merge_keyups(det, saved_edits)
        if saved_edits.manual:
            suppressed_keyups = [
                {"t0": round(keyup.t0, 3), "t1": round(keyup.t1, 3)}
                for keyup in det.keyups
                if keyup.n not in merged.identities
            ]
        det = merged.detection
        geometry = _geometry(det)
        if (
            only is not None
            and source is not None
            and not _same_geometry(record, previous_rev, previous, det, merged.identities)
        ):
            only = None
            off = {name for name in MODES if intent(name, settings) == "off"}
            expect = {name for name in MODES if intent(name, settings) == "expect"}
        run_names = ANALYSERS if only is None else ("detector", only)
        files["detector.json"] = detector.run(det)
        chosen = [name for name in PER_KEYUP if name in run_names and name not in off]
        notices = list(merged.notices)
        choices = {}
        for number, choice in merged.choices.items():
            if (
                choice.analyser in PER_KEYUP
                or _choice_plugin(project_dir, custom, settings, choice.analyser) is not None
            ):
                choices[number] = choice
            else:
                notices.append(f"The {choice.analyser} analyser is unavailable for key-up #{number}.")
        # A forced mode that is off in the snapshot gets results only for the selected rows.
        forced = {choice.analyser for choice in choices.values()} & off
        measured = [*chosen, *sorted(forced)]
        results: dict[str, dict[str, dict]] = {name: {} for name in measured}
        # key-ups an analyser's gate turned away, with the reason
        skipped: dict[str, dict[str, str]] = {name: {} for name in GATED}
        profile_list, profile_error = ([], None)
        if "fsk2" in chosen:
            profile_list, profile_error = _load_profiles(profiles, project_dir, data_dir)
        total = max(1, len(det.keyups))
        bound: dict[int, dict] = {
            keyup.n: bind.bind_keyup(record, round(keyup.t0, 3), round(keyup.t1, 3)) for keyup in det.keyups
        }
        for index, keyup in enumerate(det.keyups):

            def step(name: str, part: float, index: int = index) -> None:
                emit(name, _DETECT_SHARE + (1 - _DETECT_SHARE) * (index + part) / total)

            # The `bandwidth` tag in force when the key-up started sets the channel width it is measured in.
            width = bind.bandwidth_hz(bound[keyup.n]["tags"])
            options = {**levels_options, "bandwidth_hz": width} if width else levels_options
            choice = choices.get(keyup.n)
            keyup_expect = expect | (_expected_with(choice.analyser) if choice else set())
            made = _measure_keyup(
                det,
                keyup,
                iq,
                [*chosen, choice.analyser] if choice and choice.analyser in forced else chosen,
                staging,
                profile_list,
                profile_error,
                step,
                options,
                keyup_expect,
                voice_decoders,
                more_options,
                owner_keys,
                key_notes,
            )
            for name, result in made.items():
                if isinstance(result, fsk4.Skipped):
                    skipped[name][str(keyup.n)] = result.reason
                    continue
                if name in ("fm", *TIMELINE_MODES) and result["status"] != "ok":
                    _remove_artifacts(staging.path, name, keyup.n)
                if name in _OFFLOAD:
                    result = _offload_series(result, staging, keyup.n, _OFFLOAD[name])
                results[name][str(keyup.n)] = result
                errors += result["status"] != "ok"
        for name in measured:
            files[f"{name}.json"] = {"keyups": results[name]}
            if name in GATED:
                files[f"{name}.json"]["skipped"] = skipped[name]
            if name in ANALOG_MODES and name in expect:
                files[f"{name}.json"]["expect"] = True
        for name in PER_KEYUP:
            if name in chosen or name in off:
                continue
            kept = _load_previous(source, name)
            # Geometry already matched the source revision. Check that the analyser covered those rows.
            if kept is not None and set(kept.get("keyups", {})) | set(kept.get("skipped", {})) == {
                str(keyup.n) for keyup in det.keyups
            }:
                files[f"{name}.json"] = kept
                carried.add(name)
                for folder in {_FOLDERS.get(name), _OFFLOAD.get(name)} - {None}:
                    _carry_folder(source, staging.path, folder)
        # A pre-split revision stores DMR frames alongside its fsk4 result. Once a revision has a
        # dmr.json, that analyser owns dmr/ and its carry-forward follows its own result file.
        if (
            "fsk4.json" in files
            and "fsk4" not in chosen
            and "dmr" not in chosen
            and "dmr" not in off
            and _load_previous(source, "dmr") is None
        ):
            _carry_folder(source, staging.path, "dmr")
        by_name = _by_name(files)
        for keyup in det.keyups:
            identity = merged.identities[keyup.n]
            choice = choices.get(keyup.n)
            keyups.append(
                {
                    "n": keyup.n,
                    "t0": round(keyup.t0, 3),
                    "t1": round(keyup.t1, 3),
                    "length_s": round(keyup.length_s, 3),
                    "after_gap": keyup.after_gap,
                    "near_gap": keyup.near_gap,
                    **_row_measurements(by_name, str(keyup.n), choice),
                    **bound[keyup.n],
                    **_edit_fields(identity, choice),
                }
            )
        errors += _run_plugins(
            source,
            det,
            files,
            keyups,
            record,
            run_dir,
            iq,
            staging,
            project_dir,
            custom,
            only,
            tuple(profiles),
            plugins.Limits(**({"memory_bytes": plugin_memory_bytes} if plugin_memory_bytes else {})),
            plugin_rows,
            provisional=provisional,
        )
    if det is None and edits is not None:
        raise EditError("The capture could not be analysed. The key-up edit was left unsaved.")
    try:
        return _finalize_analysis(
            record,
            files,
            keyups,
            plugin_rows,
            errors,
            settings,
            carried,
            previous,
            source,
            staging,
            project_dir,
            threshold_db=threshold_db,
            upto_bytes=upto_bytes,
            point=point,
            export=export,
            plugin_memory_bytes=plugin_memory_bytes,
            geometry=geometry,
            notices=notices,
            suppressed_keyups=suppressed_keyups,
            edits=edits,
            evaluate=det is not None,
            base_rev=base_rev,
        )
    finally:
        if base_rev is not None:
            staging.discard()


def _finalize_analysis(
    record,
    files,
    keyups,
    plugin_rows,
    errors,
    settings,
    carried,
    previous,
    source,
    staging,
    project_dir,
    *,
    threshold_db,
    upto_bytes,
    point,
    export,
    plugin_memory_bytes,
    geometry,
    notices,
    suppressed_keyups,
    edits=None,
    evaluate=True,
    targeted=False,
    base_rev=None,
) -> dict:
    run_dir, rev = staging.run_dir, staging.rev
    provisional = upto_bytes is not None
    computed = None
    ext = external.ExternalSet()
    if evaluate:
        if targeted:
            ext = external.ExternalSet.of(record, staging.path)
            ext.attach(keyups)
        else:
            ext = _pick_up_external(record, run_dir, staging, keyups, source)
        tests = _evaluate_tests(
            record, keyups, files, staging.path, run_dir, rev, project_dir, provisional, plugin_memory_bytes, ext
        )
        files["tests.json"] = tests
        _put_verdicts(keyups, tests)
        results = {**_collect_results(files, staging.path), **ext.results(keyups)}
        files["table.json"] = _build_table(record, rev, keyups, tests, results)
        computed = tests["run"]["computed"]
    visible = set(_skip_visibility(files, settings, carried, previous))
    visible.update(
        name
        for row in keyups
        if "analyse_as" in row
        for name in _expected_with(row["analyse_as"]["analyser"])
        if name in GATED and f"{name}.json" in files
    )
    effective = edits if edits is not None else KeyupEdits.from_record(record)
    detector_settings = effective.detector or detector_options.RunDetector.project(_options(settings, "detector"))
    files["summary.json"] = {
        "detector": {**detector_settings.model_dump(), "threshold_db": threshold_db},
        "rev": rev,
        "provisional": provisional,
        "upto_bytes": upto_bytes,
        "keyups": keyups,
        "errors": errors,
        "plugins": plugin_rows,
        "external": ext.summary(),
        "skip_visibility": [name for name in GATED if name in visible],
        **({"keyup_notices": notices} if notices else {}),
        **({"suppressed_keyups": suppressed_keyups} if suppressed_keyups else {}),
    }
    if targeted:
        # The staged copy already has the original bytes for the carried analyser files.
        for name in carried:
            files.pop(f"{name}.json", None)
    if base_rev is not None and revs.current(run_dir) != base_rev:
        raise EditError("The results changed. Open the latest results and try again.")
    emit("write", 1.0)
    revs.write_rev(run_dir, rev, files, provisional=provisional, upto_bytes=upto_bytes, staging=staging)
    export_error = None
    if export and (point or edits is None):
        try:
            write_export(run_dir, rev)
        except Exception as error:  # noqa: BLE001 - the revision is complete; a failed export must not undo it
            export_error = f"{type(error).__name__}: {error}"
    block = revs.analysis_block(run_dir, rev, provisional=provisional, upto_bytes=upto_bytes, threshold_db=threshold_db)
    if geometry is not None:
        block["revs"][-1]["geometry"] = geometry
    if point:
        revs.point_run_json(run_dir, block, edits=edits)
        revs.prune(run_dir)
    emit(
        "done",
        1.0,
        rev=rev,
        keyups=len(keyups),
        errors=errors,
        analysis=block,
        export_error=export_error,
        computed=computed,
        **({"keyup_edits": edits.model_dump(mode="json")} if edits is not None else {}),
    )
    return block


def _pinned_summary(run_dir: Path, base_rev: int) -> tuple[Path, dict]:
    if revs.current(run_dir) != base_rev:
        raise EditError("The results changed. Open the latest results and try again.")
    source = revs.rev_dir(run_dir, base_rev)
    summary = _read_json(inside(source, Path("summary.json")))
    if (
        not isinstance(summary, dict)
        or summary.get("provisional")
        or summary.get("upto_bytes") is not None
        or not isinstance(summary.get("keyups"), list)
    ):
        raise EditError("A finished analysis is needed to edit key-ups.")
    return source, summary


def _remove_artifacts(staging: Path, name: str, number: int) -> None:
    folder = _FOLDERS.get(name)
    if folder is None:
        return
    key = f"k{number:02d}"
    if name == "audio":
        inside(staging, Path(_OFFLOAD[name]) / f"{key}.json").unlink(missing_ok=True)
    paths = [audio.clip_name(number)] if name == "audio" else [f"{key}.json"]
    if name in ("fm", *TIMELINE_MODES, *ANALOG_MODES):
        paths += [f"{key}-voice.wav", f"{key}-voice.mp3"]
    if name in TIMELINE_MODES:
        paths.append(listen_name(number))
    if name in ("dmr", "nxdn", "dpmr", "p25", "ysf"):
        paths += [f"{number}.frames", f"{number}.json"]
    for path in paths:
        inside(staging, Path(folder) / path).unlink(missing_ok=True)
    if name in TIMELINE_MODES:
        overs = inside(staging, over_frames_dir(Path(folder), number))
        if overs.is_dir():
            shutil.rmtree(overs)


def _replace_builtin(files, staging, name, keyup, result) -> None:
    number = str(keyup.n)
    body = files.setdefault(f"{name}.json", {"keyups": {}})
    body["keyups"].pop(number, None)
    if name in GATED:
        body.setdefault("skipped", {}).pop(number, None)
    if isinstance(result, fsk4.Skipped):
        _remove_artifacts(staging.path, name, keyup.n)
        body["skipped"][number] = result.reason
    elif result is not None:
        if result["status"] != "ok":
            _remove_artifacts(staging.path, name, keyup.n)
        if name in _OFFLOAD:
            result = _offload_series(result, staging, keyup.n, _OFFLOAD[name])
        body["keyups"][number] = result


def _target_errors(files, plugin_rows) -> int:
    return (
        int(files.get("detector.json", {}).get("status") == "error")
        + sum(row.get("status") != "ok" for results in _by_name(files).values() for row in results.values())
        + sum(
            row.get("errors", 0) + row.get("timeouts", 0) or int(row.get("status") != "ok")
            for row in plugin_rows.values()
        )
    )


def analyse_keyup(
    run_dir: Path,
    rev: int,
    *,
    base_rev: int,
    number: int,
    analyser: str | None,
    **options,
) -> dict:
    """Apply one choice through the same targeted pass as a batch."""
    edit = KeyupChoiceJob(base_rev=base_rev, changes=(KeyupChange(number=number, analyser=analyser),))
    return analyse_keyups(run_dir, rev, edit=edit, **options)


def analyse_keyups(
    run_dir: Path,
    rev: int,
    *,
    edit: KeyupChoiceJob,
    data_dir: Path | None = None,
    point: bool = True,
    export: bool = True,
    plugin_memory_bytes: int | None = None,
    voice_decoders: dict | None = None,
    mesh_key_block: dict | None = None,
) -> dict:
    """Stage all Analyse as changes against the current finished revision.

    For lane publication use point=False, then persist the returned analysis block and the emitted edit together.
    """
    base_rev = edit.base_rev
    source, previous = _pinned_summary(run_dir, base_rev)
    owner_keys, key_notes = mesh_keys.load(mesh_key_block or {})
    record = json.loads(inside(run_dir, Path("run.json")).read_text(encoding="utf-8"))
    edits = KeyupEdits.from_record(record)
    rows = previous.get("keyups", [])
    by_number = {row["n"]: row for row in rows}
    if any(change.number not in by_number for change in edit.changes):
        raise EditError("This key-up is missing from the current results.")
    iq, rate, offset_hz, gaps = _capture(run_dir, record)
    total = iq.stat().st_size // 2
    grid = CaptureGrid(rate, tuple(gap_free_segments(total, rate, gaps)))
    geometry = _saved_geometry(record, base_rev)
    detector_body = _read_json(inside(source, Path("detector.json"))) or {}
    detector_values = detector_body.get("values", {})
    settings = snapshot_analyser_settings(record)
    profiles, project_dir, levels_options = _project_settings(record)
    custom = _custom_names(project_dir)
    threshold = float(detector_values.get("threshold_db", (record.get("analysis") or {}).get("threshold_db", 10.0)))
    staging = revs.Staging(run_dir, rev)
    try:
        staging.copy_from(base_rev)
        files = {
            f"{name}.json": body
            for name in ANALYSERS
            if isinstance(body := _read_json(inside(staging.path, Path(f"{name}.json"))), dict)
        }
        plugin_rows = dict(previous.get("plugins", {}))
        carried = set(ANALYSERS)
        for change in edit.changes:
            number, analyser = change.number, change.analyser
            row = by_number[number]
            keyup = _restore_keyup(grid, geometry, row)
            if (
                not _same_gap_flags(row, keyup)
                or geometry is not None
                and geometry.get("offset_hz") != offset_hz
                or "seconds" in detector_values
                and detector_values["seconds"] != round(total / rate, 3)
                or "gaps" in detector_values
                and detector_values["gaps"] != len(grid.segments) - 1
            ):
                raise EditError("Re-analyse this run to recover the key-up's original bounds.")
            identity = (
                ManualIdentity(id=row["manual"]) if row.get("manual") else DetectedIdentity(span=grid.span(keyup))
            )
            former = Choice.model_validate(row["analyse_as"]) if "analyse_as" in row else None
            if former is None:
                former = next((choice for choice in edits.choices if choice.identity == identity), None)
            if former is not None and former not in edits.choices:
                raise EditError("The saved choice changed. Open the latest results and try again.")
            anchor = former.identity if former else identity
            edits = edits.choose(anchor, analyser)
            choice = Choice(identity=anchor, analyser=analyser) if analyser is not None else None
            names = list(
                dict.fromkeys(
                    name
                    for chosen_analyser in (former.analyser if former else None, analyser)
                    if chosen_analyser is not None
                    for name in (chosen_analyser, *ALSO_EXPECTED.get(chosen_analyser, ()))
                )
            )
            off = {name for name in MODES if name != analyser and intent(name, settings) == "off"}
            blocks = {
                name: _choice_plugin(project_dir, custom, settings, name) for name in names if name not in PER_KEYUP
            }
            if analyser is not None and (analyser in off or analyser not in PER_KEYUP and blocks.get(analyser) is None):
                raise EditError(f"The {analyser} analyser is unavailable for this key-up.")
            if analyser in blocks:
                prior_plugin = _read_json(inside(source, Path("plugins") / f"{analyser}.json")) or {}
                if "capture" in prior_plugin:
                    raise EditError(f"Re-analyse this run before editing the {analyser} result. Its scope changed.")
            carried.difference_update(names)
            chosen = [name for name in names if name in PER_KEYUP and name not in off]
            by_name = _by_name(files)
            n = str(number)
            retained = {name: found[n] for name, found in by_name.items() if name not in names and n in found}
            for name in names:
                if name in PER_KEYUP:
                    _remove_artifacts(staging.path, name, number)
            if geometry is None:
                floor_db = detector_values.get("floor_db")
                floor = 10 ** (floor_db / 10) if floor_db is not None else None
                geometry = _legacy_geometry(grid, rows, floor, offset_hz)
            floor = geometry["floor"]
            if floor is None and "levels" in chosen:
                raise EditError("Re-analyse this run to recover the key-up's noise floor.")
            more_options = _more_options(settings, levels_options, mesh_key_block)
            det = keyup_detection(
                iq,
                rate,
                offset_hz,
                gaps,
                keyup,
                floor,
                threshold,
                measure_levels="levels" in chosen,
                candidate_windows=_candidate_windows(chosen, more_options),
                floor_from=geometry.get("floor_from", detector_values.get("floor_from")),
                quiet_base_db=geometry.get("quiet_base_db"),
            )
            if chosen:
                profile_list, profile_error = (
                    _load_profiles(profiles, project_dir, data_dir) if "fsk2" in chosen else ([], None)
                )
                width = bind.bandwidth_hz(row.get("tags", {}))
                options = {**levels_options, "bandwidth_hz": width} if width else levels_options
                expect = {name for name in MODES if intent(name, settings, named=name == analyser) == "expect"}
                expect |= _expected_with(analyser) if analyser is not None else set()
                made = _measure_keyup(
                    det,
                    keyup,
                    iq,
                    chosen,
                    staging,
                    profile_list,
                    profile_error,
                    emit,
                    options,
                    expect,
                    voice_decoders,
                    more_options,
                    owner_keys=owner_keys,
                    key_notes=key_notes,
                    retained=retained,
                )
            else:
                made = {}
            for name in names:
                if name in PER_KEYUP and (name in made or f"{name}.json" in files):
                    _replace_builtin(files, staging, name, keyup, made.get(name))
            _replace_plugins(
                blocks,
                plugin_rows,
                det,
                _by_name(files),
                record,
                iq,
                staging,
                project_dir,
                profiles,
                rows,
                row,
                plugins.Limits(**({"memory_bytes": plugin_memory_bytes} if plugin_memory_bytes else {})),
            )
            for key in ("identity", "analyse_as"):
                row.pop(key, None)
            row.update(_row_measurements(_by_name(files), n, choice))
            row.update(_edit_fields(identity, choice))
        return _finalize_analysis(
            record,
            files,
            rows,
            plugin_rows,
            _target_errors(files, plugin_rows),
            settings,
            carried,
            previous,
            source,
            staging,
            project_dir,
            threshold_db=threshold,
            upto_bytes=None,
            point=point,
            export=export,
            plugin_memory_bytes=plugin_memory_bytes,
            geometry=geometry,
            notices=previous.get("keyup_notices", []),
            suppressed_keyups=previous.get("suppressed_keyups", []),
            edits=edits,
            targeted=True,
            base_rev=base_rev,
        )
    finally:
        staging.discard()


def _replace_plugins(
    blocks,
    plugin_rows,
    det,
    by_name,
    record,
    iq,
    staging,
    project_dir,
    profiles,
    rows,
    row,
    limits,
) -> None:
    n = str(row["n"])
    key = f"k{row['n']:02d}"
    marks = [
        m
        for m in record.get("marks", [])
        if isinstance(m, dict) and m.get("label") and isinstance(m.get("t"), int | float)
    ]
    for name, block in blocks.items():
        if not plugins.NAME.fullmatch(name):
            continue
        path = inside(staging.path, Path("plugins") / f"{name}.json")
        saved = _read_json(path) or {}
        siblings = saved.get("keyups", {})
        if "capture" in saved:
            # A carried capture result belongs to the base revision and has no editable row.
            continue
        siblings.pop(n, None)
        inside(staging.path, Path("plugins") / name / f"{key}.json").unlink(missing_ok=True)
        images = inside(staging.path, Path("plugins") / name / key)
        if images.is_dir():
            shutil.rmtree(images)
        if block is None:
            if path.is_file():
                path.write_text(json.dumps({"keyups": siblings}), encoding="utf-8")
                plugin_rows[name] = plugins.summarize_keyups(plugin_rows.get(name, {}), siblings)
            continue
        before = frozenset(plugins._descendants())
        try:
            run = _invoke_plugin(
                block,
                det,
                by_name,
                marks,
                {row["n"]: row},
                rows,
                record,
                staging.run_dir,
                iq,
                staging,
                project_dir,
                profiles,
                limits,
            )
        except Exception as error:  # noqa: BLE001 - the other key-ups and analysers remain usable
            plugins.kill_descendants(before)
            reason = f"The analyser could not be run: {type(error).__name__}"
            run = {
                "scope": "keyup",
                "status": "error",
                "results": {
                    n: plugins.failure(
                        block, "keyup", {"rev": staging.rev, "profiles": list(profiles)}, "error", reason
                    )
                },
            }
        finally:
            scratch = inside(staging.path, Path(".scratch") / name)
            shutil.rmtree(scratch, ignore_errors=True)
            with contextlib.suppress(OSError):
                scratch.parent.rmdir()
        if run["results"][n]["status"] != "ok" and images.is_dir():
            shutil.rmtree(images)
        plugin_rows[name] = plugins.write_results(staging.path, block, run, siblings=siblings)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _collect_results(files: dict | None, directory: Path) -> dict[str, dict]:
    """`{analyser: {n: result}}` for tests: the built-ins from `files` (being built) or from the revision's files, then
    the project's own analysers from `plugins/`. Results of a capture-scope analyser have no key-ups and are left out."""
    found: dict[str, dict] = {}
    for name in PER_KEYUP:
        body = files.get(f"{name}.json") if files is not None else _read_json(directory / f"{name}.json")
        if isinstance(body, dict) and isinstance(body.get("keyups"), dict):
            found[name] = body["keyups"]
    for path in sorted((directory / "plugins").glob("*.json")):
        body = _read_json(path)
        if isinstance(body, dict) and isinstance(body.get("keyups"), dict):
            found[path.stem] = body["keyups"]
    return found


def _pick_up_external(
    record: dict, run_dir: Path, staging: revs.Staging, rows: list[dict], previous: Path | None
) -> external.ExternalSet:
    """The results actions' files for the revision being built: records kept from the previous revision (or from the
    staging copy of it) when the action has not run again, read afresh otherwise, written to `external/`, with each
    key-up's bound values put on its summary row. A failure here is one error record, never a failed revision."""
    carried = None if previous is None else previous / "external"
    try:
        made = external.collect(record, run_dir, carried)
        external.write(staging.path, made)
    except Exception as error:  # noqa: BLE001 - the analysers' results must still be written
        made = {}
        note = f"Results from actions could not be picked up: {type(error).__name__}: {error}"
        print(note, file=sys.stderr)
    ext = external.ExternalSet.build(record, made)
    ext.attach(rows)
    return ext


def _evaluate_tests(
    record, rows, files, directory, run_dir, rev, project_dir, provisional, plugin_memory_bytes=None, ext=None
) -> dict:
    """The `tests.json` body. A failure of the tests themselves is written as such; it never sinks the revision."""
    limits = plugins.Limits(**({"memory_bytes": plugin_memory_bytes} if plugin_memory_bytes else {}))
    ext = ext if ext is not None else external.ExternalSet()
    try:
        return tests_eval.evaluate_revision(
            record,
            rows,
            {**_collect_results(files, directory), **ext.results(rows)},
            rev=rev,
            rev_dir=directory,
            run_dir=run_dir,
            project_dir=project_dir,
            provisional=provisional,
            limits=limits,
            external=ext,
        )
    except Exception as error:  # noqa: BLE001
        reason = f"The tests could not be run: {type(error).__name__}: {error}"
        return {
            "rev": rev,
            "provisional": provisional,
            "tests": [],
            "skipped": [],
            "error": reason,
            "keyups": {},
            "run": {
                "computed": {"status": "unrated", "source": None, "reason": reason, "keyup": None, "sources": []},
                "votes": [],
                "counts": {"pass": 0, "warn": 0, "fail": 0, "unrated": 0},
                "errors": {"analysers": 0, "tests": 1, "items": []},
            },
        }


def _build_table(record: dict, rev: int, rows: list[dict], tests: dict, results: dict[str, dict]) -> dict:
    """The `table.json` body. A table that cannot be built is written empty with the reason; it never sinks the revision."""
    try:
        return table.build_table(record, {"rev": rev, "keyups": rows}, tests, results=results)
    except Exception as error:  # noqa: BLE001
        reason = f"The table could not be built: {type(error).__name__}: {error}"
        return {
            "rev": rev,
            "group_by": [],
            "columns": [],
            "rows": [],
            "totals": {"cells": {}, "keyups": [], "counts": {}},
            "error": reason,
        }


def _put_verdicts(rows: list[dict], tests: dict) -> None:
    """Give each summary row its `verdict` (`{status, source, reason}`) from `tests.json`, for the lists to show."""
    for row in rows:
        found = (tests.get("keyups") or {}).get(str(row["n"]), {}).get("verdict")
        row["verdict"] = (
            {"status": found["verdict"], "source": found.get("source"), "reason": found.get("reason", "")}
            if isinstance(found, dict)
            else None
        )


def retest_run(
    run_dir: Path,
    rev: int,
    *,
    point: bool = True,
    export: bool = True,
    plugin_memory_bytes: int | None = None,
) -> dict:
    """A tests-only revision: the current revision's analyser results carried forward untouched (the files are copied
    byte for byte), the key-ups' tags, steps, inputs and superseded flags read again from `run.json`, and every test
    evaluated again. For when only an input, a redo or a project test changed."""
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    current = revs.current(run_dir)
    if current is None:
        raise ValueError("There is nothing to test yet: analyse the run first")
    source = revs.rev_dir(run_dir, current)
    summary = _read_json(source / "summary.json")
    if not isinstance(summary, dict):
        raise FileNotFoundError("The current revision has no summary to test")
    provisional = bool(summary.get("provisional"))
    upto_bytes = summary.get("upto_bytes")
    emit("tests", 0.0)
    staging = revs.Staging(run_dir, rev)
    shutil.copytree(
        source,
        staging.path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("tests.json", "meta.json", "summary.json", ".scratch"),
    )
    rows = summary.get("keyups", [])
    for row in rows:
        row.update(bind.bind_keyup(record, row["t0"], row["t1"]))
    project_dir = _project_settings(record)[1]
    ext = _pick_up_external(record, run_dir, staging, rows, source)
    tests = _evaluate_tests(
        record, rows, None, staging.path, run_dir, rev, project_dir, provisional, plugin_memory_bytes, ext
    )
    _put_verdicts(rows, tests)
    files = {
        "summary.json": {**summary, "rev": rev, "keyups": rows, "external": ext.summary()},
        "tests.json": tests,
        "table.json": _build_table(
            record, rev, rows, tests, {**_collect_results(None, staging.path), **ext.results(rows)}
        ),
    }
    emit("write", 1.0)
    revs.write_rev(run_dir, rev, files, provisional=provisional, upto_bytes=upto_bytes, staging=staging)
    export_error = None
    if export:
        try:
            write_export(run_dir, rev)
        except Exception as error:  # noqa: BLE001
            export_error = f"{type(error).__name__}: {error}"
    threshold = float((record.get("analysis") or {}).get("threshold_db") or 10.0)
    block = revs.analysis_block(run_dir, rev, provisional=provisional, upto_bytes=upto_bytes, threshold_db=threshold)
    geometry = _saved_geometry(record, current)
    if geometry is not None:
        block["revs"][-1]["geometry"] = geometry
    if point:
        revs.point_run_json(run_dir, block)
        revs.prune(run_dir)
    emit(
        "done",
        1.0,
        rev=rev,
        keyups=len(rows),
        errors=summary.get("errors", 0),
        analysis=block,
        export_error=export_error,
        computed=tests["run"]["computed"],
        tests_only=True,
    )
    return block


# analyser file -> the revision folder it fills
_FOLDERS = {
    "audio": "clips",
    "spectra": "spectra",
    "fm": "fm",
    "fsk4": "fsk4",
    "dmr": "dmr",
    "m17": "m17",
    "p25": "p25",
    "nxdn": "nxdn",
    "dpmr": "dpmr",
    "ysf": "ysf",
    **{name: name for name in (*ANALOG_MODES, *LORA_MODES, *TEXT_MODES, "dtmf")},
}
# analysers whose whole result goes to `<folder>/k{n:02d}.json`
_OFFLOAD = {
    "audio": "audio",
    "spectra": "spectra",
    "fm": "fm",
    "fsk4": "fsk4",
    "dmr": "dmr",
    "m17": "m17",
    "p25": "p25",
    "nxdn": "nxdn",
    "dpmr": "dpmr",
    "ysf": "ysf",
    **{name: name for name in (*ANALOG_MODES, *LORA_MODES, *TEXT_MODES, "dtmf")},
}


def _carry_folder(source: Path | None, staging: Path, folder: str) -> None:
    """Carry full results and their audio and per-transmission files together."""
    if source is not None and (directory := inside(source, Path(folder))).is_dir():
        shutil.copytree(directory, staging / folder, dirs_exist_ok=True)


def _offload_series(result: dict, staging: revs.Staging, n: int, folder: str = "spectra") -> dict:
    """Write a key-up's full result (a spectra result is ~285 KB, an fsk4 result holds its density) to
    `<folder>/k{n:02d}.json` and keep only a light copy in the shared file: `series_file` instead of `series`, and no
    `density`, `table`, mesh `packets` or `voice_map`. `GET .../keyups/{n}` puts the whole result back."""
    if result.get("status") != "ok":
        return result
    (staging.path / folder).mkdir(exist_ok=True)
    name = f"{folder}/k{n:02d}.json"
    (staging.path / name).write_text(json.dumps(result), encoding="utf-8")
    light = {
        key: value
        for key, value in result.items()
        if key not in ("density", "table", "packets", "voice_map", "ysf_overs")
    }
    if folder in ("fsk4", "dmr", "m17"):
        light["units"] = {}  # the whole result has them; this keeps the light copy under 2.5 KB
    return {**light, "series": [], "series_file": name}


def _custom_names(project_dir: Path | None) -> list[str]:
    """The project's own analysers: `analysers/<name>.py` in its folder, minus built-in names."""
    if project_dir is None or not (project_dir / "analysers").is_dir():
        return []
    return [item.name for item in discover_analysers(project_dir) if item.name not in ANALYSERS]


def _carry_plugin(source: Path | None, staging: Path, name: str) -> dict | None:
    """Bring a plug-in's results from the pinned revision into staging. Return its summary row."""
    summary = _load_previous(source, "summary") or {}
    row = summary.get("plugins", {}).get(name)
    if source is None or not isinstance(row, dict) or not (source / "plugins" / f"{name}.json").is_file():
        return None
    (staging / "plugins").mkdir(exist_ok=True)
    shutil.copyfile(source / "plugins" / f"{name}.json", staging / "plugins" / f"{name}.json")
    if (source / "plugins" / name).is_dir():
        shutil.copytree(source / "plugins" / name, staging / "plugins" / name, dirs_exist_ok=True)
    log = source / "logs" / f"{name}.log"
    if log.is_file():
        (staging / "logs").mkdir(exist_ok=True)
        shutil.copyfile(log, staging / "logs" / f"{name}.log")
    return row


def _plugin_keyup(keyup, det, by_name: dict, marks: list[dict], bound: dict | None = None) -> dict:
    n = str(keyup.n)
    bound = bound or {}
    return {
        "n": keyup.n,
        "t0": round(keyup.t0, 3),
        "t1": round(keyup.t1, 3),
        "length_s": round(keyup.length_s, 3),
        "after_gap": keyup.after_gap,
        "near_gap": keyup.near_gap,
        "tags": bound.get("tags", {}),
        "step": bound.get("step"),
        "marker": bound["marker"] if "marker" in bound else nearest_marker(marks, keyup.t0),
        "input": bound.get("input", {}),
        "values": {
            name: found[n]["values"]
            for name, found in by_name.items()
            if isinstance(found.get(n), dict) and found[n].get("status") == "ok"
        },
        "segment": list(det.segments[keyup.segment]),
        "nwin_seg": det.window_count(keyup.segment),
        "w0": keyup.w0,
        "w1": keyup.w1,
    }


def _choice_plugin(project_dir, custom, settings, name):
    entry = settings.get(name)
    if project_dir is None or name not in custom or isinstance(entry, dict) and entry.get("enabled") is False:
        return None
    try:
        block = plugins.read_block(project_dir, name, entry if isinstance(entry, dict) else None)
    except (plugins.PluginError, OSError):
        return None
    return block if block.scope == "keyup" else None


def _invoke_plugin(
    block,
    det,
    by_name,
    marks,
    rows_by_n,
    keyups,
    record,
    run_dir,
    iq,
    staging,
    project_dir,
    profiles,
    limits,
    capture=None,
):
    settings = snapshot_analyser_settings(record)
    bandwidth = _options(settings, "levels").get("bandwidth_hz")
    # Use the same run-wide bandwidth as a full plug-in invocation.
    tagged = next((w for w in (bind.bandwidth_hz(row.get("tags", {})) for row in keyups) if w), None)
    bandwidth = tagged or bandwidth
    ctx_base = {
        "sample_rate": det.sample_rate,
        "offset_hz": det.offset_hz,
        "channel_hz": record.get("frequency_hz"),
        "bandwidth_hz": float(bandwidth) if isinstance(bandwidth, int | float) else 12_500.0,
        "run_dir": str(run_dir),
        "project_dir": str(project_dir),
    }
    return plugins.run_plugin(
        block,
        run_dir,
        staging.path,
        [_plugin_keyup(k, det, by_name, marks, rows_by_n.get(k.n)) for k in det.keyups]
        if block.scope == "keyup"
        else [],
        ctx_base,
        block.timeout_s,
        limits,
        iq_path=iq,
        total_samples=det.total_samples,
        capture=capture,
        context={"rev": staging.rev, "profiles": list(profiles)},
        progress=lambda frac: emit("plugins", 0.999, name=block.name, plugin_frac=round(frac, 2)),
        project_dir=project_dir,
    )


def _run_plugins(
    source,
    det,
    files,
    keyups,
    record,
    run_dir,
    iq,
    staging,
    project_dir,
    custom,
    only,
    profiles,
    limits,
    rows,
    provisional=False,
) -> int:
    """Run the project's own analysers (or carry the old results over) and fill `rows`, the summary's `plugins`.
    Returns how many of their results are not ok."""
    if not custom or project_dir is None:
        return 0
    settings = snapshot_analyser_settings(record)
    by_name = {name: files.get(f"{name}.json", {}).get("keyups", {}) for name in (*PER_KEYUP,)}
    marks = [m for m in record.get("marks", []) if isinstance(m, dict) and m.get("label")]
    marks = [m for m in marks if isinstance(m.get("t"), int | float)]
    errors = 0
    rows_by_n = {row["n"]: row for row in keyups}
    wanted = [name for name in custom if settings.get(name, {}).get("enabled", True)]
    for index, name in enumerate(wanted):
        if (only is not None and only != name) or provisional:
            # A mid-run (provisional) revision does not run the project's analysers (they would compete with the
            # recorder); it carries the last results over, if any.
            row = _carry_plugin(source, staging.path, name)
            if row is not None:
                rows[name] = {**row, "stale": None}
            continue
        emit("plugins", 0.999, name=name, done=index, of=len(wanted))
        try:
            block = plugins.read_block(project_dir, name, settings.get(name, {}))
        except plugins.PluginError as error:
            rows[name] = {"status": "error", "version": None, "error": str(error), "stale": None}
            errors += 1
            continue
        capture = None
        if block.scope == "capture":
            detector = files.get("detector.json", {})
            capture = {
                "keyups": [_plugin_keyup(k, det, by_name, marks, rows_by_n.get(k.n)) for k in det.keyups],
                "iq_path": str(iq),
                "total_samples": det.total_samples,
                "values": detector.get("values", {}),
            }
        before = frozenset(plugins._descendants())
        try:
            run = _invoke_plugin(
                block,
                det,
                by_name,
                marks,
                rows_by_n,
                keyups,
                record,
                run_dir,
                iq,
                staging,
                project_dir,
                profiles,
                limits,
                capture,
            )
            rows[name] = plugins.write_results(staging.path, block, run)
            errors += sum(result["status"] != "ok" for result in run["results"].values())
            if not run["results"] and run["status"] != "ok":
                errors += 1
        except Exception as error:  # noqa: BLE001 - one analyser must never sink the built-ins' results
            reason = f"The analyser could not be run: {type(error).__name__}"
            rows[name] = {"status": "error", "version": block.version, "error": reason, "stale": None}
            errors += 1
            plugins.kill_descendants(before)
    return errors


def _decoder_setting(text: str | None) -> dict | None:
    """The `--dmr-decoder` JSON as a setting. An unreadable one is ignored: the decoder is the owner's addition and
    must never stop an analysis."""
    try:
        found = json.loads(text) if text else None
    except ValueError:
        return None
    return _one_setting(found)


def _one_setting(found) -> dict | None:
    return found if isinstance(found, dict) and isinstance(found.get("argv"), list) else None


def _decoder_settings(text: str | None) -> dict:
    """The `--decoders` JSON (`{mode: setting}`, the config's `decoders` block) as settings. Unreadable ones are
    ignored, as with `--dmr-decoder`."""
    try:
        found = json.loads(text) if text else {}
    except ValueError:
        return {}
    if not isinstance(found, dict):
        return {}
    return {mode: setting for mode, setting in found.items() if _one_setting(setting) is not None}


def main(argv: list[str] | None = None) -> int:
    with contextlib.suppress(OSError):
        os.nice(10)  # a mid-run analysis must not take CPU from the recorder
    parser = argparse.ArgumentParser(prog="workbench.analysis.worker")
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--rev", type=int, required=True)
    parser.add_argument("--only", metavar="NAME", help="re-run one analyser (a built-in or one of the project's own)")
    parser.add_argument(
        "--plugin-memory-bytes", type=int, help="address-space limit for each of the project's own analysers"
    )
    parser.add_argument(
        "--dmr-decoder",
        metavar="JSON",
        help="the config's decoders.dmr setting ({argv, timeout_s}), read once by the server that starts the worker",
    )
    parser.add_argument(
        "--decoders",
        metavar="JSON",
        help="the config's decoders block ({mode: {argv, timeout_s}}), read once by the server that starts the worker",
    )
    parser.add_argument("--mesh-keys", metavar="JSON", help="Config key names and environment variable names")
    parser.add_argument(
        "--profile",
        action="append",
        help="decode profile name@version (default: the run's project, else bk4819-2fsk@1)",
    )
    parser.add_argument(
        "--project-dir", type=Path, help="a project folder searched first for decode profiles (default: the run's)"
    )
    parser.add_argument("--data-dir", type=Path, help="the data folder whose decode-profiles/ is searched next")
    parser.add_argument("--no-export", action="store_true", help="leave the export/ folder alone")
    parser.add_argument(
        "--tests-only",
        action="store_true",
        help="carry the current revision's analyser results forward and only re-run the tests",
    )
    parser.add_argument("--upto-bytes", type=int)
    parser.add_argument("--threshold-db", type=float)
    parser.add_argument("--keyup-edit", metavar="JSON", help=argparse.SUPPRESS)
    parser.add_argument(
        "--no-point", action="store_true", help="write the revision but leave run.json to the caller (the server)"
    )
    args = parser.parse_args(argv)
    try:
        edit = EDIT_JOB.validate_json(args.keyup_edit) if args.keyup_edit is not None else None
        if edit is not None and (not args.no_point or args.tests_only or args.only or args.upto_bytes is not None):
            parser.error("A key-up edit needs --no-point and a finished analysis.")
        if isinstance(edit, KeyupChoiceJob):
            analyse_keyups(
                args.run_dir.resolve(),
                args.rev,
                edit=edit,
                data_dir=args.data_dir,
                point=False,
                export=False,
                plugin_memory_bytes=args.plugin_memory_bytes,
                voice_decoders=_decoder_settings(args.decoders),
                mesh_key_block=json.loads(args.mesh_keys) if args.mesh_keys else {},
            )
            return 0
        if args.tests_only:
            retest_run(
                args.run_dir.resolve(),
                args.rev,
                point=not args.no_point,
                export=not args.no_export,
                plugin_memory_bytes=args.plugin_memory_bytes,
            )
            return 0
        analyse_run(
            args.run_dir.resolve(),
            args.rev,
            only=args.only,
            upto_bytes=args.upto_bytes,
            threshold_db=args.threshold_db,
            point=not args.no_point,
            profiles=tuple(args.profile) if args.profile else None,
            project_dir=args.project_dir,
            data_dir=args.data_dir,
            export=not args.no_export and edit is None,
            plugin_memory_bytes=args.plugin_memory_bytes,
            dmr_decoder=_decoder_setting(args.dmr_decoder),
            voice_decoders=_decoder_settings(args.decoders),
            mesh_key_block=json.loads(args.mesh_keys) if args.mesh_keys else {},
            edits=edit.edits if edit is not None else None,
            base_rev=edit.base_rev if edit is not None else None,
        )
    except EditError as error:
        if args.keyup_edit is not None:
            emit("edit-error", 1.0, error=str(error))
        else:
            print(f"Analysis failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001
        print(f"Analysis failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
