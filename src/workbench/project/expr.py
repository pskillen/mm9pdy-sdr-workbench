"""The threshold-test expression language: a tiny recursive-descent parser and an evaluator, with no `eval`.

```
levels.rms_dev_audio_hz >= 20 and levels.peak_dev_hz >= 100
abs(levels.offset_hz) < 500
fsk2.crc_ok == true and (tags.rate == 1200 or tags.rate == 700)
input.rx == "Good"
```

Grammar (`and` binds tighter than `or`; there is no arithmetic and no `not`):

    expr       = and_expr ("or" and_expr)*
    and_expr   = atom ("and" atom)*
    atom       = "(" expr ")" | operand OP operand
    operand    = NUMBER | STRING | "true" | "false" | REF | "abs" "(" operand ")"
    OP         = "==" | "!=" | "<" | "<=" | ">" | ">="
    NUMBER     = digits ["." digits] [e[+-]digits], with an optional leading "-"
    REF        = name ("." name)*     the first name is an analyser, `tags` or `input`

A REF is only ever looked up in dictionaries by key. Nothing here reaches an attribute, a builtin or a module, and a
name that starts with an underscore is a syntax error. The text, the nesting and the literals are all capped, so a
hostile expression is a plain `ExprError`, never a crash.

Evaluation is three-valued: a comparison is True, False or `Missing(ref, why)` (the value is not there). `and` is False
if any part is False, else Missing if any part is Missing; `or` is True if any part is True, else Missing if any part
is Missing. A Missing result is a test that could not judge (`unrated`), never a pass or a fail.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

MAX_CHARS = 500
MAX_TOKENS = 200
MAX_DEPTH = 16  # nested parentheses and abs() calls
MAX_STRING = 200
MAX_NUMBER_CHARS = 24
MAX_REF_PARTS = 8
OPS = ("==", "!=", "<=", ">=", "<", ">")
ROOTS = ("tags", "input")
# What the catalog page shows about the language, kept beside the parser. `tests_eval.make_lookup` is the resolver.
ROOT_MEANING = {
    "tags": "The tags in force when the key-up started, such as tags.rate. The tag must be declared under `tags`.",
    "input": "What was typed for the key-up by an input step, such as input.rx. An input step must ask for it.",
}
FUNCTIONS = {"abs": "abs(x) is the absolute value of a number, so abs(levels.offset_hz) < 500 allows either sign."}
LITERALS = (
    ("number", "12, -3, 0.5 or 1e3: finite, at most 24 characters."),
    ("text", 'In double quotes, such as "Good". \\" and \\\\ are the only escapes. At most 200 characters.'),
    ("flag", "true or false."),
)
RULES = (
    "and binds tighter than or; there is no arithmetic and no not (write x > 1 or x < -1).",
    "A comparison is true, false or missing; a missing value makes the test unrated, never a fail.",
    f"At most {MAX_CHARS} characters, nested {MAX_DEPTH} levels, names of {MAX_REF_PARTS} parts.",
)
# Every example is parsed by tests/test_expr.py, and its analyser names are checked against the declarations.
EXAMPLES = (
    "levels.rms_dev_audio_hz >= 20 and levels.peak_dev_hz >= 100",
    "abs(levels.offset_hz) < 500",
    "fsk2.crc_ok == true and (tags.rate == 1200 or tags.rate == 700)",
    'input.rx == "Good"',
)
GRAMMAR = (
    ("expr", 'and_expr ("or" and_expr)*'),
    ("and_expr", 'atom ("and" atom)*'),
    ("atom", '"(" expr ")" | operand OP operand'),
    ("operand", 'NUMBER | STRING | "true" | "false" | REF | "abs" "(" operand ")"'),
    ("OP", " | ".join(f'"{op}"' for op in OPS)),
    ("REF", 'name ("." name)*'),
)
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


class ExprError(ValueError):
    """A syntax or limit problem. `position` is the 0-based offset in the text; `caret()` shows it."""

    def __init__(self, message: str, position: int, text: str = ""):
        super().__init__(f"{message} (at character {position + 1})")
        self.message = message
        self.position = position
        self.text = text

    def caret(self) -> str:
        """The expression with a `^` under the offending character, for an error card."""
        shown = self.text[:80]
        return f"{shown}\n{' ' * min(self.position, 79)}^"


@dataclass(frozen=True)
class Missing:
    """A value the expression needs and could not get."""

    ref: str
    why: str

    def __str__(self) -> str:
        return f"needs {self.ref}; {self.why}"


@dataclass(frozen=True)
class Ref:
    parts: tuple[str, ...]

    @property
    def text(self) -> str:
        return ".".join(self.parts)


@dataclass(frozen=True)
class Lit:
    value: object  # float or int, str, bool


@dataclass(frozen=True)
class Abs:
    operand: object


@dataclass(frozen=True)
class Compare:
    op: str
    left: object
    right: object


@dataclass(frozen=True)
class And:
    items: tuple


@dataclass(frozen=True)
class Or:
    items: tuple


@dataclass(frozen=True)
class _Token:
    kind: str  # number, string, name, op, ( ) .
    text: str
    pos: int
    value: object = None


def _tokens(text: str) -> list[_Token]:
    if not isinstance(text, str):
        raise ExprError("An expression must be text", 0, "")
    if len(text) > MAX_CHARS:
        raise ExprError(f"Too long (at most {MAX_CHARS} characters)", MAX_CHARS, text)
    out: list[_Token] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if len(out) >= MAX_TOKENS:
            raise ExprError(f"Too many parts (at most {MAX_TOKENS})", i, text)
        if c.isascii() and c.isdigit():
            found = _NUMBER.match(text, i)
            assert found is not None
            raw = found.group()
            if len(raw) > MAX_NUMBER_CHARS:
                raise ExprError(f"That number is too long (at most {MAX_NUMBER_CHARS} characters)", i, text)
            number = float(raw)
            if not math.isfinite(number):
                raise ExprError("That number is too large", i, text)
            value = int(raw) if raw.isdigit() else number
            out.append(_Token("number", raw, i, value))
            i = found.end()
        elif c == '"':
            j, chars = i + 1, []
            while True:
                if j >= len(text):
                    raise ExprError("This text has no closing quote", i, text)
                if text[j] == "\\" and j + 1 < len(text) and text[j + 1] in '"\\':
                    chars.append(text[j + 1])
                    j += 2
                    continue
                if text[j] == '"':
                    break
                chars.append(text[j])
                j += 1
            if len(chars) > MAX_STRING:
                raise ExprError(f"This text is too long (at most {MAX_STRING} characters)", i, text)
            out.append(_Token("string", text[i : j + 1], i, "".join(chars)))
            i = j + 1
        elif c.isascii() and (c.isalpha() or c == "_"):
            j = i
            while j < len(text) and text[j].isascii() and (text[j].isalnum() or text[j] == "_"):
                j += 1
            out.append(_Token("name", text[i:j], i))
            i = j
        elif text.startswith(("==", "!=", "<=", ">="), i):
            out.append(_Token("op", text[i : i + 2], i))
            i += 2
        elif c in "<>":
            out.append(_Token("op", c, i))
            i += 1
        elif c in "().-":
            out.append(_Token(c, c, i))
            i += 1
        else:
            raise ExprError(f"Unexpected {c!r}", i, text)
    return out


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = _tokens(text)
        self.i = 0

    def peek(self) -> _Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self) -> _Token:
        token = self.peek()
        if token is None:
            raise ExprError("The expression ends too soon", len(self.text), self.text)
        self.i += 1
        return token

    def fail(self, message: str, token: _Token | None = None):
        raise ExprError(message, token.pos if token else len(self.text), self.text)

    def word(self, token: _Token | None, word: str) -> bool:
        return token is not None and token.kind == "name" and token.text == word

    def expr(self, depth: int):
        if depth > MAX_DEPTH:
            self.fail(f"Nested too deeply (at most {MAX_DEPTH} levels)", self.peek())
        items = [self.and_expr(depth)]
        while self.word(self.peek(), "or"):
            self.take()
            items.append(self.and_expr(depth))
        return items[0] if len(items) == 1 else Or(tuple(items))

    def and_expr(self, depth: int):
        items = [self.atom(depth)]
        while self.word(self.peek(), "and"):
            self.take()
            items.append(self.atom(depth))
        return items[0] if len(items) == 1 else And(tuple(items))

    def atom(self, depth: int):
        token = self.peek()
        if token is not None and token.kind == "(":
            self.take()
            inner = self.expr(depth + 1)
            closing = self.peek()
            if closing is None or closing.kind != ")":
                self.fail("Missing a closing )", closing)
            self.take()
            return inner
        left = self.operand(depth)
        op = self.peek()
        if op is None or op.kind != "op":
            self.fail("Expected one of == != < <= > >=", op)
        self.take()
        return Compare(op.text, left, self.operand(depth))

    def operand(self, depth: int):
        token = self.take()
        if token.kind == "-":
            digits = self.take()
            if digits.kind != "number":
                self.fail("A minus sign goes before a number", digits)
            return Lit(-digits.value)
        if token.kind == "number" or token.kind == "string":
            return Lit(token.value)
        if token.kind != "name":
            self.fail("Expected a value, a name or abs(...)", token)
        if token.text in ("true", "false"):
            return Lit(token.text == "true")
        if token.text in ("and", "or"):
            self.fail(f"Expected a value, not {token.text!r}", token)
        following = self.peek()
        if following is not None and following.kind == "(":
            if token.text != "abs":
                self.fail(f"There is no function {token.text!r}; only abs() exists", token)
            if depth + 1 > MAX_DEPTH:
                self.fail(f"Nested too deeply (at most {MAX_DEPTH} levels)", following)
            self.take()
            inner = self.operand(depth + 1)
            closing = self.peek()
            if closing is None or closing.kind != ")":
                self.fail("Missing a closing ) after abs(", closing)
            self.take()
            return Abs(inner)
        return self.ref(token)

    def ref(self, first: _Token) -> Ref:
        parts = [first.text]
        while self.peek() is not None and self.peek().kind == ".":
            self.take()
            nxt = self.take()
            if nxt.kind == "number" and nxt.text.isdigit():
                parts.append(nxt.text)  # a list index such as fsk2.fields.0
            elif nxt.kind == "name":
                parts.append(nxt.text)
            else:
                self.fail("Expected a name after the dot", nxt)
            if len(parts) > MAX_REF_PARTS:
                self.fail(f"A name may have at most {MAX_REF_PARTS} parts", nxt)
        for part in parts:
            if part.startswith("_"):
                self.fail(f"{part!r}: names cannot start with an underscore", first)
        return Ref(tuple(parts))


def parse(text: str):
    """Parse an expression to an AST (`Compare`, `And`, `Or`). Raises ExprError, with the text and position."""
    parser = _Parser(text)
    if not parser.tokens:
        raise ExprError("The expression is empty", 0, text)
    tree = parser.expr(0)
    extra = parser.peek()
    if extra is not None:
        parser.fail(f"Unexpected {extra.text!r}; join comparisons with `and` or `or`", extra)
    return tree


def refs(tree) -> list[str]:
    """Every ref in the expression as dotted text, in order, once each."""
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, Ref):
            if node.text not in found:
                found.append(node.text)
        elif isinstance(node, Compare):
            walk(node.left)
            walk(node.right)
        elif isinstance(node, Abs):
            walk(node.operand)
        elif isinstance(node, And | Or):
            for item in node.items:
                walk(item)

    walk(tree)
    return found


Lookup = Callable[[tuple[str, ...]], object]  # returns the value, or a `Missing`


def _number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _operand(node, lookup: Lookup):
    if isinstance(node, Lit):
        return node.value
    if isinstance(node, Ref):
        return lookup(node.parts)
    value = _operand(node.operand, lookup)
    if isinstance(value, Missing):
        return value
    if not _number(value):
        return Missing(_describe(node.operand), "abs() needs a number")
    return abs(value)


def _describe(node) -> str:
    return node.text if isinstance(node, Ref) else "a value"


def _compare(node: Compare, lookup: Lookup):
    left, right = _operand(node.left, lookup), _operand(node.right, lookup)
    for side in (left, right):
        if isinstance(side, Missing):
            return side
    if node.op in ("==", "!="):
        same = left == right and type(left) is type(right) or (_number(left) and _number(right) and left == right)
        return same if node.op == "==" else not same
    for value, source in ((left, node.left), (right, node.right)):
        if value is None:
            return Missing(_describe(source), "it has no value")
    if _number(left) and _number(right) or isinstance(left, str) and isinstance(right, str):
        return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[node.op]
    return Missing(_describe(node.left if not _number(left) else node.right), f"cannot be compared with {node.op}")


def evaluate(tree, lookup: Lookup) -> bool | Missing:
    """True, False or the first `Missing` that decided the answer (see the module doc for how and/or treat it)."""
    if isinstance(tree, Compare):
        return _compare(tree, lookup)
    results = [evaluate(item, lookup) for item in tree.items]
    missing = next((r for r in results if isinstance(r, Missing)), None)
    if isinstance(tree, And):
        if any(r is False for r in results):
            return False
        return missing if missing is not None else True
    if any(r is True for r in results):
        return True
    return missing if missing is not None else False


def parse_and_evaluate(text: str, lookup: Lookup) -> bool | Missing:
    return evaluate(parse(text), lookup)
