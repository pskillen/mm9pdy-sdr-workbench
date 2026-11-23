"""Shots: photos of a radio's screen, for the active step's `screen-log` field. The page uploads the whole camera
frame with the rectangle where the screen sits in it; the server keeps the draft, so every browser sees the same one.
See docs/features/screen-logs/README.md.

This router is included before `routes_steps`: its `POST .../steps/{uid}/shots` would otherwise be taken by the
`.../steps/{uid}/{verb}` route, which 422s a verb it does not know instead of letting the request fall through.
"""

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi import Path as PathParam
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response

from workbench.run.engine import RunError
from workbench.server.auth import STRICT_CSP
from workbench.server.routes_steps import Uid, refusal
from workbench.store.disk import DiskCapError
from workbench.store.paths import PathError
from workbench.store.runs import SLUG

router = APIRouter()
MAX_BYTES = 8 * 2**20
Field = Annotated[str, Query(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
FieldPath = Annotated[str, PathParam(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
ShotId = Annotated[str, PathParam(pattern=r"^s[0-9]{2,3}$")]
ClientId = Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
Pixels = Annotated[float, Query(ge=0, le=100_000, allow_inf_nan=False)]
Size = Annotated[int, Query(ge=1, le=100_000)]
Zoom = Annotated[str, Query(pattern=r"^[0-9]{1,2}(\.[0-9]{1,2})?( digital)?$")]
Part = Annotated[str | None, Query(pattern=r"^rows$")]
_NO_STORE = {"Cache-Control": "no-store", "Content-Security-Policy": STRICT_CSP}


def _engine(request: Request):
    return request.app.state.wb.engine


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def _receive(request: Request, target: Path) -> int | JSONResponse:
    """Stream the body to `target`, counting bytes. Returns the size, or the answer to send instead."""
    size = 0
    with target.open("wb") as file:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BYTES:
                return _error(f"That photo is too big (over {MAX_BYTES // 2**20} MB)", 413)
            file.write(chunk)
    if size < 4 or not _is_jpeg(target, size):
        return _error("That is not a JPEG photo", 400)
    return size


def _is_jpeg(path: Path, size: int) -> bool:
    with path.open("rb") as file:
        head = file.read(2)
        file.seek(size - 2)
        tail = file.read(2)
    return head == b"\xff\xd8" and tail == b"\xff\xd9"


@router.post("/api/runs/current/steps/{uid}/shots")
async def upload(
    request: Request,
    uid: Uid,
    field: Field,
    client_id: ClientId,
    sx: Pixels,
    sy: Pixels,
    sw: Pixels,
    sh: Pixels,
    fw: Size,
    fh: Size,
    zoom: Zoom = "1.0",
    device: Annotated[str, Query(max_length=40)] = "",
):
    """One photo (`image/jpeg`, the whole frame) with the screen's rectangle `sx, sy, sw, sh` in frame pixels and the
    frame's size `fw, fh`. A repeated `client_id` answers with the shot already kept."""
    wb = request.app.state.wb
    engine = wb.engine
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "image/jpeg":
        return _error("Send the photo as image/jpeg", 415)
    length = request.headers.get("content-length")
    if length is not None and length.isdecimal() and int(length) > MAX_BYTES:
        return _error(f"That photo is too big (over {MAX_BYTES // 2**20} MB)", 413)
    if sw <= 0 or sh <= 0 or sx + sw > fw + 1 or sy + sh > fh + 1:
        return _error("The screen's outline does not fit in the photo", 400)
    try:
        ref = await run_in_threadpool(engine.shot_target, uid, field)
        folder = wb.recording.store.path(ref, f"inputs/{uid}/{field}")
        folder.mkdir(parents=True, exist_ok=True)
        temp = folder / f".upload-{secrets.token_hex(8)}.part"
    except RunError as error:
        return refusal(error)
    except (PathError, OSError):
        return _error("That step does not exist", 404)
    try:
        received = await _receive(request, temp)
        if isinstance(received, JSONResponse):
            return received
        try:
            await run_in_threadpool(wb.recording.ensure_shot_room, received)
        except DiskCapError as error:
            return _error(str(error), 409)
        meta = {
            "client_id": client_id,
            "frame": (fw, fh),
            "screen_box": (sx, sy, sw, sh),
            "zoom": zoom,
            "device": "".join(char for char in device if char.isprintable()).strip(),
            "bytes": received,
        }
        return await run_in_threadpool(engine.add_shot, uid, field, temp, meta)
    except RunError as error:
        return refusal(error)
    finally:
        temp.unlink(missing_ok=True)


@router.delete("/api/runs/current/steps/{uid}/shots/last")
def undo(request: Request, uid: Uid, field: Field):
    """Undo last: the newest screen and its photo are deleted."""
    try:
        return _engine(request).undo_shot(uid, field)
    except RunError as error:
        return refusal(error)


@router.post("/api/runs/current/steps/{uid}/shots/clear")
def clear(request: Request, uid: Uid, field: Field, body: dict | None = None):
    """Clear: every screen and photo of the field, if `rev` is the newest."""
    try:
        return _engine(request).clear_shots(uid, field, (body or {}).get("rev"))
    except RunError as error:
        return refusal(error)


@router.patch("/api/runs/current/steps/{uid}/shots/rows")
def edit_rows(request: Request, uid: Uid, field: Field, body: dict | None = None):
    """One row edit `{badge, text, rev}`, drop `{badge, drop, rev}`, or the whole text `{plain, rev}`."""
    try:
        return _engine(request).edit_rows(uid, field, body)
    except RunError as error:
        return refusal(error)


@router.post("/api/runs/current/steps/{uid}/shots/{shot_id}/read")
def read_again(request: Request, uid: Uid, shot_id: ShotId, field: Field):
    """Read a screen again (after a failure, or after a reader was turned on)."""
    try:
        return _engine(request).read_again(uid, field, shot_id)
    except RunError as error:
        return refusal(error)


@router.get("/api/runs/current/inputs/{uid}/{field}/{shot_id}.jpg")
@router.get("/api/runs/{project}/{run}/inputs/{uid}/{field}/{shot_id}.jpg")
def frame(
    request: Request,
    uid: Uid,
    field: FieldPath,
    shot_id: ShotId,
    project: str = "current",
    run: str | None = None,
    part: Part = None,
):
    """The whole camera frame of one shot, or a server crop (`?part=rows`)."""
    wb = request.app.state.wb
    store = wb.recording.store
    engine = wb.engine
    try:
        if project == "current" and run is None:
            ref = wb.recording.current_ref()
        else:
            ref = store.ref(project, run or "") if SLUG.fullmatch(project) and SLUG.fullmatch(run or "") else None
        if ref is None:
            return _error("That run does not exist", 404)
        path = store.path(ref, f"inputs/{uid}/{field}/{shot_id}.jpg")
    except PathError:
        return _error("That photo is not available", 404)
    if not path.is_file():
        return _error("That photo is not available", 404)
    if part is None:
        return FileResponse(path, media_type="image/jpeg", headers=_NO_STORE)
    found = engine.shot_frame(ref, uid, field, shot_id)
    if found is None:
        return _error("Not available", 404)
    _, image = found
    from workbench.reader import ReadError
    from workbench.reader.crop import crop_region, pillow_available

    if not pillow_available():
        return _error("Not available", 404)
    try:
        body = crop_region(path.read_bytes(), image.frame, image.screen_box, image.preset)
    except ReadError:
        return _error("Not available", 404)
    return Response(body, media_type="image/jpeg", headers=_NO_STORE)
