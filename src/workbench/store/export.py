"""The run's `export/` folder: results an agent can read from disk without a browser.

`write_export(run_dir, rev)` rewrites `results.json`, `keyups.csv`, `power_snr.csv` and `table.csv` from one analysis
revision.
Each file is replaced atomically; `results.json` goes last and names the revision, so a reader that sees a new
`results.json` sees the CSVs of the same revision or newer. See docs/reference/export.md.
"""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from workbench.analysis import revs
from workbench.analysis.builtins import (
    ANALOG_MODES,
    LORA_MODES,
    MESH_MODES,
    TEXT_MODES,
    dtmf,
    meshcore,
    meshtastic,
    text5rm,
    textk5,
)
from workbench.analysis.verdicts import run_verdict_view
from workbench.store.paths import PathError, inside

EXPORT_NAMES = ("results.json", "keyups.csv", "power_snr.csv", "table.csv")
DOWNLOADS = (*EXPORT_NAMES, "iq.u8", "run.json")
KEYUP_COLUMNS = (
    "n",
    "t0_s",
    "length_s",
    "marker",
    "level_db",
    "snr_db",
    "offset_hz",
    "peak_dev_hz",
    "rms_dev_audio_hz",
    "silent",
    "clip_frac",
    "fsk_crc_ok",
    "fsk_text",
    "verdict",
    "verdict_reason",
)
# Appended (before any tag columns) only when some key-up has an fsk4 result: (column, fsk4 value).
FSK4_COLUMNS = (
    ("fsk4_mode", "mode"),
    ("fsk4_outer_hz", "outer_hz"),
    ("fsk4_inner_hz", "inner_hz"),
    ("fsk4_ratio", "ratio"),
    ("fsk4_eye_open", "eye_open"),
    ("fsk4_eye_snr_db", "eye_snr_db"),
    ("fsk4_m17_src", "m17_src"),
    ("fsk4_m17_dst", "m17_dst"),
    ("fsk4_ber_est", "ber_est"),
    ("fsk4_ber_frames", "ber_frames"),
    ("fsk4_dmr_sync", "dmr_sync"),
    ("fsk4_dmr_colour_code", "dmr_colour_code"),
    ("fsk4_dmr_call", "dmr_call"),
    ("fsk4_dmr_src", "dmr_src"),
    ("fsk4_dmr_dst", "dmr_dst"),
    ("fsk4_dmr_bursts", "dmr_bursts"),
    ("fsk4_dmr_bursts_expected", "dmr_bursts_expected"),
    ("fsk4_dmr_superframes", "dmr_superframes"),
    ("fsk4_dmr_terminators", "dmr_terminators"),
    ("fsk4_dmr_lc_ok", "dmr_lc_ok"),
    ("fsk4_matched_view", "matched_view"),
    ("fsk4_preamble_raw_peak_hz", "preamble_raw_peak_hz"),
    ("fsk4_preamble_raw_rms_hz", "preamble_raw_rms_hz"),
    ("fsk4_preamble_matched_hz", "preamble_matched_hz"),
    (
        "fsk4_decisions_reliable",
        "decisions_reliable",
    ),  # false: H(f), the fitted levels and the ratio are not measurements
    (
        "fsk4_voice_decoded",
        "voice_decoded",
    ),  # the decoded voice (M17, or DMR via the owner's decoder): blank when neither ran
    ("fsk4_voice_rms_dbfs", "voice_rms_dbfs"),
    ("fsk4_voice_low_share", "voice_low_share"),
    ("fsk4_c2_energy_median", "c2_energy_median"),
    ("fsk4_c2_lsp1_min_share", "c2_lsp1_min_share"),
    ("fsk4_voice_active_share", "voice_active_share"),
    ("fsk4_voice_silent", "voice_silent"),
    ("fsk4_voice_quiet", "voice_quiet"),
    ("fsk4_voice_bass_heavy", "voice_bass_heavy"),
    # The 2400 Bd eye through the standard dPMR and NXDN48 receive filter. Added after the original group, so the
    # columns before them keep their places and their meaning (the plain RRC view at 2400 Bd).
    ("fsk4_shaped_outer_hz", "shaped_outer_hz"),
    ("fsk4_shaped_inner_hz", "shaped_inner_hz"),
    ("fsk4_shaped_ratio", "shaped_ratio"),
    ("fsk4_shaped_eye_open", "shaped_eye_open"),
    ("fsk4_shaped_eye_snr_db", "shaped_eye_snr_db"),
    ("fsk4_pulse_fit", "pulse_fit"),
    ("fsk4_shaped_decisions_reliable", "shaped_decisions_reliable"),
)
_MODE_EYE_VALUES = ("mode", "outer_hz", "inner_hz", "ratio", "eye_open", "eye_snr_db")
_MODE_QUALITY_VALUES = (
    "ber_est",
    "ber_frames",
    "matched_view",
    "preamble_raw_peak_hz",
    "preamble_raw_rms_hz",
    "preamble_matched_hz",
    "decisions_reliable",
    "voice_decoded",
    "voice_rms_dbfs",
    "voice_low_share",
    "voice_active_share",
    "voice_silent",
    "voice_quiet",
    "voice_bass_heavy",
)
_FRAMED_EYE = ("outer_hz", "inner_hz", "ratio", "eye_open", "eye_snr_db", "decisions_reliable")
_MODE_COLUMN_VALUES = {
    "dmr": (
        *_MODE_EYE_VALUES,
        "dmr_sync_found",
        "dmr_sync",
        "dmr_colour_code",
        "dmr_call",
        "dmr_src",
        "dmr_dst",
        "dmr_bursts",
        "dmr_bursts_expected",
        "dmr_superframes",
        "dmr_terminators",
        "dmr_lc_ok",
        *_MODE_QUALITY_VALUES,
    ),
    "lora": (
        "sync",
        "lora_sf",
        "lora_bw_hz",
        "lora_cr",
        "lora_sync_word",
        "lora_preamble_symbols",
        "lora_cfo_hz",
        "lora_drift_ppm",
        "lora_snr_db",
        "lora_ldro",
        "lora_header_ok",
        "lora_crc_ok",
        "lora_length",
        "lora_time_on_air_ms",
        "lora_frames",
        "lora_frames_crc_ok",
        "lora_frames_crc_failed",
        "lora_payload_hex",
    ),
    "dtmf": tuple(dtmf.VALUES),
    "text5rm": tuple(text5rm.VALUES),
    "textk5": tuple(textk5.VALUES),
    "meshtastic": tuple(meshtastic.VALUES),
    "meshcore": tuple(meshcore.VALUES),
    "m17": (
        *_MODE_EYE_VALUES,
        "m17_sync_found",
        "m17_src",
        "m17_dst",
        "m17_lsf_crc_ok",
        *_MODE_QUALITY_VALUES,
        "ber_timing",
        "c2_energy_median",
        "c2_lsp1_min_share",
    ),
    "p25": _FRAMED_EYE,
    # Every NXDN figure is read through the standard receive filter but the `plain_rrc` ones, a comparison only.
    "nxdn": (
        "nxdn_rate",
        *_FRAMED_EYE,
        "nxdn_frames",
        "nxdn_frames_expected",
        "nxdn_frame_share",
        "nxdn_start_known",
        "nxdn_end_known",
        "nxdn_standard_read",
        "nxdn_shaping",
        "ber_est",
        "ber_errors",
        "ber_bits",
        "plain_rrc_eye_open",
        "plain_rrc_eye_snr_db",
        "plain_rrc_frames",
        "plain_rrc_sacch_ok",
        "plain_rrc_ber_est",
        "plain_rrc_ber_errors",
        "plain_rrc_ber_bits",
    ),
    "ysf": (
        *_FRAMED_EYE,
        "ysf_mode",
        "ysf_call",
        "ysf_dg_id",
        "ysf_src",
        "ysf_dst",
        "ysf_uplink",
        "ysf_downlink",
        "ysf_narrow",
        "ysf_frames",
        "ysf_frames_expected",
        "ysf_frame_share",
        "ysf_headers",
        "ysf_voice_frames",
        "ysf_decoder_mode",
        "voice_decoded",
        "ysf_communications",
        "ysf_terminators",
        "ysf_csd_ok",
        "ysf_csd_failed",
        "ber_est",
        "ber_errors",
        "ber_bits",
    ),
    "dpmr": (
        *_FRAMED_EYE,
        "dpmr_frames",
        "dpmr_frames_expected",
        "dpmr_start_known",
        "dpmr_end_known",
        "dpmr_cch_ok",
        "dpmr_colour_code",
        "dpmr_called_id",
        "dpmr_called",
        "dpmr_own_id",
        "dpmr_own",
        "dpmr_mode",
        "dpmr_format",
        "dpmr_standard_read",
        "dpmr_shaping",
        "ber_est",
        "ber_errors",
        "ber_bits",
        "plain_rrc_eye_open",
        "plain_rrc_eye_snr_db",
        "plain_rrc_frames",
        "plain_rrc_cch_ok",
        "plain_rrc_ber_est",
        "plain_rrc_ber_errors",
        "plain_rrc_ber_bits",
        "voice_decoded",
    ),
    "am": (
        "carrier_dbfs",
        "carrier_offset_hz",
        "positive_depth_pct",
        "negative_depth_pct",
        "mean_abs_depth_pct",
        "over_modulation",
        "audio_rms_pct",
        "audio_bw_hz",
        "hum_share",
        "audio_pause_contrast_db",
        "analysed_s",
        "voice_file",
        "voice_seconds",
    ),
    "ssb": (
        "sideband",
        "sideband_source",
        "residual_carrier_dbc",
        "opposite_sideband_suppression_db",
        "rf_occupied_bw_hz",
        "audio_low_hz",
        "audio_high_hz",
        "mean_power_dbfs",
        "peak_envelope_dbfs",
        "crest_factor_db",
        "analysed_s",
        "voice_file",
        "voice_seconds",
    ),
}
RUN_FIELDS = ("project", "id", "label", "started", "frequency_hz", "dongle", "workbench")


