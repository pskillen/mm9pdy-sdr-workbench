"""Analysis worker: `python -I -m workbench.analysis.worker <run_dir> --rev N [--only NAME] [--upto-bytes B]`.

Prints one JSON progress object per line (`{"phase", "frac"}`), then a last `{"phase": "done", ...}` line. Writes
`analysis/rev-N/{detector,levels,spectra,audio,fsk2,fsk4,dmr,m17,fm,p25,nxdn,am,ssb,lora,meshtastic,meshcore,tests,table,summary}.json` and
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

from workbench.analysis import (
    analog_options,
    bind,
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
    LORA_MODES,
    MESH_MODES,
    MODES,
    RRC_EYE_ANALYSERS,
    am,
    audio,
    detector,
    dmr,
    fm,
    fsk2,
    fsk4,
    legacy_explicit_modes,
    levels,
    lora,
    m17,
    meshcore,
    meshtastic,
    mode_intent,
    nxdn,
    p25,
    snapshot_analyser_settings,
    spectra,
    ssb,
)
from workbench.analysis.result import make_result
from workbench.analysis.stream import detect
from workbench.profiles import ProfileError, resolve_profile
from workbench.project.loader import discover_analysers
from workbench.store.export import nearest_marker, write_export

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
    *ANALOG_MODES,
    *LORA_MODES,
)
GATED = (
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    *ANALOG_MODES,
    *LORA_MODES,
)  # analysers whose gate can turn a key-up away: their file lists those under `skipped`
ANALYSERS = ("detector", *PER_KEYUP)
_AUDIO_BASED = ("spectra", "audio", "fsk2", "fsk4", "dmr", "m17", "fm", "p25", "nxdn", *ANALOG_MODES)
MODULES = {
    "detector": detector,
    "levels": levels,
    "spectra": spectra,
    "audio": audio,
    "fsk2": fsk2,
    "fsk4": fsk4,
    "dmr": dmr,
    "m17": m17,
    "fm": fm,
    "p25": p25,
    "nxdn": nxdn,
    "am": am,
    "ssb": ssb,
    "lora": lora,
    "meshcore": meshcore,
    "meshtastic": meshtastic,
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
_DETECT_SHARE = 0.6  # the rest of the progress bar belongs to the per-key-up analysers


def emit(phase: str, frac: float, **extra) -> None:
    print(json.dumps({"phase": phase, "frac": round(frac, 3), **extra}), flush=True)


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


def _load_previous(run_dir: Path, name: str):
    rev = revs.current(run_dir)
    if rev is None:
        return None
    path = revs.rev_dir(run_dir, rev) / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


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
)


def _eye_summary(result: dict | None) -> dict | None:
    """Project an analyser result onto the summary row's existing `eye` fields."""
    if not result or result.get("status") != "ok":
        return None
    values = result["values"]
    return {key: values.get(key) for key in EYE_VALUES}


def _preferred_eye(by_name: dict, n: str) -> dict | None:
    """Use a sync-confirmed mode for the list and Compare. M17 takes precedence as in the historical Decode cell."""
    for mode in ("m17", "dmr"):
        eye = _eye_summary(by_name[mode].get(n))
        if eye and eye[f"{mode}_sync_found"] is True:
            return eye
    return _eye_summary(by_name["fsk4"].get(n))


