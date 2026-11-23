"""The threshold expression language: grammar, evaluation, and a parser that cannot be made to run anything."""

import time

import pytest

from workbench.project import expr
from workbench.project.expr import ExprError, Missing, evaluate, parse, refs


def lookup_from(table):
    def lookup(parts):
        value = table
        for part in parts:
            if not isinstance(value, dict) or part not in value:
                return Missing(".".join(parts), "absent")
            value = value[part]
        return value

    return lookup


DATA = {
    "levels": {"rms_dev_audio_hz": 25.0, "peak_dev_hz": 120, "offset_hz": -300.0, "silent": False},
    "fsk2": {"crc_ok": True, "fields": {"seq": 7}, "text_stripped": "hello"},
    "tags": {"rate": 1200, "kind": "data"},
    "input": {"rx": "Good"},
}


def ev(text, data=DATA):
    return evaluate(parse(text), lookup_from(data))


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("levels.rms_dev_audio_hz >= 20", True),
        ("levels.rms_dev_audio_hz > 25", False),
        ("levels.rms_dev_audio_hz < 25.5", True),
        ("levels.rms_dev_audio_hz <= 25", True),
        ("levels.peak_dev_hz == 120", True),
        ("levels.peak_dev_hz == 120.0", True),
        ("levels.peak_dev_hz != 120", False),
        ("abs(levels.offset_hz) < 500", True),
        ("levels.offset_hz > -500", True),
        ("levels.offset_hz < -500", False),
        ("levels.silent == false", True),
        ("fsk2.crc_ok == true", True),
        ("fsk2.crc_ok == 1", False),  # a boolean is not the number 1
        ("fsk2.fields.seq == 7", True),
        ('input.rx == "Good"', True),
        ('input.rx != "Bad"', True),
        ('fsk2.text_stripped == "hel\\"lo"', False),
        ('tags.rate == 1200 and tags.kind == "data"', True),
        ("1e3 > 999", True),
        ("levels.peak_dev_hz >= levels.rms_dev_audio_hz", True),  # a ref on both sides
    ],
)
def test_every_operator_and_literal(text, want):
    assert ev(text) is want


def test_and_binds_tighter_than_or_and_parentheses_regroup():
    assert ev("1 == 2 and 1 == 2 or 1 == 1") is True  # (F and F) or T
    assert ev("1 == 1 or 1 == 2 and 1 == 2") is True  # T or (F and F)
    assert ev("(1 == 1 or 1 == 2) and 1 == 2") is False  # regrouped
    assert ev("1 == 2 and (1 == 1 or 1 == 1)") is False
    tree = parse("a.x == 1 or a.y == 2 and a.z == 3")
    assert isinstance(tree, expr.Or) and isinstance(tree.items[1], expr.And)


def test_refs_lists_each_name_once_in_order():
    tree = parse('levels.a >= 1 and (fsk2.fields.seq == 2 or levels.a < 9) and input.rx == "x"')
    assert refs(tree) == ["levels.a", "fsk2.fields.seq", "input.rx"]


def test_a_missing_ref_is_missing_with_its_name_and_reason():
    found = ev("fsk2.crc == 1")
    assert isinstance(found, Missing) and found.ref == "fsk2.crc"
    assert str(found) == "needs fsk2.crc; absent"
    assert isinstance(ev("nothing.here > 1"), Missing)


def test_a_definite_answer_beats_a_missing_one():
    assert ev("nothing.here > 1 and levels.peak_dev_hz > 9999") is False  # one part is False: the whole is
    assert isinstance(ev("nothing.here > 1 and levels.peak_dev_hz > 1"), Missing)
    assert ev("nothing.here > 1 or levels.peak_dev_hz > 1") is True
    assert isinstance(ev("nothing.here > 1 or levels.peak_dev_hz > 9999"), Missing)


def test_comparing_unlike_things_is_missing_not_a_crash():
    assert isinstance(ev('levels.peak_dev_hz > "high"'), Missing)
    assert isinstance(ev("input.rx < 3"), Missing)
    assert isinstance(ev("abs(input.rx) < 3"), Missing)  # abs() of text
    assert isinstance(ev("levels.silent > 0"), Missing)  # a boolean is not ordered against numbers
    assert ev('levels.peak_dev_hz == "120"') is False  # equality never coerces
    none = {"levels": {"x": None}}
    assert ev("levels.x == true", none) is False
    assert isinstance(ev("levels.x > 1", none), Missing)


@pytest.mark.parametrize(
    ("text", "position"),
    [
        ("levels.a >", 10),  # the expression ends too soon
        ("levels.a 5", 9),  # no operator
        ("levels.a == 1 levels.b == 2", 14),  # a missing and/or
        ("(levels.a == 1", 14),  # no closing bracket
        ("levels.a == 1)", 13),  # an extra bracket
        ("levels.a = 1", 9),  # a lone =
        ("levels..a == 1", 7),
        ('levels.a == "open', 12),
        ("", 0),
        ("   ", 0),
        ("levels.a == 1 and", 17),
        ("and == 1", 0),
        ("levels.a == -x", 13),
    ],
)
def test_syntax_errors_say_where(text, position):
    with pytest.raises(ExprError) as raised:
        parse(text)
    assert raised.value.position == position, str(raised.value)
    assert raised.value.caret().splitlines()[-1] == " " * min(position, 79) + "^"


