import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, ValidationError
from starlette.responses import FileResponse, JSONResponse, StreamingResponse

from workbench.analysis import detail_spectrogram, external, plugins, review, revs, waterfall_view, worker
from workbench.analysis.builtins import (
    ANALOG_MODES,
    LORA_MODES,
    MODES,
    RRC_EYE_ANALYSERS,
    intent,
    legacy_explicit_modes,
    snapshot_analyser_settings,
)
from workbench.analysis.framed_voice import TIMELINE_MODES, listen_name
from workbench.analysis.keyup_edits import (
    CaptureGrid,
    EditError,
    KeyupChange,
    KeyupChoiceJob,
    KeyupEdits,
    ManualIdentity,
)
from workbench.analysis.stream import gap_free_segments
from workbench.analysis.verdicts import run_verdict_view
from workbench.server.analysis_lane import EditSubmissionError, _check_base
from workbench.server.auth import STRICT_CSP
from workbench.store.export import DOWNLOADS, write_export
from workbench.store.paths import PathError, inside
from workbench.store.runs import RunRef

router = APIRouter()
_IMMUTABLE = {"Cache-Control": "private, max-age=31536000, immutable"}
_NO_STORE = {"Cache-Control": "no-store"}
Rev = Annotated[int, PathParam(ge=1)]


class AnalyseRequest(BaseModel):
    now: Annotated[bool, Field(strict=True)] = False
    threshold_db: Annotated[float, Field(ge=1, le=40)] = 10.0
    only: Annotated[str | None, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")] = None  # re-run one analyser


class EditBase(BaseModel):
    base_rev: Annotated[int, Field(strict=True, ge=1)]


class ChoiceRequest(EditBase):
    analyser: Annotated[str | None, Field(min_length=1, max_length=64)]


class SpanRequest(EditBase):
    t0: Annotated[float, Field(allow_inf_nan=False, strict=True)]
    t1: Annotated[float, Field(allow_inf_nan=False, strict=True)]


class VerdictOverride(BaseModel):
    """The owner's own verdict for a run, with the reason they give for it."""

    status: Literal["pass", "warn", "fail"]
    note: Annotated[str, Field(min_length=1, max_length=2000)]
    device: Annotated[str, Field(max_length=40)] = ""


def _error(message: str, status: int, reason: str | None = None) -> JSONResponse:
    body = {"error": message} if reason is None else {"error": message, "reason": reason}
    return JSONResponse(body, status_code=status)


def _resolve(request: Request, project: str, run: str | None) -> RunRef | JSONResponse:
    wb = request.app.state.wb
    if project == "current" and run is None:
        ref = wb.recording.current_ref()
        return ref if ref is not None else _error("There is no run yet", 404)
    try:
        ref = wb.recording.store.ref(project, run or "")
    except PathError:
        return _error("That run does not exist", 404)
    return ref if ref is not None else _error("That run does not exist", 404)


def _read(ref: RunRef, rev: int, name: str):
    try:
        path = inside(revs.rev_dir(ref.dir, rev), Path(name))
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, PathError):
        return None


def _analyse(request: Request, body: AnalyseRequest, project: str, run: str | None = None):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if body.only in MODES and intent(body.only, _project_analysers(ref), named=True) == "off":
        return _error(f"The {body.only} analyser is off for this run.", 409)
    wb = request.app.state.wb
    recording = wb.recording.is_recording(ref)
    if recording and not body.now:
        return _error("This run is still recording. Stop it first, or choose Analyse now.", 409)
    if body.now and not recording:
        body = body.model_copy(update={"now": False})
    try:
        if not wb.recording.store.path(ref, "iq.u8").stat().st_size:
            return _error("This run has no samples to analyse", 409)
        threshold = body.threshold_db
        if not recording and "threshold_db" not in body.model_fields_set:
            record = wb.recording.store.read(ref)
            if (record.get("keyup_edits") or {}).get("detector"):
                threshold = (record.get("analysis") or {}).get("threshold_db", threshold)
        job = wb.analysis.request(ref, now=body.now, threshold_db=threshold, only=body.only)
    except (OSError, RuntimeError):
        return _error("Could not start the analysis", 409)
    return JSONResponse({"queued": True, "provisional": job.provisional}, status_code=202)


