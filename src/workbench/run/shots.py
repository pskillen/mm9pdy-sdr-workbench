"""The shots of a run's `screen-log` fields: drafts held on the server, and the engine methods that change them.

Mixed into `RunEngine` (workbench.run.engine), which owns the lock and the run. Every method here that changes a
draft runs under `self._lock`, writes `draft.json` and publishes the `screens` state part. A read never runs under the
lock: it is queued to the reader lane once the lock is released. Photos are only ever deleted by Undo last and Clear.
See docs/features/screen-logs/README.md.
"""

from __future__ import annotations

import json
import os
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from workbench.reader import ShotImage
from workbench.run.screens import READING, Draft, DraftError, Shot, has_badges, merge
from workbench.screen_presets import PresetError, resolve_preset
from workbench.store.paths import PathError

MAX_RUN_SHOTS = 400
_FINISHED = "This step is finished. The photo was kept in the run folder."
_NOT_STARTED = "This step has not started yet."


def _crop_available(preset) -> bool:
    from workbench.reader.crop import pillow_available

    if not pillow_available():
        return False
    return any(item.name == "rows" for item in (preset.regions or []))


def _unnumbered(draft: Draft, preset) -> list[dict]:
    if not has_badges(preset):
        return []
    found = []
    for shot in draft.shots:
        for row in shot.rows:
            if type(row.get("badge")) is not int:
                found.append({"text": row["text"], "shot": shot.id})
    return found


def screen_fields(step) -> list:
    """The `screen-log` fields of an input step (an empty list for any other step)."""
    return [item for item in getattr(step, "fields", None) or [] if item.type == "screen-log"]