def _preferred_decode(by_name: dict, n: str) -> dict | None:
    """Choose a compact, revision-local description without changing the legacy projections."""
    decode = _decode_summary(by_name["fsk2"].get(n))
    if decode and decode.get("sync_found") is True:
        return {"mode": "fsk2", "values": decode}
    fields = {
        "m17": ("m17_sync_found", "m17_src", "m17_dst", "m17_lsf_crc_ok"),
        "dmr": ("dmr_sync_found", "dmr_call", "dmr_src", "dmr_dst", "dmr_colour_code", "dmr_lc_ok"),
        "nxdn": ("nxdn_rate", "nxdn_ran", "nxdn_call", "nxdn_src", "nxdn_dst"),
        "p25": ("p25_nac", "p25_call", "p25_src", "p25_dst", "p25_tgid", "p25_lc_ok"),
        "meshtastic": ("meshtastic_from", "meshtastic_to", "meshtastic_port"),
        "meshcore": ("meshcore_payload", "meshcore_advert_name"),
        "lora": ("lora_sf", "lora_bw_hz", "lora_crc_ok", "lora_frames"),
        "ssb": ("sideband",),
        "fm": ("tone_share",),
    }

    def result(mode):
        item = by_name[mode].get(n)
        return item.get("values", {}) if item and item.get("status") == "ok" else None

    def compact(mode, values):
        return {"mode": mode, "values": {key: values[key] for key in fields.get(mode, ()) if key in values}}

    for mode in ("m17", "dmr", "nxdn", "p25", *MESH_MODES, "lora"):
        values = result(mode)
        if values is None or values.get("sync") is False:
            continue
        synced = values.get("sync") is True or (
            values.get(f"{mode}_sync_found") is True if mode in ("m17", "dmr") else values.get(f"{mode}_frames", 0) > 0
        )
        if synced:
            return compact(mode, values)
    for mode in ("fm", "am", "ssb"):
        values = result(mode)
        if values is not None:
            return compact(mode, values)
    for mode in ("m17", "dmr", "nxdn", "p25", *MESH_MODES, "lora"):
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
) -> dict[str, dict | fsk4.Skipped]:
    """Run the chosen per-key-up analysers on one key-up. An analyser that raises gets an error result.
    `voice_decoders` is the config's `decoders` block: `{mode: setting}`, each mode's own voice decoder."""
    voice_decoders = voice_decoders or {}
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
        loaded = keyup_audio.load(det, keyup, iq)
    except Exception as error:  # noqa: BLE001
        return made | {name: _failure(MODULES[name], error) for name in wanted}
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
            options.update(expect=name in expect, n=keyup.n, voice_dir=staging.path / name)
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
            ),
        )
    if "fm" in wanted:
        attempt(
            "fm",
            lambda: fm.run(
                loaded,
                near_gap=keyup.near_gap,
                expect="fm" in expect,
                synced_modes=fm.confirmed_sync_modes(made),
                **(more_options or {}).get("fm", {}),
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
                **(more_options or {}).get(name, {}),
            )
    return made


def analyse_run(
    run_dir: Path,
    rev: int,
    *,
    only: str | None = None,
    upto_bytes: int | None = None,
    threshold_db: float = 10.0,
    point: bool = True,
    profiles: tuple[str, ...] | None = None,
    project_dir: Path | None = None,
    data_dir: Path | None = None,
    export: bool = True,
    plugin_memory_bytes: int | None = None,
    dmr_decoder: dict | None = None,
    voice_decoders: dict | None = None,
    mesh_key_block: dict | None = None,
) -> dict:
    """`voice_decoders` is the config's `decoders` block (`{mode: setting}`); `dmr_decoder` sets its `dmr` alone."""
    voice_decoders = {**(voice_decoders or {}), **({"dmr": dmr_decoder} if dmr_decoder else {})}
    owner_keys, key_notes = mesh_keys.load(mesh_key_block or {})
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    project_profiles, project_folder, levels_options = _project_settings(record)
    settings = snapshot_analyser_settings(record)
    intents = {name: mode_intent(settings.get(name), named=name == only) for name in MODES}
    off = {name for name, intent in intents.items() if intent == "off"}
    if only in off:
        raise ValueError(f"The {only} analyser is off for this run.")
    expect = {name for name, intent in intents.items() if intent == "expect"}
    lora_options = _options(settings, "lora")
    more_options = {
        "fm": _fm_options(settings),
        "lora": lora.scan_options(
            sf=lora_options.get("sf"),
            bw_hz=lora_options.get("bw_hz"),
            bandwidth_hint=levels_options.get("bandwidth_hz"),
        ),
    }
    for name in MESH_MODES:
        more_options[name] = {"decrypt": _options(settings, name).get("decrypt", "public")}
    hashtags = _options(settings, "meshcore").get("hashtags", [])
    more_options["meshcore"]["hashtags"] = [*(mesh_key_block or {}).get("meshcore_hashtags", []), *hashtags]
    for name in ANALOG_MODES:
        more_options[name] = analog_options.normalize(name, _options(settings, name))
    profiles = tuple(profiles) if profiles else project_profiles
    project_dir = project_dir if project_dir is not None else project_folder
    rate = int(record["dongle"]["sample_rate"])
    offset_hz = float(record["dongle"].get("offset_hz") or 0.0)
    try:
        gaps = json.loads((run_dir / "rec.json").read_text(encoding="utf-8")).get("gaps", [])
    except (OSError, ValueError):
        gaps = []
    iq = run_dir / "iq.u8"
    provisional = upto_bytes is not None
    custom = _custom_names(project_dir)
    if only is not None and only not in ANALYSERS and only not in custom:
        known = ", ".join([*ANALYSERS, *custom])
        raise ValueError(f"There is no analyser called {only!r} (the choices are {known})")
    run_names = ANALYSERS if only is None else tuple(dict.fromkeys(("detector", only)))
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
            upto_bytes=upto_bytes,
            gaps=gaps,
            progress=lambda frac: emit("detect", _DETECT_SHARE * frac),
        )
    except Exception as error:  # noqa: BLE001
        files["detector.json"] = _failure(detector, error)
        errors += 1
        det = None
    if det is not None:
        files["detector.json"] = detector.run(det)
        chosen = [name for name in PER_KEYUP if name in run_names and name not in off]
        results: dict[str, dict[str, dict]] = {name: {} for name in chosen}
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
            made = _measure_keyup(
                det,
                keyup,
                iq,
                chosen,
                staging,
                profile_list,
                profile_error,
                step,
                options,
                expect,
                voice_decoders,
                more_options,
                owner_keys,
                key_notes,
            )
            for name, result in made.items():
                if isinstance(result, fsk4.Skipped):
                    skipped[name][str(keyup.n)] = result.reason
                    continue
                if name in _OFFLOAD:
                    result = _offload_series(result, staging, keyup.n, _OFFLOAD[name])
                results[name][str(keyup.n)] = result
                errors += result["status"] != "ok"
        for name in chosen:
            files[f"{name}.json"] = {"keyups": results[name]}
            if name in GATED:
                files[f"{name}.json"]["skipped"] = skipped[name]
            if name in ANALOG_MODES and name in expect:
                files[f"{name}.json"]["expect"] = True
        for name in PER_KEYUP:
            if name in chosen or name in off:
                continue
            kept = _load_previous(run_dir, name)
            # Carry the old results over only when the key-ups are numbered the same way.
            if kept is not None and len(kept.get("keyups", {})) + len(kept.get("skipped", {})) == len(det.keyups):
                files[f"{name}.json"] = kept
                carried.add(name)
                if name in _FOLDERS:
                    _carry_folder(run_dir, staging.path, _FOLDERS[name])
        # A pre-split revision stores DMR frames alongside its fsk4 result. Once a revision has a
        # dmr.json, that analyser owns dmr/ and its carry-forward follows its own result file.
        if (
            "fsk4.json" in files
            and "fsk4" not in chosen
            and "dmr" not in chosen
            and "dmr" not in off
            and _load_previous(run_dir, "dmr") is None
        ):
            _carry_folder(run_dir, staging.path, "dmr")
        by_name = {name: files.get(f"{name}.json", {}).get("keyups", {}) for name in PER_KEYUP}
        for keyup in det.keyups:
            n = str(keyup.n)
            values = by_name["levels"].get(n, {}).get("values", {})
            keyups.append(
                {
                    "n": keyup.n,
                    "t0": round(keyup.t0, 3),
                    "t1": round(keyup.t1, 3),
                    "length_s": round(keyup.length_s, 3),
                    "after_gap": keyup.after_gap,
                    "near_gap": keyup.near_gap,
                    "values": {name: values.get(name) for name in SUMMARY_VALUES},
                    "decode": _decode_summary(by_name["fsk2"].get(n)),
                    "decode_mode": _preferred_decode(by_name, n),
                    "eye": _preferred_eye(by_name, n),
                    **bound[keyup.n],
                }
            )
        errors += _run_plugins(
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
            rev,
            plugins.Limits(**({"memory_bytes": plugin_memory_bytes} if plugin_memory_bytes else {})),
            plugin_rows,
            provisional=provisional,
        )
    computed = None
    ext = external.ExternalSet()
    if det is not None:
        previous = revs.current(run_dir)
        ext = _pick_up_external(
            record, run_dir, staging, keyups, None if previous is None else revs.rev_dir(run_dir, previous)
        )
        tests = _evaluate_tests(
            record, keyups, files, staging.path, run_dir, rev, project_dir, provisional, plugin_memory_bytes, ext
        )
        files["tests.json"] = tests
        _put_verdicts(keyups, tests)
        results = {**_collect_results(files, staging.path), **ext.results(keyups)}
        files["table.json"] = _build_table(record, rev, keyups, tests, results)
        computed = tests["run"]["computed"]
    files["summary.json"] = {
        "rev": rev,
        "provisional": provisional,
        "upto_bytes": upto_bytes,
        "keyups": keyups,
        "errors": errors,
        "plugins": plugin_rows,
        "external": ext.summary(),
        "skip_visibility": _skip_visibility(files, settings, carried, _load_previous(run_dir, "summary")),
    }
    emit("write", 1.0)
    revs.write_rev(run_dir, rev, files, provisional=provisional, upto_bytes=upto_bytes, staging=staging)
    export_error = None
    if export:
        try:
            write_export(run_dir, rev)
        except Exception as error:  # noqa: BLE001 - the revision is complete; a failed export must not undo it
            export_error = f"{type(error).__name__}: {error}"
    block = revs.analysis_block(run_dir, rev, provisional=provisional, upto_bytes=upto_bytes, threshold_db=threshold_db)
    if point:
        revs.point_run_json(run_dir, block)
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
    )
    return block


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
    "fsk4": "fsk4",
    "dmr": "dmr",
    "m17": "m17",
    "p25": "p25",
    "nxdn": "nxdn",
    **{name: name for name in (*ANALOG_MODES, *LORA_MODES)},
}
# analysers whose whole result goes to `<folder>/k{n:02d}.json`
_OFFLOAD = {
    "spectra": "spectra",
    "fsk4": "fsk4",
    "dmr": "dmr",
    "m17": "m17",
    "p25": "p25",
    "nxdn": "nxdn",
    **{name: name for name in (*ANALOG_MODES, *LORA_MODES)},
}