def _edit_context(request: Request, project: str, run: str | None, base_rev: int):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    record = request.app.state.wb.recording.store.read(ref)
    try:
        _check_base(record, base_rev)
    except EditSubmissionError as error:
        return _error(str(error), 409, error.reason)
    summary = _read(ref, base_rev, "summary.json")
    if not isinstance(summary, dict):
        return _error("A finished analysis is needed to edit key-ups.", 409, "unfinished")
    return ref, record, summary


def _available(record: dict) -> list[str]:
    settings = snapshot_analyser_settings(record)
    names = list(MODES)  # An explicit key-up choice can override Off for this row alone.
    _, folder, _ = worker._project_settings(record)
    names.extend(name for name in worker._custom_names(folder) if worker._choice_plugin(folder, [name], settings, name))
    return names


def _analyser_menu(record: dict) -> dict:
    settings = snapshot_analyser_settings(record)
    options = _available(record)
    return {
        "analysers": options,
        "groups": {
            "Project analysers": [n for n in MODES if n in settings and intent(n, settings) != "off"],
            "Other built-ins": [n for n in MODES if n not in settings or intent(n, settings) == "off"],
            "Custom analysers": [n for n in options if n not in MODES],
        },
    }


def _submitted(call):
    try:
        job = call()
    except EditSubmissionError as error:
        return _error(str(error), 503 if error.reason == "unavailable" else 409, error.reason)
    return JSONResponse({"queued": True, "provisional": job.provisional}, status_code=202)


@router.get("/api/runs/current/revs/{rev}/keyups/{n}/analysers")
@router.get("/api/runs/{project}/{run}/revs/{rev}/keyups/{n}/analysers")
def keyup_analysers(
    request: Request, rev: Rev, n: Annotated[int, PathParam(ge=1)], project: str = "current", run: str | None = None
):
    context = _edit_context(request, project, run, rev)
    if isinstance(context, JSONResponse):
        return context
    _, record, summary = context
    if not any(row.get("n") == n for row in summary.get("keyups", [])):
        return _error("That key-up does not exist", 404)
    return JSONResponse(_analyser_menu(record), headers=_NO_STORE)


@router.put("/api/runs/current/keyups/{n}/analyse-as", status_code=202)
@router.put("/api/runs/{project}/{run}/keyups/{n}/analyse-as", status_code=202)
def choose_keyup(
    request: Request,
    n: Annotated[int, PathParam(ge=1)],
    body: ChoiceRequest,
    project: str = "current",
    run: str | None = None,
):
    edit = KeyupChoiceJob(base_rev=body.base_rev, changes=(KeyupChange(number=n, analyser=body.analyser),))
    return choose_keyups(request, edit, project, run)


