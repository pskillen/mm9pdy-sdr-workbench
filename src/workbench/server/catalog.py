"""The catalog: everything a project author can use, read out of the code at request time.

Nothing here is a hand-kept list. The analysers come from their modules' own declarations
(`workbench.analysis.builtins.declared`), the test kinds and expression language from `tests_eval` and `project.expr`,
the timeline blocks and action kinds from the pydantic models in `project.schema`, the SDK from `inspect` on
`workbench.sdk`, and the results-file shape from `schemas/results-1.json`. `build()` is cached for the process because
none of it changes while the server runs.
"""

from __future__ import annotations

import inspect
import json
import re
import types
import typing
from functools import cache, cached_property
from typing import Annotated, Literal, get_args, get_origin

from pydantic import BaseModel

from workbench import markdown, screen_presets, sdk
from workbench.analysis import builtins, external, tests_eval
from workbench.project import expr, schema

DOC_LIMIT = 200_000
MODULE_PATH = re.compile(r"\b(?:[a-z_][a-z0-9_]*\.)+(?=[A-Za-z_])")
SENTENCE = re.compile(r"(.+?[.!?])(\s|$)", re.DOTALL)
PYTHON_TEST_DOC = "docs/reference/python-tests.md"
RESULTS_DOC = "docs/reference/results-file.md"
SECTIONS = (
    ("analysers", "Analysers"),
    ("tests", "Tests"),
    ("values", "Values a test can read"),
    ("blocks", "Timeline step blocks"),
    ("actions", "Action kinds"),
    ("screens", "Screen presets"),
    ("sdk", "SDK helpers"),
    ("results", "Results-file format"),
)


def first_sentence(text: str | None, limit: int = 240) -> str:
    """The first sentence of a docstring's first paragraph, on one line."""
    paragraph = " ".join((inspect.cleandoc(text or "").split("\n\n")[0]).split())
    found = SENTENCE.match(paragraph)
    sentence = found.group(1) if found else paragraph
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


# -- 1. analysers ---------------------------------------------------------------------------------------------------


def _analysers() -> list[dict]:
    rows = []
    for row in builtins.declared():
        sidecar = builtins.FOLDER / f"{row['name']}.md"
        text = sidecar.read_text(encoding="utf-8")[:DOC_LIMIT] if sidecar.is_file() else ""
        rows.append(
            {
                **row,
                "scope_word": builtins.SCOPE_WORDS[row["scope"]],
                "doc_html": markdown.render(text) if text else None,
            }
        )
    return rows


# -- 2. tests and 3. values -----------------------------------------------------------------------------------------


def _model_for(kind: str) -> type[BaseModel]:
    for model in typing.get_args(typing.get_args(schema.Test)[0]):
        if model.model_fields["kind"].annotation.__args__ == (kind,):
            return model
    raise LookupError(kind)


def _tests() -> dict:
    return {
        "kinds": [
            {"kind": kind, "meaning": meaning, "fields": _fields(_model_for(kind), skip=("kind",))}
            for kind, meaning in tests_eval.KINDS.items()
        ],
        "grammar": [{"rule": rule, "text": text} for rule, text in expr.GRAMMAR],
        "operators": list(expr.OPS),
        "literals": [{"kind": kind, "text": text} for kind, text in expr.LITERALS],
        "functions": [{"name": name, "text": text} for name, text in expr.FUNCTIONS.items()],
        "rules": list(expr.RULES),
        "examples": list(expr.EXAMPLES),
        "python_contract": {
            "text": first_sentence(sdk.run.__doc__, 600),
            "signature": "check(keyup, run)",
            "doc": PYTHON_TEST_DOC,
        },
    }


def _values(analysers: list[dict]) -> dict:
    spaces = [{"name": f"{root}.<name>", "meaning": expr.ROOT_MEANING[root]} for root in expr.ROOTS]
    spaces += [{"name": name, "meaning": meaning} for name, meaning in tests_eval.NAME_ROOTS.items()]
    refs = [
        {
            "ref": f"{row['name']}.{item['name']}",
            "analyser": row["name"],
            "unit": item["unit"],
            "meaning": item["meaning"],
            "when": item.get("when"),
        }
        for row in analysers
        for item in row["values"]
    ]
    return {"namespaces": spaces, "refs": refs, "doc": "docs/reference/expressions.md"}


# -- 4. timeline blocks and 5. action kinds ------------------------------------------------------------------------


