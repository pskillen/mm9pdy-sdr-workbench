"""Votes, the key-up roll-up and the run verdict. See docs/features/tests-and-verdicts/README.md.

A *verdict* is about the radio: `pass < warn < fail`, plus `unrated` ("could not judge"). A *status* (`ok`, `error`,
`timeout`) is about the analysis or test itself. A vote with an error status has no verdict and is counted as an
error; it never becomes a verdict about the radio.

Roll-up: the worst rated vote wins, and its source and reason are kept ("fail: seq-increments: seq 14, expected 13").
`unrated` votes are kept for display but only decide when nothing rated voted, so a test that could not judge never
counts as a pass and never hides a real result. Nothing voted: `unrated`, "no tests apply".
"""

from __future__ import annotations

from dataclasses import dataclass, field

RATED = ("pass", "warn", "fail")
VERDICTS = (*RATED, "unrated")
_RANK = {"pass": 0, "warn": 1, "fail": 2}
OVERRIDES = ("pass", "warn", "fail")
REASON_MAX = 400


@dataclass
class Vote:
    source: str  # a test id or an analyser name
    kind: str  # "test" | "analyser"
    status: str = "ok"  # ok | error | timeout
    verdict: str | None = None  # pass | warn | fail | unrated; None when status is not ok
    reason: str = ""
    refs: list = field(default_factory=list)  # key-up numbers (tests) or value names (analysers)
    why: str | None = None  # the test's own `why`, shown beside the vote
    reads: list = field(default_factory=list)  # the analysers whose values the vote rests on (the page links them)

    def as_dict(self) -> dict:
        out = {
            "source": self.source,
            "kind": self.kind,
            "status": self.status,
            "verdict": self.verdict,
            "reason": self.reason[:REASON_MAX],
            "refs": list(self.refs),
        }
        if self.why:
            out["why"] = self.why
        if self.reads:
            out["reads"] = list(self.reads)
        return out


def roll_up(votes: list[Vote] | list[dict]) -> dict:
    """`{verdict, source, reason, sources}` of a list of votes (`Vote` or their dicts). `sources` holds every vote
    that has the winning verdict; `source` and `reason` are the first of them."""
    rows = [vote.as_dict() if isinstance(vote, Vote) else vote for vote in votes]
    rated = [row for row in rows if row.get("status") == "ok" and row.get("verdict") in RATED]
    if rated:
        worst = max(_RANK[row["verdict"]] for row in rated)
        deciding = [row for row in rated if _RANK[row["verdict"]] == worst]
    else:
        deciding = [row for row in rows if row.get("status") == "ok" and row.get("verdict") == "unrated"]
        if not deciding:
            reason = "could not judge: every vote was an error" if rows else "no tests apply"
            return {"verdict": "unrated", "source": None, "reason": reason, "sources": [], "refs": []}
    first = deciding[0]
    return {
        "verdict": first["verdict"],
        "source": first["source"],
        "reason": first.get("reason", ""),
        "sources": [row["source"] for row in deciding],
        "refs": list(first.get("refs") or []),
    }


def worse(a: str | None, b: str | None) -> bool:
    """Whether verdict `a` is worse than `b` (a rated verdict is worse than none; unrated never wins)."""
    return _RANK.get(a or "", -1) > _RANK.get(b or "", -1)


def run_verdict_view(computed: dict | None, stored: dict | None) -> dict:
    """What a reader shows for a run: `{computed, override, status, set_by_you, aborted}` from the tests' computed
    verdict and `run.json`'s `verdict` (`aborted`, `override`). An aborted run's computed verdict is
    `aborted: <reason>`; an override from the owner wins and is labelled as theirs."""
    stored = stored if isinstance(stored, dict) else {}
    reason = stored.get("aborted")
    aborted = reason if isinstance(reason, str) and reason else None
    shown = {"status": "aborted", "source": "run", "reason": aborted, "keyup": None} if aborted else computed
    override = stored.get("override")
    override = override if isinstance(override, dict) and override.get("status") in OVERRIDES else None
    chosen = override or shown
    return {
        "computed": shown,
        "override": override,
        "status": chosen.get("status") if isinstance(chosen, dict) else None,
        "set_by_you": override is not None,
        "aborted": aborted,
    }