@router.get("/api/runs/current/keyups/analyse-as")
@router.get("/api/runs/{project}/{run}/keyups/analyse-as")
def choice_status(request: Request, project: str = "current", run: str | None = None):
    """Reconcile a submitted draft after a reload or a missed job notification."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    wb = request.app.state.wb
    busy = wb.analysis.is_busy(ref)
    record = wb.recording.store.read(ref)
    analysis = record.get("analysis") or {}
    status = {"busy": busy, "rev": analysis.get("current_rev")}
    if "draft_id" in analysis:
        status["draft_id"] = analysis["draft_id"]
    return JSONResponse(status, headers=_NO_STORE)


@router.put("/api/runs/current/keyups/analyse-as", status_code=202)
@router.put("/api/runs/{project}/{run}/keyups/analyse-as", status_code=202)
def choose_keyups(request: Request, body: KeyupChoiceJob, project: str = "current", run: str | None = None):
    context = _edit_context(request, project, run, body.base_rev)
    if isinstance(context, JSONResponse):
        return context
    ref, record, summary = context
    numbers = {row["n"] for row in summary.get("keyups", [])}
    if any(change.number not in numbers for change in body.changes):
        return _error("That key-up does not exist", 404)
    requested = {change.analyser for change in body.changes if change.analyser is not None}
    if requested and requested.difference(_available(record)):
        return _error("That analyser is not available for this key-up.", 422)
    return _submitted(lambda: request.app.state.wb.analysis.submit_keyup_choices(ref, body))


@router.post("/api/runs/current/keyups/preview")
@router.post("/api/runs/{project}/{run}/keyups/preview")
@router.put("/api/runs/current/keyups/edits", status_code=202)
@router.put("/api/runs/{project}/{run}/keyups/edits", status_code=202)
def review_keyups(request: Request, body: review.Draft, project: str = "current", run: str | None = None):
    context = _edit_context(request, project, run, body.base_rev)
    if isinstance(context, JSONResponse):
        return context
    ref, record, summary = context
    menu = _analyser_menu(record)
    try:
        edits, preview = review.resolve(ref.dir, record, summary, body, menu["analysers"])
    except EditError as error:
        return _error(str(error), 422)
    except ValidationError:
        return _error("Check for overlapping manual spans or invalid key-up choices.", 422)
    except (OSError, KeyError, ValueError):
        return _error("Could not read the capture. Re-analyse the run first.", 422)
    if request.method == "POST":
        return JSONResponse({**preview, **menu}, headers=_NO_STORE)
    if not (body.marks or body.remove or body.changes or body.detector or body.detected):
        return _error("Choose at least one change.", 422)
    return _submitted(
        lambda: request.app.state.wb.analysis.submit_manual_edits(
            ref, base_rev=body.base_rev, edits=edits, draft_id=body.draft_id
        )
    )


def _manual(request: Request, body: EditBase, project: str, run: str | None, manual_id: str | None, remove: bool):
    context = _edit_context(request, project, run, body.base_rev)
    if isinstance(context, JSONResponse):
        return context
    ref, record, _summary = context
    try:
        edits = KeyupEdits.from_record(record)
        if manual_id is not None and not any(item.id == manual_id for item in edits.manual):
            return _error("That manual key-up does not exist", 404)
        if remove:
            edits = edits.remove(ManualIdentity(id=manual_id))
            saved = None
        else:
            iq, rate, _, gaps = worker._capture(ref.dir, record)
            grid = CaptureGrid(rate, tuple(gap_free_segments(iq.stat().st_size // 2, rate, gaps)))
            edits, saved = edits.mark(grid, body.t0, body.t1, manual_id=manual_id)
    except (EditError, ValidationError, OSError, KeyError, ValueError) as error:
        return _error(str(error) or "Could not read the capture.", 422)
    response = _submitted(
        lambda: request.app.state.wb.analysis.submit_manual_edits(ref, base_rev=body.base_rev, edits=edits)
    )
    if response.status_code == 202 and saved is not None:
        return JSONResponse(
            {
                "queued": True,
                "provisional": False,
                "manual": saved.id,
                "t0": saved.span.start / rate,
                "t1": saved.span.stop / rate,
            },
            status_code=202,
        )
    return response


@router.post("/api/runs/current/manual-keyups", status_code=202)
@router.post("/api/runs/{project}/{run}/manual-keyups", status_code=202)
def add_manual(request: Request, body: SpanRequest, project: str = "current", run: str | None = None):
    return _manual(request, body, project, run, None, False)


@router.put("/api/runs/current/manual-keyups/{manual_id}", status_code=202)
@router.put("/api/runs/{project}/{run}/manual-keyups/{manual_id}", status_code=202)
def move_manual(request: Request, manual_id: str, body: SpanRequest, project: str = "current", run: str | None = None):
    return _manual(request, body, project, run, manual_id, False)


@router.delete("/api/runs/current/manual-keyups/{manual_id}", status_code=202)
@router.delete("/api/runs/{project}/{run}/manual-keyups/{manual_id}", status_code=202)
def remove_manual(request: Request, manual_id: str, body: EditBase, project: str = "current", run: str | None = None):
    return _manual(request, body, project, run, manual_id, True)


def _headers(project: str) -> dict:
    """A revision at its own URL never changes. The `current` alias names a different run over time."""
    return _NO_STORE if project == "current" else _IMMUTABLE


def _revision(request: Request, rev: int, name: str, project: str, run: str | None = None):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    body = _read(ref, rev, name)
    if body is None:
        return _error("That revision is not available", 404)
    return JSONResponse(body, headers=_headers(project))


def _with_series(ref: RunRef, rev: int, result: dict) -> dict:
    """Read the full analyser result, including any voice map, from the pinned revision."""
    name = result.get("series_file")
    if isinstance(name, str):
        whole = _read(ref, rev, name)
        if isinstance(whole, dict):
            return whole
    return result


@router.post("/api/runs/current/analyse", status_code=202)
def analyse_current(request: Request, body: AnalyseRequest):
    return _analyse(request, body, "current")


@router.post("/api/runs/{project}/{run}/analyse", status_code=202)
def analyse_run(request: Request, project: str, run: str, body: AnalyseRequest):
    return _analyse(request, body, project, run)


@router.get("/api/runs/current/revs/{rev}/summary")
@router.get("/api/runs/{project}/{run}/revs/{rev}/summary")
def summary(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    return _revision(request, rev, "summary.json", project, run)


@router.get("/api/runs/current/revs/{rev}/capture")
@router.get("/api/runs/{project}/{run}/revs/{rev}/capture")
def capture(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    return _revision(request, rev, "detector.json", project, run)


@router.get("/api/runs/current/revs/{rev}/keyups/{n}")
@router.get("/api/runs/{project}/{run}/revs/{rev}/keyups/{n}")
def keyup(
    request: Request, rev: Rev, n: Annotated[int, PathParam(ge=1)], project: str = "current", run: str | None = None
):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    results = {}
    gates = {}
    root = revs.rev_dir(ref.dir, rev)
    for path in sorted(root.glob("*.json")):
        body = _read(ref, rev, path.name)
        found = body.get("keyups") if isinstance(body, dict) else None
        if path.stem in (
            *RRC_EYE_ANALYSERS,
            "fm",
            "nxdn",
            "dpmr",
            "p25",
            "ysf",
            *ANALOG_MODES,
            *LORA_MODES,
        ) and isinstance(body, dict):
            gates[path.stem] = body
        if isinstance(found, dict) and isinstance(found.get(str(n)), dict):
            results[found[str(n)].get("name", path.stem)] = _with_series(ref, rev, found[str(n)])
    own = {}
    for path in sorted((root / "plugins").glob("*.json")):
        body = _read(ref, rev, f"plugins/{path.name}")
        found = body.get("keyups") if isinstance(body, dict) else None
        if isinstance(found, dict) and isinstance(found.get(str(n)), dict):
            own[found[str(n)].get("name", path.stem)] = _with_series(ref, rev, found[str(n)])
    if own:
        current = _fingerprints(ref)
        for name, result in own.items():
            results[name] = plugins.with_stale(result, current.get(name) if current else None)
    if not results:
        return _error("That revision is not available", 404)
    body: dict = {"n": n, "results": results}
    # Only show skip reasons for modes relevant to this revision.
    settings = {
        name: entry
        for name, entry in _project_analysers(ref).items()
        if isinstance(entry, dict) and entry.get("enabled") is not False
    }
    explicit = legacy_explicit_modes(settings)
    summary = _read(ref, rev, "summary.json")
    visibility = summary.get("skip_visibility") if isinstance(summary, dict) else None
    skipped = {}
    for name, gate in gates.items():
        if name in results:
            continue
        why = (gate.get("skipped") or {}).get(str(n))
        if not isinstance(why, str):
            continue
        if isinstance(visibility, list):
            relevant = name in visibility
        elif name in ("fm", "nxdn", "p25"):
            relevant = False  # Old revisions did not expose these skips.
        elif name in ANALOG_MODES:
            relevant = (
                name in explicit
                or gate.get("explicit") is True
                or gate.get("expect") is True
                or any(
                    isinstance(result, dict) and result.get("status") == "ok" and result.get("source") != "plugin"
                    for result in (gate.get("keyups") or {}).values()
                )
            )
        else:
            relevant = name in explicit or name in settings or bool(gate.get("keyups"))
        if relevant:
            skipped[name] = why
    if skipped:
        body["skipped"] = skipped
    # A project's own analysers can go stale after the revision was made, so what they say is never cached.
    return JSONResponse(body, headers=_NO_STORE if own else _headers(project))


def _project_analysers(ref: RunRef) -> dict:
    """The analyser entries in the run's project snapshot."""
    try:
        path = inside(ref.dir, Path("run.json"))
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, PathError):
        return {}
    return snapshot_analyser_settings(record)