def _type(annotation, depth: int = 0) -> str:
    """A plain-words name for a field's type."""
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Annotated:
        return _type(args[0], depth)
    if origin is Literal:
        return " | ".join(json.dumps(item) for item in args)
    if origin in (typing.Union, types.UnionType):
        parts: list[str] = []
        for item in args:
            if item is not type(None) and (name := _type(item, depth)) not in parts:
                parts.append(name)
        return " | ".join(parts)
    if origin is list:
        return f"list of {_type(args[0], depth)}"
    if origin is tuple:
        return "[" + ", ".join(_type(item, depth) for item in args) + "]"
    if origin is dict:
        return f"map of {_type(args[0], depth)} to {_type(args[1], depth)}"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        inner = ", ".join(f"{name}: {_type(field.annotation, depth + 1)}" for name, field in _named(annotation))
        return "{" + inner + "}" if depth < 2 else "object"
    return {str: "text", int: "number", float: "number", bool: "true or false", object: "any value"}.get(
        annotation, str(annotation)
    )


def _named(model: type[BaseModel]):
    for name, field in model.model_fields.items():
        yield field.alias or name, field


def _fields(model: type[BaseModel], skip: tuple[str, ...] = ()) -> list[dict]:
    rows = []
    for name, field in _named(model):
        if name in skip:
            continue
        row = {"name": name, "required": field.is_required(), "type": _type(field.annotation)}
        if not field.is_required() and not field.default_factory and field.default is not None:
            row["default"] = field.default
        rows.append(row)
    return rows


def _blocks() -> list[dict]:
    found = {}
    for model in typing.get_args(typing.get_args(schema.Step)[0]):
        (name,) = get_args(model.model_fields["block"].annotation)
        found[name] = model
    return [
        {
            "name": name,
            "meaning": first_sentence(found[name].__doc__),
            "fields": _fields(found[name], skip=("block",)),
        }
        for name in schema.BLOCKS
    ]


def _actions() -> dict:
    return {
        "kinds": [{"kind": kind, "meaning": meaning} for kind, meaning in schema.ACTION_KINDS.items()],
        "fields": _fields(schema.Action),
        "results_fields": _fields(schema.ActionResults),
        "placeholders": list(schema.PLACEHOLDERS),
    }


# -- 5b. Screen presets ----------------------------------------------------------------------------------------------


def _screens() -> dict:
    types_ = get_args(schema.InputField.model_fields["type"].annotation)
    presets = []
    for ref, preset in screen_presets.builtin_presets().items():
        rows = preset.rows
        presets.append(
            {
                "ref": ref,
                "label": preset.label,
                "size": preset.size,
                "rows": rows.count if rows else None,
                "max_chars": rows.max_chars if rows else None,
                "hint": preset.hint or "",
                "ignore": [{"name": item.name, "box": item.box.model_dump()} for item in preset.ignore],
                "regions": [{"name": item.name, "box": item.box.model_dump()} for item in preset.regions],
                "row_boxes": _row_boxes(preset),
                "badge_boxes": _badge_boxes(preset),
                "text_x": rows.text_x if rows else None,
            }
        )
    return {
        "field_types": [{"type": name, "meaning": schema.INPUT_FIELD_TYPES.get(name, "")} for name in types_],
        "preset_fields": _fields(schema.ScreenPreset),
        "presets": presets,
        "doc": "docs/reference/screen-presets.md",
    }


def _row_boxes(preset) -> list[list[int]]:
    """Where each log row sits, for the picture: the width of the region the rows sit in, from `first_y` in steps of
    `pitch`."""
    rows = preset.rows
    if rows is None:
        return []
    box = (screen_presets.rows_region(preset) or preset.regions[0]).box
    height = rows.height or rows.pitch
    return [[box.x, rows.first_y + index * rows.pitch, box.w, height] for index in range(rows.count)]


def _badge_boxes(preset) -> list[list[int]]:
    """The badge's box in each row, in screen pixels (its own box counted from the row's top-left), for the picture."""
    rows = preset.rows
    if rows is None or rows.badge is None:
        return []
    region = (screen_presets.rows_region(preset) or preset.regions[0]).box
    box = rows.badge.box.model_dump() if rows.badge.box else [0, 0, rows.badge.box_w, rows.height or rows.pitch]
    return [
        [region.x + box[0], rows.first_y + index * rows.pitch + box[1], box[2], box[3]] for index in range(rows.count)
    ]


# -- 6. SDK ---------------------------------------------------------------------------------------------------------