def _carry_folder(run_dir: Path, staging: Path, folder: str) -> None:
    rev = revs.current(run_dir)
    source = None if rev is None else revs.rev_dir(run_dir, rev) / folder
    if source is not None and source.is_dir():
        shutil.copytree(source, staging / folder, dirs_exist_ok=True)


def _offload_series(result: dict, staging: revs.Staging, n: int, folder: str = "spectra") -> dict:
    """Write a key-up's full result (a spectra result is ~285 KB, an fsk4 result holds its density) to
    `<folder>/k{n:02d}.json` and keep only a light copy in the shared file: `series_file` instead of `series`, and no
    `density`, `table` or mesh `packets`, so memory and the shared file stay flat as key-ups pile up. `GET .../keyups/{n}` puts the
    whole result back."""
    if result.get("status") != "ok":
        return result
    (staging.path / folder).mkdir(exist_ok=True)
    name = f"{folder}/k{n:02d}.json"
    (staging.path / name).write_text(json.dumps(result), encoding="utf-8")
    light = {key: value for key, value in result.items() if key not in ("density", "table", "packets")}
    if folder in ("fsk4", "dmr", "m17"):
        light["units"] = {}  # the whole result has them; this keeps the light copy under 2.5 KB
    return {**light, "series": [], "series_file": name}