def _fingerprints(ref: RunRef) -> dict | None:
    try:
        record = json.loads((ref.dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return plugins.current_fingerprints(record)


_PLUGIN = re.compile(r"[a-z][a-z0-9_]{0,63}")
_PART = re.compile(r"k\d{2,}|capture")
# An image is only ever the source of an <img>. Opened on its own, an SVG may run nothing and load nothing. The auth
# middleware keeps this policy in place of the page's own (server/auth.py).
_IMAGE_POLICY = {"Content-Security-Policy": STRICT_CSP}
_IMAGE_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}


@router.get("/api/runs/current/revs/{rev}/plugins")
@router.get("/api/runs/{project}/{run}/revs/{rev}/plugins")
def plugin_rows(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    """Each of the project's own analysers in this revision: its summary row plus `stale`, the reason it no longer
    matches the file in the project (or null). Not cached: staleness changes when the project's files do."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    summary = _read(ref, rev, "summary.json")
    if not isinstance(summary, dict):
        return _error("That revision is not available", 404)
    current = _fingerprints(ref)
    rows = {}
    for name, row in (summary.get("plugins") or {}).items():
        body = _read(ref, rev, f"plugins/{name}.json") if _PLUGIN.fullmatch(name) else None
        sample = None
        if isinstance(body, dict):
            sample = next(iter((body.get("keyups") or {"capture": body.get("capture")}).values()), None)
        reason = plugins.stale(sample, current.get(name) if current else None) if isinstance(sample, dict) else None
        rows[name] = {**row, "stale": reason}
    return JSONResponse({"rev": rev, "plugins": rows}, headers=_NO_STORE)


@router.get("/api/runs/current/revs/{rev}/plugins/{name}")
@router.get("/api/runs/{project}/{run}/revs/{rev}/plugins/{name}")
def plugin_file(request: Request, rev: Rev, name: str, project: str = "current", run: str | None = None):
    """One analyser's results for the whole revision: `{"keyups": {n: result}}`, or `{"capture": result}` (whole)."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    body = _read(ref, rev, f"plugins/{name}.json") if _PLUGIN.fullmatch(name) else None
    if not isinstance(body, dict):
        return _error("That analyser has no results in this revision", 404)
    current = _fingerprints(ref)
    fingerprint = current.get(name) if current else None
    if isinstance(body.get("capture"), dict):
        whole = _with_series(ref, rev, body["capture"])
        return JSONResponse({"capture": plugins.with_stale(whole, fingerprint)}, headers=_NO_STORE)
    found = {n: plugins.with_stale(result, fingerprint) for n, result in (body.get("keyups") or {}).items()}
    return JSONResponse({"keyups": found}, headers=_NO_STORE)


@router.get("/api/runs/current/revs/{rev}/plugins/{name}/{part}/{file}")
@router.get("/api/runs/{project}/{run}/revs/{rev}/plugins/{name}/{part}/{file}")
def plugin_image(
    request: Request, rev: Rev, name: str, part: str, file: str, project: str = "current", run: str | None = None
):
    """An image a plug-in made, served only as a PNG or SVG picture: the type is fixed from the extension, sniffing is
    off (the app's headers) and the page policy allows no inline script. An SVG that holds script or an event handler
    was already refused when the result was stored."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    suffix = Path(file).suffix.lower()
    if not (_PLUGIN.fullmatch(name) and _PART.fullmatch(part) and suffix in _IMAGE_TYPES):
        return _error("That image is not available", 404)
    try:
        path = inside(revs.rev_dir(ref.dir, rev), Path("plugins") / name / part / file)
    except PathError:
        return _error("That image is not available", 404)
    if not path.is_file():
        return _error("That image is not available", 404)
    return FileResponse(path, media_type=_IMAGE_TYPES[suffix], headers={**_headers(project), **_IMAGE_POLICY})


@router.get("/api/runs/current/revs/{rev}/external")
@router.get("/api/runs/{project}/{run}/revs/{rev}/external")
def external_results(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    """The results actions of a revision: `{name: record}`, each an analyser-shaped result with `producer`, `checks`,
    `files` and the action it came from (`action`: argv, exit, when it ran), or an `error` record saying why not."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if not revs.rev_dir(ref.dir, rev).is_dir():
        return _error("That revision is not available", 404)
    return JSONResponse(external.read(revs.rev_dir(ref.dir, rev)), headers=_headers(project))


@router.get("/api/runs/current/files")
@router.get("/api/runs/{project}/{run}/files")
def run_file(
    request: Request,
    path: str,
    rev: Annotated[int | None, Query(ge=1)] = None,
    project: str = "current",
    run: str | None = None,
):
    """A file a results action named (`files` of its record in revision `rev`, the current one by default), from inside
    the run's folder only. A picture (PNG, SVG) is served as an image that cannot run anything; any other file as a
    download. A path the revision did not name is refused, so this never serves the capture or `run.json`."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    rev = rev if rev is not None else revs.current(ref.dir)
    if rev is None or not revs.rev_dir(ref.dir, rev).is_dir():
        return _error("That file is not available", 404)
    named = {
        item.get("path"): item
        for record in external.read(revs.rev_dir(ref.dir, rev)).values()
        for item in record.get("files") or []
        if isinstance(item, dict)
    }
    if path not in named or "\0" in path or path.split("/")[0] in external.RESERVED:
        return _error("That file is not available", 404)
    try:
        found = inside(ref.dir, Path(path))
        fd, info = external.open_regular(found)  # no link followed, no pipe, and the check is on the descriptor
    except (PathError, OSError):
        return _error("That file is not available", 404)
    named_size, named_time = named[path].get("size"), named[path].get("mtime_ns")
    if (named_size is not None and info.st_size != named_size) or (
        named_time is not None and info.st_mtime_ns != named_time
    ):
        os.close(fd)  # a later run of the action rewrote it: this revision no longer has what it showed
        return _error("That file was changed after this revision was made, so it is not shown", 410)
    suffix = found.suffix.lower()
    image = suffix in _IMAGE_TYPES and named[path].get("kind") == "image"
    headers = {**_NO_STORE, "Content-Length": str(info.st_size)}
    if image:
        headers.update(_IMAGE_POLICY)
    else:
        name = found.name
        plain = re.fullmatch(r"[A-Za-z0-9._ -]+", name) is not None
        headers["Content-Disposition"] = (
            f'attachment; filename="{name}"' if plain else f"attachment; filename*=utf-8''{quote(name)}"
        )

    def chunks():
        with os.fdopen(fd, "rb") as file:
            left = info.st_size
            while left > 0:
                data = file.read(min(65536, left))
                if not data:
                    break
                left -= len(data)
                yield data

    return StreamingResponse(
        chunks(), media_type=_IMAGE_TYPES[suffix] if image else "application/octet-stream", headers=headers
    )


@router.get("/api/runs/current/revs/{rev}/clips/{n}.wav")
@router.get("/api/runs/{project}/{run}/revs/{rev}/clips/{n}.wav")
def clip(
    request: Request, rev: Rev, n: Annotated[int, PathParam(ge=1)], project: str = "current", run: str | None = None
):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    try:
        path = inside(revs.rev_dir(ref.dir, rev), Path("clips") / f"k{n:02d}.wav")
    except PathError:
        return _error("That clip is not available", 404)
    if not path.is_file():
        return _error("That clip is not available", 404)
    return FileResponse(path, media_type="audio/wav", headers=_headers(project))


@router.get("/api/runs/current/revs/{rev}/keyups/{n}/spectrogram")
@router.get("/api/runs/{project}/{run}/revs/{rev}/keyups/{n}/spectrogram")
def detail_spectrogram_view(
    request: Request,
    rev: Rev,
    n: Annotated[int, PathParam(ge=1)],
    src: Literal["rf", "af"],
    nfft: Annotated[int, Query()] = detail_spectrogram.NFFT_DEFAULT,
    project: str = "current",
    run: str | None = None,
    analyser: Literal["fm", "am", "ssb", "fsk4", "p25", "nxdn", "dpmr", "dmr", "m17", "ysf"] | None = None,
    timeline: Literal["1"] | None = None,
):
    """A detailed spectrogram of one key-up, computed on request and never stored (see
    `analysis/detail_spectrogram.py`): from `iq.u8`, or with `src=af&analyser=` from the WAV that mode's lane plays
    (`timeline=1` for a digital mode's listen WAV, as `GET .../voice/{n}.wav` takes them). A sync route, so it runs
    in the thread pool."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    record = request.app.state.wb.recording.store.read(ref)
    try:
        body, exact = detail_spectrogram.for_keyup(
            ref.dir, record, rev, n, src, nfft, analyser=analyser, timeline=timeline == "1"
        )
    except detail_spectrogram.DetailError as error:
        return _error(str(error), error.status)
    # A legacy revision without saved geometry reads the capture as it is now, which a recording run still changes.
    return JSONResponse(body, headers=_headers(project) if exact else _NO_STORE)


@router.get("/api/runs/current/waterfall")
@router.get("/api/runs/{project}/{run}/waterfall")
def waterfall(
    request: Request,
    project: str = "current",
    run: str | None = None,
    t0: float | None = None,
    t1: float | None = None,
    f0: float | None = None,
    f1: float | None = None,
    rows: Annotated[int, Query(ge=1, le=1200)] = 600,
    cols: Annotated[int, Query(ge=16, le=2048)] = 1024,
    nfft: str = "auto",
    row: Literal["mean", "max"] = "mean",
):
    """The waterfall of one run's `iq.u8` for a window (`t0`, `t1`: file seconds) and band (`f0`, `f1`: Hz from the
    channel), computed on request and never stored (see `analysis/waterfall_view.py`). A sync route, so it runs in
    the thread pool. A run still recording is served `no-store`."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    wb = request.app.state.wb
    record = wb.recording.store.read(ref)
    live = wb.recording.is_recording(ref)
    try:
        body = waterfall_view.for_run(
            ref.dir, record, t0=t0, t1=t1, f0=f0, f1=f1, rows=rows, cols=cols, nfft=nfft, row=row, exact=not live
        )
    except waterfall_view.WaterfallError as error:
        return _error(str(error), error.status)
    return JSONResponse(body, headers=_NO_STORE if live else _headers(project))


VOICE_FOLDERS = ("fsk4", "p25", "nxdn", "dpmr", "dmr", "m17", "ysf")
VoiceAnalyser = Literal["fsk4", "p25", "nxdn", "dpmr", "dmr", "m17", "ysf"]
WavAnalyser = Literal[VoiceAnalyser, "fm", "am", "ssb"]


def _voice_file(
    request: Request,
    rev: int,
    n: int,
    project: str,
    run: str | None,
    download: int,
    ext: str,
    analyser: WavAnalyser | None,
    *,
    timeline: bool = False,
):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if timeline and analyser not in TIMELINE_MODES:
        return _error("Choose DMR, dPMR, M17, NXDN, P25 or YSF for the listen WAV", 422)
    filename = listen_name(n) if timeline else f"k{n:02d}-voice.{ext}"
    for folder in (analyser,) if analyser else VOICE_FOLDERS:
        try:
            path = inside(revs.rev_dir(ref.dir, rev), Path(folder) / filename)
        except PathError:
            return _error("That voice file is not available", 404)
        if path.is_file():
            break
    else:
        return _error("That voice file is not available", 404)
    name = f"{ref.id}-{filename}" if download else None
    media = "audio/wav" if ext == "wav" else "audio/mpeg"
    return FileResponse(path, media_type=media, filename=name, headers=_headers(project))


@router.get("/api/runs/current/revs/{rev}/voice/{n}.wav")
@router.get("/api/runs/{project}/{run}/revs/{rev}/voice/{n}.wav")
def voice(
    request: Request,
    rev: Rev,
    n: Annotated[int, PathParam(ge=1)],
    project: str = "current",
    run: str | None = None,
    download: int = 0,
    analyser: WavAnalyser | None = None,
    timeline: Literal["1"] | None = None,
):
    """The mono WAV of key-up `n`. Use `timeline=1` with a digital analyser for the capture-timed listen WAV."""
    return _voice_file(request, rev, n, project, run, download, "wav", analyser, timeline=timeline == "1")


@router.get("/api/runs/current/revs/{rev}/voice/{n}.mp3")
@router.get("/api/runs/{project}/{run}/revs/{rev}/voice/{n}.mp3")
def voice_mp3(
    request: Request,
    rev: Rev,
    n: Annotated[int, PathParam(ge=1)],
    project: str = "current",
    run: str | None = None,
    download: int = 0,
    analyser: VoiceAnalyser | None = None,
):
    """The decoded voice as an MP3 (made at analysis time, when an MP3 is available)."""
    return _voice_file(request, rev, n, project, run, download, "mp3", analyser)


@router.get("/api/runs/current/export/{name}")
@router.get("/api/runs/{project}/{run}/export/{name}")
def download(request: Request, name: str, project: str = "current", run: str | None = None):
    """The export files, the capture and run.json as downloads. Only these names are served."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if name not in DOWNLOADS:
        return _error("That file is not available", 404)
    try:
        path = inside(ref.dir, Path(name) if name in ("iq.u8", "run.json") else Path("export") / name)
    except PathError:
        return _error("That file is not available", 404)
    if name == "iq.u8" and request.app.state.wb.recording.is_recording(ref):
        return _error("This run is still recording. Stop it before downloading the capture.", 409)
    if not path.is_file():
        return _error("That file is not available yet. Analyse the run first.", 404)
    types = {".json": "application/json", ".csv": "text/csv; charset=utf-8", ".u8": "application/octet-stream"}
    return FileResponse(path, media_type=types[path.suffix], filename=f"{ref.id}-{name}", headers=_NO_STORE)


def _verdict_body(ref: RunRef, record: dict) -> dict:
    """What `GET .../verdict` and the writes return: the run's verdict as the page shows it."""
    rev = record.get("analysis", {}).get("current_rev")
    tests = _read(ref, rev, "tests.json") if type(rev) is int else None
    part = tests.get("run") if isinstance(tests, dict) and isinstance(tests.get("run"), dict) else {}
    stored = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
    # The computed verdict a revision carries is the truth for that revision; run.json's copy is for lists.
    view = run_verdict_view(part.get("computed") or stored.get("computed"), stored)
    return {
        **view,
        "rev": rev,
        "counts": part.get("counts"),
        "errors": part.get("errors"),
        "votes": part.get("votes", []),
    }


def _rewrite_export(ref: RunRef, record: dict) -> None:
    rev = record.get("analysis", {}).get("current_rev")
    if type(rev) is int and revs.rev_dir(ref.dir, rev).is_dir():
        try:
            write_export(ref.dir, rev)
        except Exception:  # noqa: BLE001, S110 - the verdict is saved; the next analysis rewrites the files
            pass


def _verdict_changed(request: Request, ref: RunRef) -> None:
    wb = request.app.state.wb
    wb.recording.library_changed()
    wb.hub.publish("library", {"change": "verdict", "runs": [f"{ref.project}/{ref.id}"]})


@router.get("/api/runs/current/verdict")
@router.get("/api/runs/{project}/{run}/verdict")
def verdict(request: Request, project: str = "current", run: str | None = None):
    """The run's verdict: computed, the owner's override, and the counts behind it. Not cached."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    record = request.app.state.wb.recording.store.read(ref)
    return JSONResponse(_verdict_body(ref, record), headers=_NO_STORE)


@router.post("/api/runs/current/verdict")
@router.post("/api/runs/{project}/{run}/verdict")
def set_verdict(request: Request, body: dict, project: str = "current", run: str | None = None):
    """Set the run's verdict yourself. It is kept beside the computed one, with the time, the device and your note, and
    survives every later analysis. The computed verdict is never changed by it."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    note = body.get("note") if isinstance(body, dict) else None
    if not isinstance(note, str) or not note.strip():
        return _error("Say why: an override needs a note", 422)
    try:
        body = VerdictOverride.model_validate({**body, "note": note.strip()})
    except ValidationError:
        return _error(
            "That verdict is not allowed: choose pass, warn or fail, with a note of at most 2000 characters", 422
        )
    store = request.app.state.wb.recording.store
    override = {
        "status": body.status,
        "note": body.note.strip(),
        "at": datetime.now(UTC).isoformat(),
        "device": body.device.strip(),
    }

    def change(record: dict) -> None:
        stored = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
        record["verdict"] = {**stored, "override": override}

    record = store.modify(ref, change)
    _rewrite_export(ref, record)
    _verdict_changed(request, ref)
    return JSONResponse(_verdict_body(ref, record), headers=_NO_STORE)


@router.delete("/api/runs/current/verdict")
@router.delete("/api/runs/{project}/{run}/verdict")
def clear_verdict(request: Request, project: str = "current", run: str | None = None):
    """Take your override away: the computed verdict shows again."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref

    def change(record: dict) -> None:
        stored = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
        record["verdict"] = {key: value for key, value in stored.items() if key != "override"}

    record = request.app.state.wb.recording.store.modify(ref, change)
    _rewrite_export(ref, record)
    _verdict_changed(request, ref)
    return JSONResponse(_verdict_body(ref, record), headers=_NO_STORE)


@router.post("/api/runs/current/retest", status_code=202)
@router.post("/api/runs/{project}/{run}/retest", status_code=202)
def retest(request: Request, project: str = "current", run: str | None = None):
    """Run the tests again over the current revision's analyser results (a new revision; no analyser re-runs)."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if revs.current(ref.dir) is None:
        return _error("This run has not been analysed yet", 409)
    try:
        request.app.state.wb.analysis.retest(ref)
    except RuntimeError:
        return _error("Could not start the tests", 409)
    return JSONResponse({"queued": True}, status_code=202)


@router.get("/api/runs/current/revs/{rev}/tests")
@router.get("/api/runs/{project}/{run}/revs/{rev}/tests")
def tests(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    """Every vote of a revision: `{keyups: {n: {verdict, votes}}, run: {computed, votes, counts, errors}}`."""
    return _revision(request, rev, "tests.json", project, run)


@router.get("/api/runs/current/revs/{rev}/table")
@router.get("/api/runs/{project}/{run}/revs/{rev}/table")
def table(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    """The results table of a revision: `{group_by, columns, rows: [{key, cells, keyups, verdict, counts}], totals}`."""
    return _revision(request, rev, "table.json", project, run)