def _signature(thing) -> str | None:
    """`(a: int, b: str = 'x') -> dict` as the source reads: annotations evaluated, and module paths dropped
    (`Sequence[Keyup]`, not `collections.abc.Sequence[workbench.sdk.types.Keyup]`)."""
    try:
        text = str(inspect.signature(thing, eval_str=True))
    except NameError:  # an annotation that only exists for the type checker
        text = str(inspect.signature(thing))
    except (TypeError, ValueError):
        return None
    return MODULE_PATH.sub("", text)


def _members(cls: type) -> list[dict]:
    rows = []
    for name, member in inspect.getmembers(cls):
        if name.startswith("_"):
            continue
        raw = inspect.getattr_static(cls, name)
        if isinstance(raw, property | cached_property):
            doc = raw.fget.__doc__ if isinstance(raw, property) else raw.func.__doc__
            rows.append({"name": name, "kind": "property", "signature": None, "summary": first_sentence(doc)})
        elif inspect.isfunction(member):
            rows.append(
                {
                    "name": name,
                    "kind": "method",
                    "signature": _signature(member).replace("(self, ", "(").replace("(self)", "()"),
                    "summary": first_sentence(member.__doc__),
                }
            )
    return rows


def _sdk() -> list[dict]:
    rows = []
    for name in sdk.__all__:
        item = getattr(sdk, name)
        if inspect.ismodule(item):
            members = [
                {"name": key, "kind": "function", "signature": _signature(fn), "summary": first_sentence(fn.__doc__)}
                for key, fn in inspect.getmembers(item, inspect.isfunction)
                if not key.startswith("_") and fn.__module__ == item.__name__
            ]
            rows.append(
                {
                    "name": name,
                    "kind": "module",
                    "signature": None,
                    "summary": first_sentence(item.__doc__),
                    "members": members,
                }
            )
        elif inspect.isclass(item):
            is_data = hasattr(item, "__dataclass_fields__")
            fields = [key for key in item.__dataclass_fields__ if not key.startswith("_")] if is_data else []
            rows.append(
                {
                    "name": name,
                    "kind": "class",
                    "signature": None if is_data else _signature(item),
                    "summary": first_sentence(item.__doc__),
                    "fields": fields,
                    "members": _members(item),
                }
            )
        else:
            rows.append(
                {
                    "name": name,
                    "kind": "function",
                    "signature": _signature(item),
                    "summary": first_sentence(item.__doc__),
                }
            )
    return sorted(rows, key=lambda row: (row["kind"] == "module", row["name"]))


# -- 7. the results file --------------------------------------------------------------------------------------------


def _json_type(node: dict) -> str:
    if "const" in node:
        return json.dumps(node["const"])
    if "enum" in node:
        return " | ".join(json.dumps(item) for item in node["enum"])
    kind = node.get("type")
    if isinstance(kind, list):
        return " | ".join(kind)
    if kind == "array":
        return f"list of {_json_type(node.get('items', {}))}" if node.get("items") else "list"
    return kind or "any value"


def _shape(node: dict) -> list[dict]:
    """The properties of an object schema, or of the items of an array schema."""
    node = node.get("items", node)
    required = set(node.get("required", ()))
    return [
        {"name": name, "required": name in required, "type": _json_type(child)}
        for name, child in node.get("properties", {}).items()
    ]


def _results() -> dict:
    document = json.loads(external.SCHEMA_FILE.read_text(encoding="utf-8"))
    required = set(document.get("required", ()))
    keys = []
    for name, node in document["properties"].items():
        row = {
            "name": name,
            "required": name in required,
            "type": _json_type(node),
            "meaning": external.FIELD_MEANING.get(name, ""),
        }
        nested = _shape(node) if node.get("type") in ("object", "array") else []
        if nested and name != "values":
            row["shape"] = nested
        keys.append(row)
    return {
        "id": document["$id"],
        "title": document["title"],
        "keys": keys,
        "limits": {"file_bytes": external.FILE_BYTES, "files": external.FILES_MAX},
        "download": "/api/catalog/results-schema.json",
        "doc": RESULTS_DOC,
    }


def results_schema_text() -> str:
    return external.SCHEMA_FILE.read_text(encoding="utf-8")


# -- the whole document ---------------------------------------------------------------------------------------------


@cache
def build() -> dict:
    analysers = _analysers()
    return {
        "sections": [{"id": key, "title": title} for key, title in SECTIONS],
        "analysers": analysers,
        "tests": _tests(),
        "values": _values(analysers),
        "blocks": _blocks(),
        "actions": _actions(),
        "screens": _screens(),
        "sdk": _sdk(),
        "results": _results(),
    }
