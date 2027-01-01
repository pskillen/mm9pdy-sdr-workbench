from dataclasses import asdict

import pytest

from workbench.analysis.keyup_edits import (
    CaptureGrid,
    DetectedIdentity,
    EditError,
    KeyupEdits,
    SampleSpan,
    merge_keyups,
)
from workbench.analysis.stream import Detection, detect, gap_free_segments, window_keyup
from workbench.sdk.synthetic import tone_burst
from workbench.store.runs import RunStore

RATE = 100_000
# The cuts and file end are deliberately off the first segment's window grid.
SEGMENTS = ((0, 200_340), (200_340, 400_680), (400_680, 601_460))


def detection(*spans, threshold=10):
    rows = [window_keyup(n, segment, w0, w1, SEGMENTS, RATE) for n, (segment, w0, w1) in enumerate(spans, start=1)]
    return Detection(RATE, 0, threshold, 1, list(SEGMENTS), rows, total_samples=SEGMENTS[-1][1])


def test_mark_snaps_to_the_segment_grid_and_uses_both_gap_flags():
    det = detection()
    grid = CaptureGrid.from_detection(det)
    assert grid.segments == tuple(
        gap_free_segments(
            det.total_samples,
            RATE,
            [{"at_s": 2.1034, "missing_samples": 10_000}, {"at_s": 4.2068, "missing_samples": 10_000}],
        )
    )
    edits, first = KeyupEdits().mark(grid, 1.576, 2.0034)
    edits, middle = edits.mark(grid, 3.159, 3.397)
    edits, last = edits.mark(grid, 4.0068, 4.101)
    merged = merge_keyups(det, edits)
    assert first.span == SampleSpan(segment=0, start=158_000, stop=200_000)
    assert middle.span == SampleSpan(segment=1, start=316_340, stop=339_340)
    assert last.span == SampleSpan(segment=2, start=400_680, stop=409_680)
    assert [(k.segment, k.w0, k.w1, k.after_gap, k.near_gap) for k in merged.detection.keyups] == [
        (0, 158, 200, False, True),
        (1, 116, 139, True, True),
        (2, 0, 9, True, False),
    ]


@pytest.mark.parametrize(
    ("t0", "t1", "message"),
    [
        (0.5, 0.5, "Choose a start"),
        (float("nan"), 1, "Choose a start"),
        (0, float("inf"), "Choose a start"),
        (-0.001, 1, "Choose a start"),
        (1, 0.9, "Choose a start"),
        (6, 6.02, "outside the capture"),
        (2.001, 2.043, "crosses a recorder gap"),
        (3.1, 4.1, "crosses a recorder gap"),
        (0.011, 0.013, "whole 10 ms windows"),
        (5.9868, 6.0146, "whole 10 ms windows"),
    ],
)
def test_invalid_mark_endpoints(t0, t1, message):
    with pytest.raises(EditError, match=message):
        CaptureGrid(RATE, SEGMENTS).snap(t0, t1)


@pytest.mark.parametrize(
    ("span", "message"),
    [
        (SampleSpan(segment=3, start=601_000, stop=602_000), "outside its recorder segment"),
        (SampleSpan(segment=0, start=200_000, stop=201_000), "outside its recorder segment"),
        (SampleSpan(segment=1, start=201_000, stop=203_000), "window grid"),
    ],
)
def test_saved_bounds_must_still_fit_the_original_grid(span, message):
    with pytest.raises(EditError, match=message):
        CaptureGrid(RATE, SEGMENTS).keyup(1, span)


def test_marks_allow_touching_edges_and_check_other_spans_after_snapping():
    det = detection((0, 30, 60))
    grid = CaptureGrid.from_detection(det)
    edits, first = KeyupEdits().mark(grid, 0.1, 0.301)
    edits, second = edits.mark(grid, 0.599, 0.8)
    covering, _ = edits.mark(grid, 0.1, 0.306, manual_id=first.id)
    assert [row.n for row in merge_keyups(det, covering).detection.keyups] == [2, 3]
    with pytest.raises(EditError, match="overlaps a manual key-up"):
        edits.mark(grid, 0.794, 0.9)
    with pytest.raises(EditError, match="overlaps a manual key-up"):
        edits.mark(grid, 0.7, 0.9, manual_id=first.id)
    edits, moved = edits.mark(grid, 0.6051, 0.81, manual_id=second.id)
    assert moved.id == second.id and moved.span != second.span
    assert edits.manual == (first, moved)


