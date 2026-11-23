"""The draft of a screen-log field and how the readings of its shots merge into rows and text."""

import pytest

from workbench.project.schema import ScreenPreset
from workbench.run.screens import MAX_SHOTS, Draft, DraftError, abandon_open, merge
from workbench.screen_presets import resolve_preset

BADGED = resolve_preset("d890-list@1")
PLAIN = ScreenPreset.model_validate(
    {
        "label": "plain",
        "size": [160, 128],
        "regions": [{"name": "rows", "box": [0, 0, 160, 128]}],
        "rows": {"count": 4, "pitch": 20, "first_y": 0, "max_chars": 12},
    }
)


def row(badge, text, **kw):
    return {"badge": badge, "text": text, "doubt": [], "cut": False, **kw}


def draft_with(*readings, preset=BADGED):
    draft = Draft("log#1", "log", "d890-list@1")
    for index, rows in enumerate(readings, 1):
        shot = draft.add_shot(
            f"client-{index:04d}", "2026-11-23T10:00:00+00:00", "Phone", (1080, 1920), (0, 0, 8, 8), "2.0", 10
        )
        draft.set_reading(shot.id, rows, "fake", None)
    return draft


def test_rows_from_two_shots_come_out_in_badge_order():
    draft = draft_with([row(3, "c"), row(4, "d")], [row(1, "a"), row(2, "b")])
    rows, gaps, text = merge(draft, BADGED)
    assert [item["badge"] for item in rows] == [1, 2, 3, 4]
    assert gaps == []
    assert text == "1 a\n2 b\n3 c\n4 d"


def test_a_row_seen_in_two_shots_with_the_same_text_is_one_row():
    draft = draft_with([row(1, "a"), row(2, "b")], [row(2, "b"), row(3, "c")])
    rows, _, _ = merge(draft, BADGED)
    two = next(item for item in rows if item["badge"] == 2)
    assert two["seen"] == ["s01", "s02"] and two["choices"] is None
    assert [item["badge"] for item in rows] == [1, 2, 3]


def test_a_badge_read_two_ways_offers_both_and_shows_the_first():
    draft = draft_with([row(1, "P2 S0 done")], [row(1, "P2 SO done")])
    rows, _, text = merge(draft, BADGED)
    assert rows[0]["text"] == "P2 S0 done"
    assert rows[0]["choices"] == [{"text": "P2 S0 done", "from": ["s01"]}, {"text": "P2 SO done", "from": ["s02"]}]
    assert rows[0]["seen"] == ["s01", "s02"]
    assert text == "1 P2 S0 done"


def test_gaps_between_row_numbers_are_ranges():
    draft = draft_with([row(1, "a"), row(2, "b"), row(5, "e")], [row(7, "g"), row(21, "u")])
    _, gaps, _ = merge(draft, BADGED)
    assert gaps == [[3, 4], [6, 6], [8, 20]]


def test_edit_drop_restore_keeps_the_edit():
    draft = draft_with([row(1, "P2 SO done")])
    draft.edit_row(1, "P2 S0 done", 0, BADGED)
    draft.set_row_drop(1, True, 1, BADGED)
    assert merge(draft, BADGED)[0] == []
    draft.set_row_drop(1, False, 2, BADGED)
    rows, _, text = merge(draft, BADGED)
    assert rows[0]["text"] == "P2 S0 done" and rows[0]["edited"]
    assert text == "1 P2 S0 done"


def test_dropping_a_row_removes_it_from_rows_and_text_and_drop_false_restores_it():
    draft = draft_with([row(1, "a"), row(2, "b")])
    draft.set_row_drop(2, True, 0, BADGED)
    rows, gaps, text = merge(draft, BADGED)
    assert [item["badge"] for item in rows] == [1] and gaps == []
    assert text == "1 a"
    draft.set_row_drop(2, False, 1, BADGED)
    rows, _, text = merge(draft, BADGED)
    assert [item["badge"] for item in rows] == [1, 2] and text == "1 a\n2 b"


def test_an_owner_edit_wins_and_a_blank_edit_takes_it_back():
    draft = draft_with([row(1, "P2 SO done")])
    draft.edit_row(1, "P2 S0 done", 0, BADGED)
    rows, _, text = merge(draft, BADGED)
    assert (rows[0]["text"], rows[0]["edited"], rows[0]["rev"]) == ("P2 S0 done", True, 1)
    assert text == "1 P2 S0 done"
    draft.edit_row(1, "  ", 1, BADGED)
    rows, _, _ = merge(draft, BADGED)
    assert (rows[0]["text"], rows[0]["edited"], rows[0]["rev"]) == ("P2 SO done", False, 2)


def test_an_edit_for_a_badge_nobody_read_makes_a_row():
    draft = draft_with([row(1, "a"), row(3, "c")])
    draft.edit_row(2, "b", 0, BADGED)
    rows, gaps, _ = merge(draft, BADGED)
    assert [item["badge"] for item in rows] == [1, 2, 3] and gaps == []
    assert rows[1]["seen"] == []


def test_a_stale_row_edit_names_the_current_row():
    draft = draft_with([row(1, "a")])
    draft.edit_row(1, "A", 0, BADGED)
    with pytest.raises(DraftError) as error:
        draft.edit_row(1, "other", 0, BADGED)
    assert str(error.value) == "Changed on another device"
    assert error.value.row["text"] == "A" and error.value.row["rev"] == 1