def test_there_is_no_way_to_reach_python():
    hostile = [
        '__import__("os").system("true") == 0',
        "__import__('os') == 1",
        "levels.__class__ == 1",
        "levels.__dict__.x == 1",
        "x.y.__globals__ == 1",
        "_hidden.x == 1",
        "levels._private == 1",
        "open(1) == 1",
        "eval(1) == 1",
        "abs.__call__(1) == 1",
        "levels.a == [1]",
        "levels.a == {}",
        "levels.a == 1; import os",
        "levels.a == 1 if 1 else 2",
        "lambda: 1",
        "levels.a == `1`",
        "levels.a == 1 # comment",
        "levels.a == 0x10",
        "levels.a == 1_000",
        "levels.a == ٣",  # a non-ASCII digit
        "levélş.a == 1",
        "levels.a == f'{1}'",
        "levels.a == 'one'",  # single quotes are not strings here
    ]
    for text in hostile:
        with pytest.raises(ExprError):
            parse(text)
    # `exec` or `eval` as a bare name is only a dictionary key to look up, and a missing one.
    assert isinstance(ev("exec == 1"), Missing) and isinstance(ev("eval == 1"), Missing)
    # A dunder-looking key is just a missing key when it sits inside a quoted string: it is only ever data.
    assert ev('input.rx == "__class__"') is False


def test_a_ref_is_only_ever_a_dictionary_lookup():
    class Trap:
        def __getattr__(self, name):  # pragma: no cover - must never run
            raise AssertionError(f"attribute {name} was read")

    trap = Trap()

    def lookup(parts):
        return {"x": trap}.get(parts[0], Missing(".".join(parts), "absent"))

    assert isinstance(evaluate(parse("y.z == 1"), lookup), Missing)
    assert evaluate(parse("x == x"), lookup) is True  # compared as a plain object, never read from


def test_deep_nesting_is_refused_at_a_depth_and_never_recurses_to_a_crash():
    for depth in (expr.MAX_DEPTH, expr.MAX_DEPTH + 1, 120, 5000):
        text = "(" * depth + "1 == 1" + ")" * depth
        if depth <= expr.MAX_DEPTH:
            assert ev(text) is True
        else:
            with pytest.raises(ExprError):
                parse(text)
    with pytest.raises(ExprError):
        parse("abs(" * 40 + "levels.a" + ")" * 40 + " > 1")


def test_long_chains_are_flat_and_capped_by_size():
    many = " and ".join("1 == 1" for _ in range(25))
    assert ev(many) is True
    with pytest.raises(ExprError, match="Too long|Too many"):
        parse(" and ".join("1 == 1" for _ in range(400)))


def test_huge_numbers_and_long_strings_are_refused():
    for text in (
        "levels.a == " + "9" * 5000,
        "levels.a == " + "9" * 400 + ".0",
        "levels.a == 1e999",
        "levels.a == 1e99999999999999999999",
        "levels.a == " + "1" + "0" * 24,  # one over the number length cap
        'levels.a == "' + "x" * 5000 + '"',
        'levels.a == "' + "x" * (expr.MAX_STRING + 1) + '"',
        "levels.a == 1 " + " " * 600,
        "a" * 600 + ".b == 1",
        ".".join(["a"] * 50) + " == 1",
    ):
        with pytest.raises(ExprError):
            parse(text)
    assert ev("levels.peak_dev_hz < 1e300") is True
    assert ev('input.rx == "' + "x" * expr.MAX_STRING + '"') is False


def test_parsing_hostile_text_is_fast():
    started = time.monotonic()
    for text in ("(" * 400, "abs(" * 400, '"' * 400, "-" * 400, "1." * 200, "a." * 400, "\\" * 400):
        with pytest.raises(ExprError):
            parse(text)
    assert time.monotonic() - started < 1.0


def test_non_text_is_refused():
    for value in (None, 5, ["a"]):
        with pytest.raises(ExprError):
            parse(value)


def test_the_source_never_calls_eval():
    import ast
    import inspect

    called = {
        node.func.id
        for node in ast.walk(ast.parse(inspect.getsource(expr)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert not called & {"eval", "exec", "compile", "__import__", "getattr", "open"}


def test_catalog_examples_parse_and_name_real_analyser_values():
    from workbench.analysis import builtins

    declared = {f"{row['name']}.{item['name']}" for row in builtins.declared() for item in row["values"]}
    for example in expr.EXAMPLES:
        tree = parse(example)  # a broken example raises ExprError
        for ref in refs(tree):
            if ref.split(".")[0] in expr.ROOTS:
                continue
            assert ref in declared, f"{example!r} reads {ref}, which no analyser declares"