def test_numbering_retains_raw_range_and_manual_ids_across_a_detector_change():
    raw = detection((0, 10, 20), (0, 70, 90))
    grid = CaptureGrid.from_detection(raw)
    no_edits = merge_keyups(raw, KeyupEdits())
    assert no_edits.detection is raw
    anchors = no_edits.identities
    edits, late = KeyupEdits().mark(grid, 1, 1.1)
    edits, early = edits.mark(grid, 0.4, 0.5)
    edits = edits.choose(early.identity, "nxdn").choose(anchors[2], "p25")
    original = merge_keyups(raw, edits)
    assert [k.n for k in original.detection.keyups] == [1, 4, 2, 3]
    assert original.identities == {1: anchors[1], 2: anchors[2], 3: late.identity, 4: early.identity}
    assert {n: choice.analyser for n, choice in original.choices.items()} == {2: "p25", 4: "nxdn"}

    # A detector version finds a previously missed span, shifts the second row and adds another.
    changed = detection((0, 10, 20), (0, 39, 53), (0, 73, 91), (0, 120, 130))
    merged = merge_keyups(changed, edits)
    assert [k.n for k in merged.detection.keyups] == [1, 6, 3, 5, 4]
    assert merged.identities[1] == anchors[1]
    assert merged.identities[3] != anchors[2]
    assert merged.identities[6] == early.identity
    assert merged.choices[3].identity == anchors[2]
    assert merged.choices[6].analyser == "nxdn"
    assert "Automatic key-up #2 overlaps manual key-up #6" in merged.notices[0]
    assert "restore automatic detection" in merged.notices[0]
    assert [k.n for k in changed.keyups] == [1, 2, 3, 4]

    removed = edits.remove(early.identity)
    assert early.identity not in {choice.identity for choice in removed.choices}
    assert 2 in merge_keyups(changed, removed).identities


def test_real_threshold_change_suppresses_detection_and_leaves_its_choice_unapplied(tmp_path):
    iq = tmp_path / "iq.u8"
    rate = 240_000
    iq.write_bytes(tone_burst(1.0, 0.5, 0, 2500, 1000, fs=rate, seed=3))
    missed = detect(iq, rate, 50_000, threshold_db=100)
    found = detect(iq, rate, 50_000, threshold_db=10)
    assert not missed.keyups
    (detected,) = found.keyups
    anchor = DetectedIdentity(span=CaptureGrid.from_detection(found).span(detected))
    edits, saved = KeyupEdits().choose(anchor, "fm").mark(CaptureGrid.from_detection(missed), 0.6, 0.8)
    initial = merge_keyups(missed, edits)
    assert initial.identities == {1: saved.identity}
    merged = merge_keyups(found, edits)
    assert merged.identities == {2: saved.identity}
    assert merged.choices == {}
    assert len(merged.notices) == 2
    assert "could not be matched" in merged.notices[1]
    assert merge_keyups(found, edits.remove(saved.identity)).choices[1].analyser == "fm"


def test_exact_anchor_wins_and_fallback_does_not_use_number_or_ambiguous_matches():
    det = detection((0, 10, 30), (0, 50, 60))
    grid = CaptureGrid.from_detection(det)
    exact = DetectedIdentity(span=grid.span(det.keyups[0]))
    nearby = DetectedIdentity(span=SampleSpan(segment=0, start=11_000, stop=31_000))
    similar = DetectedIdentity(span=SampleSpan(segment=0, start=9_000, stop=29_000))
    wrong_segment = DetectedIdentity(span=SampleSpan(segment=1, start=50_000, stop=60_000))
    edits = KeyupEdits().choose(nearby, "nxdn").choose(similar, "p25").choose(wrong_segment, "fm")
    ambiguous = merge_keyups(det, edits)
    assert not ambiguous.choices
    assert len(ambiguous.notices) == 3
    merged = merge_keyups(det, edits.choose(exact, "m17"))
    assert merged.choices[1].identity == exact
    assert set(merged.choices) == {1}
    assert len(merged.notices) == 3
    half = DetectedIdentity(span=SampleSpan(segment=0, start=10_000, stop=50_000))
    assert not merge_keyups(det, KeyupEdits().choose(half, "fm")).choices