def test_plain_text_wins_while_it_is_set():
    draft = draft_with([row(1, "a"), row(2, "b")])
    draft.set_plain("1 typed\n2 by hand  ", 0)
    assert merge(draft, BADGED)[2] == "1 typed\n2 by hand"
    with pytest.raises(DraftError):
        draft.set_plain("x", 0)  # a stale plain revision
    draft.set_plain("", 1)
    assert merge(draft, BADGED)[2] == "1 a\n2 b"


def test_cut_is_set_by_the_reader_or_when_the_row_reaches_max_chars():
    long = "x" * BADGED.rows.max_chars
    draft = draft_with([row(1, long), row(2, "short"), row(3, "c", cut=True)])
    rows, _, _ = merge(draft, BADGED)
    assert [item["cut"] for item in rows] == [True, False, True]


def test_without_row_numbers_shots_join_on_the_overlap_of_whole_lines():
    draft = draft_with(
        [row(None, "one"), row(None, "two"), row(None, "three")],
        [row(None, "two"), row(None, "three"), row(None, "four")],
        [row(None, "five")],
        preset=PLAIN,
    )
    rows, gaps, text = merge(draft, PLAIN)
    assert text == "one\ntwo\nthree\nfour\nfive"
    assert gaps == [] and [item["badge"] for item in rows] == [None] * 5
    assert rows[1]["seen"] == ["s01", "s02"]


def test_a_row_edit_needs_a_preset_with_row_numbers():
    draft = draft_with([row(None, "one")], preset=PLAIN)
    with pytest.raises(DraftError) as error:
        draft.edit_row(1, "x", 0, PLAIN)
    assert error.value.status == 400


def test_the_41st_screen_is_refused_and_the_ids_are_never_reused():
    draft = Draft("log#1", "log", "d890-list@1")
    for index in range(MAX_SHOTS):
        draft.add_shot(f"client-{index:04d}", "t", "", (1, 1), (0, 0, 1, 1), "1.0", 1)
    with pytest.raises(DraftError) as error:
        draft.add_shot("client-9999", "t", "", (1, 1), (0, 0, 1, 1), "1.0", 1)
    assert str(error.value) == "That is 40 screens: submit or clear first"
    assert draft.drop_last().id == "s40"
    assert draft.add_shot("client-again", "t", "", (1, 1), (0, 0, 1, 1), "1.0", 1).id == "s41"


def test_clear_needs_the_newest_revision_and_empties_everything():
    draft = draft_with([row(1, "a")])
    draft.edit_row(1, "A", 0, BADGED)
    with pytest.raises(DraftError) as error:
        draft.clear(draft.rev - 1)
    assert str(error.value) == "A new screen arrived; check it first"
    gone = draft.clear(draft.rev)
    assert [item.id for item in gone] == ["s01"]
    assert (draft.shots, draft.edits, draft.plain) == ([], {}, None)


def test_a_draft_survives_saving_and_loading(tmp_path):
    draft = draft_with([row(1, "a", doubt=[2])], [row(2, "b")])
    draft.edit_row(1, "A", 0, BADGED)
    draft.set_plain("x", 0)
    draft.save(tmp_path / "deep" / "draft.json")
    again = Draft.load(tmp_path / "deep" / "draft.json")
    assert again.to_dict() == draft.to_dict()
    assert merge(again, BADGED) == merge(draft, BADGED)


def test_rows_without_a_badge_number_are_not_in_the_merge():
    draft = draft_with([row(1, "a"), row(None, "unreadable status")])
    rows, _, text = merge(draft, BADGED)
    assert [item["badge"] for item in rows] == [1]
    assert text == "1 a"
    from workbench.run.shots import _unnumbered

    assert _unnumbered(draft, BADGED) == [{"text": "unreadable status", "shot": "s01"}]


def test_abandon_open_removes_stray_upload_part_files(tmp_path):
    folder = tmp_path / "log#1" / "log"
    folder.mkdir(parents=True)
    part = folder / ".upload-deadbeef.part"
    part.write_bytes(b"leftover")
    abandon_open(tmp_path)
    assert not part.exists()


def test_abandon_open_closes_drafts_and_fails_the_reads_that_never_came_back(tmp_path):
    draft = draft_with([row(1, "a")])
    waiting = draft.add_shot("client-0002", "t", "", (1, 1), (0, 0, 1, 1), "1.0", 1)
    draft.mark(waiting.id, "reading")
    draft.save(tmp_path / "log#1" / "log" / "draft.json")
    done = Draft("log#2", "log", "d890-list@1")
    done.close("submitted")
    done.save(tmp_path / "log#2" / "log" / "draft.json")
    closed = abandon_open(tmp_path)
    assert closed == [
        {
            "step_uid": "log#1",
            "field": "log",
            "state": "abandoned",
            "shots": ["s01", "s02"],
            "reason": "the workbench stopped",
        }
    ]
    again = Draft.load(tmp_path / "log#1" / "log" / "draft.json")
    assert again.state == "abandoned" and again.shots[1].state == "failed"
    assert again.shots[1].error == "Not read: the workbench restarted"
    assert abandon_open(tmp_path) == []