def export_dir(run_dir: Path) -> Path:
    return Path(run_dir) / "export"


def _replace(path: Path, text: str) -> None:
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}-", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _load(directory: Path, name: str):
    try:
        return json.loads((directory / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _keyup_files(directory: Path) -> dict[str, dict]:
    """Every revision file that holds a `keyups` map, by file name."""
    found = {}
    # Built-ins in their usual order, then any other analyser's file by name.
    order = {
        f"{name}.json": index
        for index, name in enumerate(
            (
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
                "am",
                "ssb",
                *LORA_MODES,
                *TEXT_MODES,
                "dtmf",
            )
        )
    }
    for path in sorted(directory.glob("*.json"), key=lambda p: (order.get(p.name, len(order)), p.name)):
        body = _load(directory, path.name)
        if isinstance(body, dict) and isinstance(body.get("keyups"), dict) and path.name != "summary.json":
            found[path.name] = body["keyups"]
    for path in sorted((directory / "plugins").glob("*.json")):  # the project's own analysers, after the built-ins
        body = _load(directory, f"plugins/{path.name}")
        if isinstance(body, dict) and isinstance(body.get("keyups"), dict):
            found[f"plugins/{path.name}"] = body["keyups"]
    return found


def nearest_marker(marks: list[dict], t0: float) -> str | None:
    earlier = [mark for mark in marks if isinstance(mark.get("t"), int | float) and mark["t"] <= t0]
    return max(earlier, key=lambda mark: mark["t"])["label"] if earlier else None


def _flag(value) -> str:
    return "" if value is None else "true" if value else "false"


def _cell(value) -> str:
    """A CSV cell. Text that a spreadsheet would read as a formula (it starts with = + - @ or a control character,
    and marker labels and decoded text are not ours to trust) gets a leading quote."""
    text = "" if value is None else str(value)
    if not isinstance(value, str):
        return text  # a number is never a formula: -0.1 stays numeric
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def build_results(run_dir: Path, rev: int) -> dict:
    directory = revs.rev_dir(run_dir, rev)
    record = _load(run_dir, "run.json") or {}
    summary = _load(directory, "summary.json") or {}
    per_keyup = _keyup_files(directory)
    marks = [m for m in record.get("marks", []) if isinstance(m, dict) and m.get("label")]
    tests = _load(directory, "tests.json")
    tests = tests if isinstance(tests, dict) else {}
    judged = tests.get("keyups") if isinstance(tests.get("keyups"), dict) else {}
    keyups = []
    for row in summary.get("keyups", []):
        n = str(row["n"])
        judged_row = judged.get(n) if isinstance(judged.get(n), dict) else {}
        roll = judged_row.get("verdict") if isinstance(judged_row.get("verdict"), dict) else None
        values = {}
        for found in per_keyup.values():
            result = found.get(n)
            if isinstance(result, dict) and "name" in result:
                name = result["name"]
                entry = {"values": result.get("values", {}), "status": result.get("status", "ok")}
                if result.get("source") == "plugin":
                    entry["verdict"] = result.get("verdict")
                elif name in MESH_MODES and isinstance(result.get("series_file"), str):
                    relative = Path(result["series_file"])
                    try:
                        full = _load(directory, str(inside(directory, relative)))
                    except PathError:
                        full = None
                    if isinstance(full, dict) and isinstance(full.get("packets"), list):
                        entry["packets"] = full["packets"]
                values[name] = entry
        keyups.append(
            {
                "n": row["n"],
                "t0": row["t0"],
                "t1": row["t1"],
                "length_s": row["length_s"],
                "tags": row.get("tags", {}),
                "step": row.get("step"),
                "superseded": bool(row.get("superseded")),
                "input": row.get("input") or {},
                "marker": nearest_marker(marks, row["t0"]),
                "after_gap": row.get("after_gap", False),
                "near_gap": row.get("near_gap", False),
                "values": values,
                "verdict": (
                    {"status": roll["verdict"], "source": roll.get("source"), "reason": roll.get("reason", "")}
                    if roll
                    else None
                ),
                "votes": judged_row.get("votes", []),
                **{field: row[field] for field in ("manual", "identity", "analyse_as") if field in row},
            }
        )
    analysers = []
    detector = _load(directory, "detector.json")
    if isinstance(detector, dict) and "name" in detector:
        analysers.append({k: detector[k] for k in ("name", "version", "sha256", "status")})
    seen: dict[str, dict] = {}
    for found in per_keyup.values():
        for result in found.values():
            if not isinstance(result, dict) or "name" not in result:
                continue
            entry = seen.setdefault(
                result["name"], {k: result.get(k) for k in ("name", "version", "sha256")} | {"status": "ok"}
            )
            if result.get("status", "ok") != "ok":
                entry["status"] = result["status"]
    analysers.extend(seen.values())
    run_part = tests.get("run") if isinstance(tests.get("run"), dict) else {}
    verdict = run_verdict_view(run_part.get("computed"), record.get("verdict"))
    verdict["counts"] = run_part.get("counts")
    verdict["errors"] = run_part.get("errors")
    verdict["votes"] = run_part.get("votes", [])
    return {
        "run": {key: record.get(key) for key in RUN_FIELDS},
        "rev": rev,
        "provisional": bool(summary.get("provisional")),
        "verdict": verdict,
        "keyups": keyups,
        "analysers": analysers,
    }


def _measured_mode(entry: dict, mode: str) -> bool:
    if not entry or "verdict" in entry:
        return False
    if mode in ("p25", "nxdn", "dpmr", "ysf"):
        return entry.get("status", "ok") == "ok" and entry.get("values", {}).get("sync") is not False
    return mode not in ANALOG_MODES or entry.get("status", "ok") == "ok"


def _builtin_columns(results: dict) -> list[tuple[str, str, str]]:
    columns = []
    if any("fsk4" in keyup["values"] for keyup in results["keyups"]):
        columns.extend((column, "fsk4", value) for column, value in FSK4_COLUMNS)
    for mode, values in _MODE_COLUMN_VALUES.items():
        # A historical project could use a mode name for a plug-in.
        if any(_measured_mode(keyup["values"].get(mode, {}), mode) for keyup in results["keyups"]):
            prefix = f"{mode}_"
            columns.extend((prefix + value.removeprefix(prefix), mode, value) for value in values)
    return columns


def _plugin_columns(results: dict, builtin: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """`(column, analyser, value)` for each scalar value a project's own analyser gave any key-up, as `<analyser>_<value>`
    (the built-ins' way), by analyser then value name. A column whose name is already a fixed column, an fsk4
    column, a mode column, a `tag_*` or `input_*` column or an earlier plug-in column gets `_2` (then `_3`, ...) added, so the
    names are the same on every export of the same data."""
    taken = {
        *KEYUP_COLUMNS,
        *(name for name, _ in FSK4_COLUMNS),
        *(name for name, _, _ in builtin),
        "step",
        "superseded",
    }
    for keyup in results["keyups"]:
        taken.update(f"tag_{name}" for name in keyup.get("tags", {}))
        taken.update(f"input_{name}" for name in keyup.get("input", {}))
    found: set[tuple[str, str]] = set()
    for keyup in results["keyups"]:
        for name, entry in keyup["values"].items():
            if "verdict" not in entry:  # only a plug-in's entry carries one (null when it cast none)
                continue
            found.update((name, value) for value, item in entry["values"].items() if not isinstance(item, dict | list))
    columns = []
    for name, value in sorted(found):
        column = base = f"{name}_{value}"
        count = 1
        while column in taken:
            count += 1
            column = f"{base}_{count}"
        taken.add(column)
        columns.append((column, name, value))
    return columns


# The NXDN figures that depend on the filter the frames were read through, and the plain RRC column each belongs in.
_NXDN_READ = {
    "nxdn_frames": "plain_rrc_frames",
    "nxdn_frames_expected": None,
    "nxdn_frame_share": None,
    "nxdn_start_known": None,
    "nxdn_end_known": None,
    "ber_est": "plain_rrc_ber_est",
    "ber_errors": "plain_rrc_ber_errors",
    "ber_bits": "plain_rrc_ber_bits",
}


def _nxdn_by_filter(values: dict) -> dict:
    """An NXDN result's values with every figure under the filter it was read through.

    From nxdn 2.0.0 (`nxdn_standard_read` present) they already are. An older result read its frames through
    whichever filter had the more open eye and said which in `nxdn_decode_view`: `spec` is the standard filter and
    is left alone; `plain_rrc` moves the figures to the `plain_rrc` columns (with the SACCH passes) and leaves the
    standard ones empty; with no view recorded they are left empty, since they cannot be called the standard's.
    The eye columns were always the standard filter's."""
    if not values or "nxdn_standard_read" in values or values.get("nxdn_decode_view") == "spec":
        return values
    moved = {key: item for key, item in values.items() if key not in _NXDN_READ}
    if values.get("nxdn_decode_view") == "plain_rrc":
        for key, column in _NXDN_READ.items():
            if column:
                moved[column] = values.get(key)
        moved["plain_rrc_sacch_ok"] = values.get("nxdn_sacch_ok")
    return moved


def keyups_csv(results: dict) -> str:
    tags = sorted({name for keyup in results["keyups"] for name in keyup.get("tags", {})})
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    builtin = _builtin_columns(results)
    plugins = _plugin_columns(results, builtin)
    # Timeline columns only when some key-up has them: a free run's file keeps its old shape.
    with_run = any(keyup.get("step") or keyup.get("superseded") for keyup in results["keyups"])
    with_manual = any(keyup.get("manual") for keyup in results["keyups"])
    with_choice = any(keyup.get("analyse_as") for keyup in results["keyups"])
    typed = sorted({name for keyup in results["keyups"] for name in keyup.get("input", {})})
    writer.writerow(
        [
            *KEYUP_COLUMNS,
            *(column for column, _, _ in (*builtin, *plugins)),
            *(["manual"] if with_manual else []),
            *(["analyse_as"] if with_choice else []),
            *(["step", "superseded"] if with_run else []),
            *(f"tag_{name}" for name in tags),
            *(f"input_{name}" for name in typed),
        ]
    )
    for keyup in results["keyups"]:
        levels = keyup["values"].get("levels", {}).get("values", {})
        fsk = keyup["values"].get("fsk2", {}).get("values", {})
        text = fsk.get("text_stripped") if fsk.get("sync_found") else None
        judged = keyup.get("verdict") or {}
        row = [
            keyup["n"],
            keyup["t0"],
            keyup["length_s"],
            keyup["marker"],
            levels.get("level_db"),
            levels.get("snr_db"),
            levels.get("offset_hz"),
            levels.get("peak_dev_hz"),
            levels.get("rms_dev_audio_hz"),
            _flag(levels.get("silent")),
            levels.get("clip_frac"),
            _flag(fsk.get("crc_ok")) if fsk else "",
            text,
            judged.get("status"),
            judged.get("reason"),
        ]
        for is_builtin, columns in ((True, builtin), (False, plugins)):
            for _, name, value in columns:
                entry = keyup["values"].get(name, {})
                if name in (*ANALOG_MODES, "p25", "nxdn", "dpmr", "ysf"):
                    applies = _measured_mode(entry, name) if is_builtin else "verdict" in entry
                    if not applies:
                        entry = {}
                found = entry.get("values", {})
                if is_builtin and name == "nxdn":
                    found = _nxdn_by_filter(found)
                item = found.get(value)
                row.append(_flag(item) if isinstance(item, bool) else item)
        if with_manual:
            row.append(keyup.get("manual"))
        if with_choice:
            row.append((keyup.get("analyse_as") or {}).get("analyser"))
        if with_run:
            row.extend([keyup.get("step"), _flag(bool(keyup.get("superseded")))])
        row.extend(keyup["tags"].get(name) for name in tags)
        row.extend(keyup.get("input", {}).get(name) for name in typed)
        writer.writerow([_cell(v) for v in row])
    return out.getvalue()


def table_csv(table: dict) -> str:
    """The results table as the page shows it: `tag_<name>` for each group-by tag, then each column by its id, one row
    per table row, then a totals row (`total` in the first tag column). With no group-by tag the header starts with `row` and only
    the totals row follows. Counts are numbers; `verdict` is the status."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    group = table.get("group_by") or []
    columns = [column["id"] for column in table.get("columns") or []]
    labels = [f"tag_{name}" for name in group] or ["row"]  # with no group-by tag only the totals row is written
    writer.writerow([*labels, *columns])
    for row in table.get("rows") or [] if group else []:
        cells = [row["key"].get(name) for name in group] + [row["cells"].get(name) for name in columns]
        writer.writerow([_cell(value) for value in cells])
    totals = table.get("totals") or {}
    first = [("total" if index == 0 else "") for index in range(len(labels))]
    writer.writerow([*first, *(_cell((totals.get("cells") or {}).get(name)) for name in columns)])
    return out.getvalue()


def power_snr_csv(detector: dict | None, results: dict) -> str:
    """One row per 20 ms SNR step: `t_s,power_db,snr_db,transmission`, the prototype's file. `power_db` is the
    detector's `channel_power` (in-channel power, the quantity the SNR is computed from); `transmission` is 1 inside
    a key-up. Steps with no data (a recorder gap) are left out."""
    lines = ["t_s,power_db,snr_db,transmission"]
    series = {s["name"]: s for s in (detector or {}).get("series", [])}
    snr, power = series.get("snr"), series.get("channel_power")
    if snr and power and len(power["y"]) == len(snr["y"]):
        spans = [(k["t0"], k["t1"]) for k in results["keyups"]]
        for index, (value, level) in enumerate(zip(snr["y"], power["y"], strict=True)):
            if value is None or level is None:
                continue
            t = snr["t0"] + index * snr["dt"]
            on = any(a <= t <= b for a, b in spans)
            lines.append(f"{t:.3f},{level:.2f},{value:.2f},{1 if on else 0}")
    return "\n".join(lines) + "\n"


def write_export(run_dir: Path, rev: int) -> Path:
    """Rewrite `<run>/export/` from revision `rev`. Returns the folder."""
    run_dir = Path(run_dir)
    directory = export_dir(run_dir)
    directory.mkdir(exist_ok=True)
    results = build_results(run_dir, rev)
    detector = _load(revs.rev_dir(run_dir, rev), "detector.json")
    _replace(directory / "power_snr.csv", power_snr_csv(detector, results))
    _replace(directory / "keyups.csv", keyups_csv(results))
    table = _load(revs.rev_dir(run_dir, rev), "table.json")
    if isinstance(table, dict) and isinstance(table.get("rows"), list):
        _replace(directory / "table.csv", table_csv(table))
    else:  # a revision made before tables existed
        (directory / "table.csv").unlink(missing_ok=True)
    _replace(directory / "results.json", json.dumps(results, indent=2) + "\n")
    return directory