def test_versioned_block_persists_under_run_store_transaction_without_rewriting_old_revision(tmp_path):
    store = RunStore(tmp_path, 10**9)
    ref = store.create("test", "free", {})
    old_revision = ref.dir / "analysis" / "rev-1" / "summary.json"
    old_revision.parent.mkdir(parents=True)
    old_revision.write_bytes(b'{"rev":1,"keyups":[]}\n')
    old_bytes = old_revision.read_bytes()
    record = store.update(ref, analysis={"current_rev": 1})
    assert "keyup_edits" not in record
    grid = CaptureGrid(RATE, SEGMENTS)
    edits, saved = KeyupEdits.from_record(record).mark(grid, 0.4, 0.5)
    edits = edits.choose(saved.identity, "m17")
    detected = DetectedIdentity(span=grid.snap(0.8, 1.0))
    edits = edits.choose(detected, "p25")

    def publish(record):
        edits.write_to(record)
        record["analysis"]["current_rev"] = 2

    stored = store.modify(ref, publish)
    assert stored["analysis"]["current_rev"] == 2
    assert stored["keyup_edits"]["version"] == 1
    assert KeyupEdits.from_record(store.read(ref)) == edits
    assert old_revision.read_bytes() == old_bytes

    cleared = edits.choose(detected, None).remove(saved.identity)

    def failed_publish(record):
        cleared.write_to(record)
        record["analysis"]["current_rev"] = 3
        raise RuntimeError("Analysis failed")

    with pytest.raises(RuntimeError, match="Analysis failed"):
        store.modify(ref, failed_publish)
    assert store.read(ref) == stored
    assert "keyup_edits" not in store.modify(ref, cleared.write_to)
    assert old_revision.read_bytes() == old_bytes


@pytest.mark.parametrize("version", [None, 2, True, "1"])
def test_unknown_edit_format_is_rejected(version):
    with pytest.raises(EditError, match="unsupported key-up edits format"):
        KeyupEdits.from_record({"keyup_edits": {"version": version}})


def test_corrupt_saved_edits_are_rejected():
    block = {
        "version": 1,
        "choices": [{"identity": {"kind": "manual", "id": "missing"}, "analyser": "fm"}],
    }
    with pytest.raises(EditError, match="saved key-up edits are invalid"):
        KeyupEdits.from_record({"keyup_edits": block})


def test_legacy_bounds_recover_geometry_or_require_reanalysis():
    det = detection((1, 7, 25))
    grid = CaptureGrid.from_detection(det)
    (raw,) = det.keyups
    row = {"n": raw.n, "t0": round(raw.t0, 3), "t1": round(raw.t1, 3)}
    restored = grid.legacy_keyup(**row)
    assert asdict(restored) == asdict(raw)
    assert grid.span(restored) == grid.span(raw)
    for t0, t1 in [(2.074, 2.257), (1.99, 2.073), (5.987, 6.017), (0, float("inf")), ("0", 1)]:
        with pytest.raises(EditError, match="Re-analyse this run"):
            grid.legacy_keyup(raw.n, t0, t1)


def test_cover_five_detections_and_restore_when_moved_or_removed():
    raw = detection((0, 10, 20), (0, 30, 40), (0, 50, 60), (0, 70, 80), (0, 90, 100))
    grid = CaptureGrid.from_detection(raw)
    edits, manual = KeyupEdits().mark(grid, 0.15, 1.0)
    merged = merge_keyups(raw, edits)
    assert [row.n for row in merged.detection.keyups] == [6]
    assert len(merged.notices) == 5
    for number, notice in enumerate(merged.notices, 1):
        assert f"Automatic key-up #{number} overlaps manual key-up #6" in notice
        assert "Remove the overlapping manual spans to restore automatic detection on the next analysis." in notice
    moved, _ = edits.mark(grid, 0.3, 1.0, manual_id=manual.id)
    assert [row.n for row in merge_keyups(raw, moved).detection.keyups] == [1, 6]
    assert [row.n for row in merge_keyups(raw, edits.remove(manual.identity)).detection.keyups] == [1, 2, 3, 4, 5]


def test_explicit_m17_choice_overrides_off_on_one_row_only(tmp_path):
    import json

    from tests.fsk4_helpers import analyse_to, lab_capture, load
    from workbench.analysis.worker import analyse_keyup, analyse_run
    from workbench.server.routes_results import _analyser_menu

    manifest = {"analysers": {"m17": {"mode": "off"}, "dmr": {"mode": "detect"}}}
    folder = analyse_to(tmp_path, lab_capture(), manifest=manifest, export=False)
    menu = _analyser_menu(json.loads((folder / "run.json").read_text()))
    assert "m17" in menu["groups"]["Other built-ins"]
    assert "dmr" in menu["groups"]["Project analysers"]
    assert len(load(folder, "summary.json", 1)["keyups"]) > 1
    analyse_keyup(folder, 2, base_rev=1, number=2, analyser="m17", export=False)
    analyse_run(folder, 3, export=False)
    for rev in (2, 3):
        assert set(load(folder, "m17.json", rev)["keyups"]) == {"2"}
        assert load(folder, "summary.json", rev)["keyups"][1]["analyse_as"]["analyser"] == "m17"
    analyse_keyup(folder, 4, base_rev=3, number=2, analyser=None, export=False)
    assert not load(folder, "m17.json", 4)["keyups"]
    assert json.loads((folder / "run.json").read_text())["project_snapshot"]["manifest"] == manifest