class ShotsMixin:
    # The engine provides `_lock`, `_run`, `store`, `hub`, `reader`, `reader_lane`, `_persist`.

    @staticmethod
    def _error(message: str, status: int = 409, **kw):
        from workbench.run.engine import RunError

        return RunError(message, status, **kw)

    def _folder(self, run, uid: str, field: str) -> Path:
        try:
            return self.store.path(run.ref, f"inputs/{uid}/{field}")
        except PathError:
            raise self._error("That step does not exist", 404) from None

    def _save_draft(self, run, draft: Draft) -> None:
        try:
            draft.save(self._folder(run, draft.uid, draft.field) / "draft.json")
        except OSError:
            raise self._error("Could not save to the run folder", 500) from None

    def _active_draft(self, uid: str, field: str):
        """The run and the open draft of the active step's field, or a refusal for a step that has moved on."""
        run = self._run
        if run is None or run.phase != "running" or run.cur is None or run.cur["uid"] != uid:
            raise self._error("That step is not active", stale=True)
        draft = run.drafts.get((uid, field))
        if draft is None or draft.state != "open":
            raise self._error("That step has no screens to change", 404)
        return run, draft

    # -- opening and closing drafts --

    def _open_drafts(self, run, step, inst: dict) -> None:
        for item in screen_fields(step):
            if item.screen in run.presets:
                run.drafts[(inst["uid"], item.name)] = Draft(inst["uid"], item.name, item.screen)

    def _shots_of(self, run, uid: str) -> int:
        return sum(len(d.shots) for (u, _), d in run.drafts.items() if u == uid and d.state == "open")

    def _close_drafts(self, run, uid: str | None, state: str, reason: str) -> None:
        """Close the open drafts of one step (of every step when `uid` is None). Photos are never touched."""
        for (u, _), draft in list(run.drafts.items()):
            if draft.state != "open" or (uid is not None and u != uid):
                continue
            draft.close(state, reason)
            if draft.shots:
                with suppress(Exception):  # the run is being left; a full disk must not stop that
                    self._save_draft(run, draft)
                run.screen_drafts.append(self._draft_record(draft))

    @staticmethod
    def _draft_record(draft: Draft) -> dict:
        found = {
            "step_uid": draft.uid,
            "field": draft.field,
            "state": draft.state,
            "shots": [item.id for item in draft.shots],
        }
        if draft.reason:
            found["reason"] = draft.reason
        return found

    def _submit_drafts(self, run, uid: str) -> dict:
        """The step is answered: close its drafts as submitted and return what the input entry keeps of them."""
        kept = {}
        for (u, name), draft in run.drafts.items():
            if u != uid or draft.state != "open":
                continue
            draft.close("submitted")
            if draft.shots:
                kept[name] = draft.summary()
                with suppress(Exception):
                    self._save_draft(run, draft)
                run.screen_drafts.append(self._draft_record(draft))
        return kept

    def screen_rev(self, uid: str, field: str) -> int | None:
        """The revision of the open draft a submit is made against (None when the field has no draft)."""
        draft = self._run.drafts.get((uid, field)) if self._run is not None else None
        return draft.rev if draft is not None and draft.state == "open" else None

    # -- the state part --

    def _screens_view(self, run) -> dict | None:
        if run is None or run.cur is None:
            return None
        uid = run.cur["uid"]
        step = run.step(run.cur["step_id"])
        fields = {}
        for item in screen_fields(step):
            draft = run.drafts.get((uid, item.name))
            if draft is not None and draft.state == "open":
                fields[item.name] = self._field_view(run, draft)
        if not fields:
            return None
        return {"run": f"{run.ref.project}/{run.ref.id}", "uid": uid, "fields": fields}

    def _field_view(self, run, draft: Draft) -> dict:
        preset = run.presets[draft.screen]
        rows, gaps, text = merge(draft, preset)
        reader = self.reader
        return {
            "screen": {
                "ref": draft.screen,
                "size": list(preset.size),
                "ignore": [item.model_dump(mode="json") for item in preset.ignore],
                "regions": [item.model_dump(mode="json") for item in preset.regions],
                "rows": preset.rows.model_dump(mode="json", exclude_none=True) if preset.rows is not None else None,
            },
            "rev": draft.rev,
            "shots": [self._shot_view(draft, item) for item in draft.shots],
            "rows": rows,
            "gaps": gaps,
            "reading": sum(1 for item in draft.shots if item.state == READING),
            "text": text,
            "plain": draft.plain,
            "plain_rev": draft.plain_rev,
            "dropped": sorted(badge for badge, item in draft.edits.items() if item.get("dropped")),
            "dropped_rows": [
                {"badge": badge, "rev": item["rev"]}
                for badge, item in sorted(draft.edits.items())
                if item.get("dropped")
            ],
            "unnumbered": _unnumbered(draft, preset),
            "reader": {
                "engine": reader.name,
                "label": reader.label,
                "problem": reader.problem(),
                "sends_photos": reader.sends_photos,
            },
            "crop": _crop_available(preset),
        }

    @staticmethod
    def _shot_view(draft: Draft, shot: Shot) -> dict:
        found = shot.to_dict()
        found["url"] = f"/api/runs/current/inputs/{quote(draft.uid, safe='')}/{draft.field}/{shot.id}.jpg"
        return found

    def _publish_screens(self, run) -> None:
        self.hub.publish_state("screens", self._screens_view(run))

    def _changed_draft(self, run, draft: Draft) -> dict:
        """Save a draft that changed, publish it and return its field view."""
        self._save_draft(run, draft)
        self._publish_screens(run)
        return self._field_view(run, draft)

    # -- the routes' side --

    def shot_target(self, uid: str, field: str):
        """The run a photo for this step and field would go in. Raises when it could belong to nothing. The step need
        not be the active one: a photo for a finished step is kept as an orphan."""
        with self._lock:
            run = self._run
            if run is None:
                raise self._error("There is no run to add a screen to", stale=True)
            inst = next((item for item in run.steps if item["uid"] == uid), None)
            if inst is None or not any(item.name == field for item in screen_fields(run.step(inst["step_id"]))):
                raise self._error("That step has no screen log with that name", 404)
            return run.ref

    def add_shot(self, uid: str, field: str, temp: Path, meta: dict) -> dict:
        """Take a photo already written to `temp` (in the run folder). Returns `{"shot", "rev", "repeat"}`. A photo for
        a step that is no longer active is kept under `orphans/` and refused with `kept`."""
        job = None
        with self._lock:
            run = self._run
            self.shot_target(uid, field)
            folder = self._folder(run, uid, field)
            inst = next((item for item in run.steps if item["uid"] == uid), None)
            if not (run.phase == "running" and run.cur is not None and run.cur["uid"] == uid):
                if inst is not None and inst.get("status") == "pending":
                    temp.unlink(missing_ok=True)
                    raise self._error(_NOT_STARTED, stale=True)
                self._keep_orphan(run, uid, field, temp, meta, folder)
            draft = run.drafts.get((uid, field))
            if draft is None or draft.state != "open":
                raise self._error("This screen layout is not available", 409)
            found = draft.by_client(meta["client_id"])
            if found is not None:  # the page sent it again: it is the same photo
                temp.unlink(missing_ok=True)
                return {"shot": self._shot_view(draft, found), "rev": draft.rev, "repeat": True}
            if sum(len(item.shots) for item in run.drafts.values()) >= MAX_RUN_SHOTS:
                raise self._error(
                    f"This run has {MAX_RUN_SHOTS} screens, the most it keeps. Submit or clear some first"
                )
            try:
                shot = draft.add_shot(
                    meta["client_id"],
                    datetime.now(UTC).isoformat(),
                    meta["device"],
                    meta["frame"],
                    meta["screen_box"],
                    meta["zoom"],
                    meta["bytes"],
                )
            except DraftError as error:
                raise self._error(str(error), error.status) from None
            target = folder / f"{shot.id}.jpg"
            try:
                os.replace(temp, target)
                target.chmod(0o444)
            except OSError:
                draft.drop_last()
                raise self._error("Could not save the photo in the run folder", 500) from None
            problem = self.reader.problem()
            if problem is None:
                shot.state = READING
                job = (run.ref, uid, field, shot.id)
            elif self.reader.name != "off":
                shot.state = "failed"
                shot.error = problem if problem.startswith("Not read") else f"Not read: {problem}"
            self._save_draft(run, draft)
            self._publish_screens(run)
            found = {"shot": self._shot_view(draft, shot), "rev": draft.rev, "repeat": False}
        self._queue(job)
        return found

    def _keep_orphan(self, run, uid: str, field: str, temp: Path, meta: dict, folder: Path) -> None:
        """A photo for a step that has finished: keep it where it would have gone, and say so."""
        client = meta["client_id"]
        known = any(
            item["step_uid"] == uid and item["field"] == field and item["client_id"] == client
            for item in run.screen_orphans
        )
        if known:
            temp.unlink(missing_ok=True)
        else:
            target = folder / "orphans" / f"{client}.jpg"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(temp, target)
                target.chmod(0o444)
            except OSError:
                raise self._error("Could not save the photo in the run folder", 500) from None
            run.screen_orphans.append(
                {
                    "step_uid": uid,
                    "field": field,
                    "client_id": client,
                    "at": datetime.now(UTC).isoformat(),
                    "device": meta["device"],
                }
            )
            self._persist(run)
        raise self._error(_FINISHED, stale=True, extra={"kept": True})

    def undo_shot(self, uid: str, field: str) -> dict:
        """Remove the newest screen and its photo."""
        with self._lock:
            run, draft = self._active_draft(uid, field)
            try:
                gone = draft.drop_last()
            except DraftError as error:
                raise self._error(str(error), error.status) from None
            self._remove_files(run, draft, [gone])
            return self._changed_draft(run, draft)

    def clear_shots(self, uid: str, field: str, rev) -> dict:
        """Remove every screen and photo of the field, when `rev` is the draft's newest."""
        if type(rev) is not int:
            raise self._error("Say which version of the screens you saw", 400)
        with self._lock:
            run, draft = self._active_draft(uid, field)
            try:
                gone = draft.clear(rev)
            except DraftError as error:
                raise self._error(str(error), error.status) from None
            self._remove_files(run, draft, gone)
            return self._changed_draft(run, draft)

    def _remove_files(self, run, draft: Draft, shots: list[Shot]) -> None:
        folder = self._folder(run, draft.uid, draft.field)
        for item in shots:
            with suppress(OSError):
                (folder / f"{item.id}.jpg").unlink(missing_ok=True)

    def edit_rows(self, uid: str, field: str, body) -> dict:
        """One row edit `{badge, text, rev}`, or the whole text `{plain, rev}`."""
        body = body if isinstance(body, dict) else {}
        rev = body.get("rev")
        if type(rev) is not int:
            raise self._error("Say which version of the rows you saw", 400)
        with self._lock:
            run, draft = self._active_draft(uid, field)
            try:
                if "plain" in body:
                    if not isinstance(body["plain"], str):
                        raise DraftError("Send the text as a string", 400)
                    draft.set_plain(body["plain"], rev)
                elif "drop" in body:
                    draft.set_row_drop(body.get("badge"), bool(body["drop"]), rev, run.presets[draft.screen])
                else:
                    if not isinstance(body.get("text"), str):
                        raise DraftError("Send the row's text", 400)
                    draft.edit_row(body.get("badge"), body["text"], rev, run.presets[draft.screen])
            except DraftError as error:
                extra = {"row": error.row} if error.row else None
                raise self._error(str(error), error.status, extra=extra) from None
            return self._changed_draft(run, draft)

    def read_again(self, uid: str, field: str, shot_id: str) -> dict:
        problem = self.reader.problem()
        if problem is not None:
            raise self._error(problem)
        with self._lock:
            run, draft = self._active_draft(uid, field)
            if draft.shot(shot_id) is None:
                raise self._error("That screen is not there any more", 404)
            draft.mark(shot_id, READING)
            found = self._changed_draft(run, draft)
            job = (run.ref, uid, field, shot_id)
        self._queue(job)
        return found

    def _queue(self, job) -> None:
        if job is not None and self.reader_lane is not None:
            self.reader_lane.submit(*job)

    # -- the reader lane's side --

    def shot_source(self, ref, uid: str, field: str, shot_id: str):
        """What a read needs: a `ShotImage` without its bytes, and the photo's path. None when the run, the step or
        the shot has gone since the read was queued."""
        with self._lock:
            run = self._run
            draft = run.drafts.get((uid, field)) if run is not None and run.ref == ref else None
            shot = draft.shot(shot_id) if draft is not None else None
            if draft is None or shot is None or draft.state != "open" or shot.state != READING:
                return None
            image = ShotImage(b"", shot.frame, shot.screen_box, run.presets[draft.screen], shot.n)
            return image, self._folder(run, uid, field) / f"{shot_id}.jpg"

    def shot_file(self, ref, uid: str, field: str, shot_id: str) -> Path | None:
        with self._lock:
            run = self._run
            draft = run.drafts.get((uid, field)) if run is not None and run.ref == ref else None
            if draft is None or draft.shot(shot_id) is None:
                return None
            return self._folder(run, uid, field) / f"{shot_id}.jpg"

    def shot_frame(self, ref, uid: str, field: str, shot_id: str) -> tuple[Path, ShotImage] | None:
        """The photo path and a `ShotImage` for serving (full frame or a server crop)."""
        with self._lock:
            run = self._run
            draft = run.drafts.get((uid, field)) if run is not None and run.ref == ref else None
            shot = draft.shot(shot_id) if draft is not None else None
            if draft is not None and shot is not None:
                folder = self._folder(run, uid, field)
                path = folder / f"{shot_id}.jpg"
                if path.is_file():
                    image = ShotImage(b"", shot.frame, shot.screen_box, run.presets[draft.screen], shot.n)
                    return path, image
        return self._shot_frame_disk(ref, uid, field, shot_id)

    def _shot_frame_disk(self, ref, uid: str, field: str, shot_id: str) -> tuple[Path, ShotImage] | None:
        try:
            folder = self.store.path(ref, f"inputs/{uid}/{field}")
            path = folder / f"{shot_id}.jpg"
            if not path.is_file():
                return None
            draft = Draft.load(folder / "draft.json")
            shot = draft.shot(shot_id)
            if shot is None:
                return None
            preset = resolve_preset(draft.screen)
            return path, ShotImage(b"", shot.frame, shot.screen_box, preset, shot.n)
        except (PathError, OSError, ValueError, KeyError, TypeError, PresetError, json.JSONDecodeError):
            return None

    def shot_read(self, ref, uid: str, field: str, shot_id: str, reading, error: str | None) -> None:
        """A reader's answer. Dropped when the run, the step or the shot has gone meanwhile."""
        with self._lock:
            run = self._run
            draft = run.drafts.get((uid, field)) if run is not None and run.ref == ref else None
            shot = draft.shot(shot_id) if draft is not None else None
            if draft is None or shot is None or shot.state != READING:
                return
            if reading is not None:
                rows = [
                    {"badge": row.badge, "text": row.text, "doubt": list(row.doubt), "cut": row.cut}
                    for row in reading.rows
                ]
                draft.set_reading(shot_id, rows, reading.reader, None)
            else:
                draft.set_reading(shot_id, None, None, error)
            with suppress(Exception):
                self._save_draft(run, draft)
            if draft.state == "open":
                self._publish_screens(run)