def _custom_names(project_dir: Path | None) -> list[str]:
    """The project's own analysers: `analysers/<name>.py` in its folder, minus built-in names."""
    if project_dir is None or not (project_dir / "analysers").is_dir():
        return []
    return [item.name for item in discover_analysers(project_dir) if item.name not in ANALYSERS]


def _carry_plugin(run_dir: Path, staging: Path, name: str) -> dict | None:
    """Bring a plug-in's results from the current revision into the one being built. Returns its summary row."""
    rev = revs.current(run_dir)
    if rev is None:
        return None
    source = revs.rev_dir(run_dir, rev)
    try:
        row = json.loads((source / "summary.json").read_text(encoding="utf-8")).get("plugins", {}).get(name)
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or not (source / "plugins" / f"{name}.json").is_file():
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
        "nwin_seg": len(det.power[keyup.segment]),
        "w0": keyup.w0,
        "w1": keyup.w1,
    }


def _run_plugins(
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
    rev,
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
            row = _carry_plugin(run_dir, staging.path, name)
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
        bandwidth = (settings.get("levels", {}).get("options") or {}).get("bandwidth_hz")
        # The run's `bandwidth` tag (the first key-up's) wins; each key-up still carries its own in `tags`.
        tagged = next((w for w in (bind.bandwidth_hz(r["tags"]) for r in keyups) if w), None)
        bandwidth = tagged or bandwidth
        ctx_base = {
            "sample_rate": det.sample_rate,
            "offset_hz": det.offset_hz,
            "channel_hz": record.get("frequency_hz"),
            "bandwidth_hz": float(bandwidth) if isinstance(bandwidth, int | float) else 12_500.0,
            "run_dir": str(run_dir),
            "project_dir": str(project_dir),
        }
        before = frozenset(plugins._descendants())
        try:
            run = plugins.run_plugin(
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
                context={"rev": rev, "profiles": list(profiles)},
                progress=lambda frac, name=name: emit("plugins", 0.999, name=name, plugin_frac=round(frac, 2)),
                project_dir=project_dir,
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
    parser.add_argument("--threshold-db", type=float, default=10.0)
    parser.add_argument(
        "--no-point", action="store_true", help="write the revision but leave run.json to the caller (the server)"
    )
    args = parser.parse_args(argv)
    try:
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
            export=not args.no_export,
            plugin_memory_bytes=args.plugin_memory_bytes,
            dmr_decoder=_decoder_setting(args.dmr_decoder),
            voice_decoders=_decoder_settings(args.decoders),
            mesh_key_block=json.loads(args.mesh_keys) if args.mesh_keys else {},
        )
    except Exception as error:  # noqa: BLE001
        print(f"Analysis failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
