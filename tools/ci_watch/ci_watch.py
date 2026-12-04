#!/usr/bin/env python3
"""Read-only progress page for this repo's local gate (`scripts/check.sh`), per checkout and worktree.

    python3 -I tools/ci_watch/ci_watch.py                      # text summary
    python3 -I tools/ci_watch/ci_watch.py json                 # the page's data
    python3 -I tools/ci_watch/ci_watch.py serve --port 9707    # the page, on 127.0.0.1

It reads the tmp/gate/ folder each instrumented check.sh run writes in its checkout, `git` metadata of each checkout,
`/proc` (to find check.sh and pytest runs that are not instrumented, and the machine's memory and load) and, cached for
five minutes, `gh pr list`. It never starts, kills or changes a gate, never signals a process, never fetches and writes
no file of any checkout. Its one write is its own small state file of step times (see README.md). Stdlib only. Every URL the page uses is relative, so it works under a path prefix such as /ci/sdr/.
See README.md.
"""

import argparse
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The main checkout: worktrees live under <main>/.claude/worktrees/<name>, and so may this file.
DEFAULT_REPO = Path(str(HERE.parents[1]).split("/.claude/worktrees/")[0])
REPO_NAME = "mm9pdy-sdr-workbench"
GATE_STEPS = [
    "ruff-check",
    "ruff-format",
    "collect",
    "unit",
]  # then "slow" for --slow and "e2e" for --e2e, in that order
PR_TTL = 300
HISTORY_TTL = 300
STATE_ENV = "CI_WATCH_STATE"
RECENT = 15

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PROGRESS = re.compile(r"^(?:\S+\.py\s+)?([.FEsSxX]+)\s+\[\s*(\d+)%\]\s*$")
SUMMARY_PART = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected|warnings?)")
SUMMARY_END = re.compile(r" in [\d.]+s(?: \([\d:]+\))?\s*=*\s*$")
FAIL_LINE = re.compile(r"^(FAILED|ERROR) (\S+?)(?: - (.*))?$")
CASE_HEAD = re.compile(r"^_{3,} (.+?) _{3,}$")


def clean(text):
    return ANSI.sub("", text).replace("\r", "\n")


# ---------------------------------------------------------------- step logs
def parse_pytest(text):
    """Counts, percentage, failures and the summary of a `pytest -q` log, finished or not."""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    pct = None
    cases = {}  # test name -> first assertion line
    case = None
    fails = []
    summary = None
    for line in clean(text).split("\n"):
        line = line.rstrip()
        m = PROGRESS.match(line)
        if m:
            marks, pct = m.group(1), int(m.group(2))
            counts["failed"] += marks.count("F")
            counts["errors"] += marks.count("E")
            counts["skipped"] += marks.count("s") + marks.count("S")
            counts["passed"] += marks.count(".") + marks.count("x") + marks.count("X")
            continue
        m = CASE_HEAD.match(line)
        if m:
            case = m.group(1)
            continue
        if case and line.startswith("E ") and case not in cases:
            cases[case] = line[1:].strip()
            continue
        m = FAIL_LINE.match(line)
        if m:
            fails.append({"test": m.group(2), "why": (m.group(3) or "").strip()})
            continue
        if SUMMARY_END.search(line) and SUMMARY_PART.search(line):
            summary = {k: int(v) for v, k in (p.groups() for p in SUMMARY_PART.finditer(line))}
    for f in fails:
        if not f["why"]:
            name = f["test"].split("::")[-1]
            f["why"] = next((w for c, w in cases.items() if c == name or c.endswith("." + name)), "")
    if summary:  # the closing line is exact, the dots are only the best guess while it runs
        counts = {
            "passed": summary.get("passed", 0) + summary.get("xfailed", 0) + summary.get("xpassed", 0),
            "failed": summary.get("failed", 0),
            "skipped": summary.get("skipped", 0),
            "errors": summary.get("error", 0) + summary.get("errors", 0),
        }
        pct = 100
    return {"counts": counts, "pct": pct, "failures": fails[:20], "done": summary is not None}


def tail_lines(text, n=3):
    lines = [x.strip() for x in clean(text).split("\n") if x.strip()]
    return lines[-n:]


def read_text(path, limit=8_000_000):
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def read_json(path):
    try:
        with open(path) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- /proc
def clk_tck():
    try:
        return os.sysconf("SC_CLK_TCK")
    except (ValueError, OSError):
        return 100


def boot_time():
    for line in read_text("/proc/stat", 100_000).split("\n"):
        if line.startswith("btime "):
            return int(line.split()[1])
    return 0


def proc_table(proc="/proc"):
    """Every process that is a check.sh or a pytest: pid, ppid, argv, cwd, start time. Reads /proc only."""
    btime, tck = boot_time(), clk_tck()
    me = os.getpid()
    allp = {}
    for ent in os.listdir(proc):
        if not ent.isdigit():
            continue
        pid = int(ent)
        try:
            with open(f"{proc}/{pid}/cmdline", "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0") if a]
            stat = read_text(f"{proc}/{pid}/stat", 4096)
            rest = stat[stat.rindex(")") + 2 :].split()
            ppid, start = int(rest[1]), int(rest[19])
        except (OSError, ValueError, IndexError):
            continue
        allp[pid] = {"pid": pid, "ppid": ppid, "argv": argv, "start": btime + start / tck}
    found = {}
    for pid, p in allp.items():
        kind = proc_kind(p["argv"])
        if not kind or pid == me:
            continue
        try:
            p["cwd"] = os.readlink(f"{proc}/{pid}/cwd")
        except OSError:
            p["cwd"] = None
        p["kind"] = kind
        found[pid] = p
    for p in found.values():  # the nearest matched ancestor, to fold a gate's pytest under its check.sh
        q, hops = allp.get(p["ppid"]), 0
        p["parent"] = None
        while q and hops < 12:
            if q["pid"] in found:
                p["parent"] = q["pid"]
                break
            q, hops = allp.get(q["ppid"]), hops + 1
    return found


def proc_kind(argv):
    if any(os.path.basename(a) == "check.sh" for a in argv[:3]) and os.path.basename(argv[0]) in ("bash", "sh"):
        return "check.sh"
    if (any(os.path.basename(a) == "pytest" for a in argv[:3]) or argv[1:3] == ["-m", "pytest"]) and os.path.basename(
        argv[0]
    ).startswith(("python", "pytest")):
        return "pytest"
    return None


def markers_of(argv):
    for i, a in enumerate(argv):
        if a == "-m" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("-m") and len(a) > 2 and not a.startswith("--"):
            return a[2:]
    return None


def pid_alive(pid, proc="/proc"):
    try:
        argv = read_text(f"{proc}/{int(pid)}/cmdline", 4096).split("\0")
    except (TypeError, ValueError):
        return False
    return any(os.path.basename(a) == "check.sh" for a in argv[:3])


def headroom():
    mem = {}
    for line in read_text("/proc/meminfo", 20_000).split("\n"):
        k, _, v = line.partition(":")
        if v.strip().endswith("kB"):
            mem[k] = int(v.split()[0]) // 1024
    load = [float(x) for x in read_text("/proc/loadavg", 200).split()[:3]]
    return {
        "mem_total_mb": mem.get("MemTotal"),
        "mem_available_mb": mem.get("MemAvailable"),
        "swap_used_mb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) if "SwapTotal" in mem else None,
        "load": load,
        "cpus": os.cpu_count(),
    }


# ---------------------------------------------------------------- git, gh
def run(argv, cwd=None, timeout=8):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:200] or f"exit {r.returncode}")
    return r.stdout


def checkout_paths(repo):
    repo = Path(repo)
    paths = {str(repo.resolve()): repo.resolve()}
    wt = repo / ".claude" / "worktrees"
    if wt.is_dir():
        for d in sorted(wt.iterdir()):
            if (d / ".git").exists():
                paths[str(d.resolve())] = d.resolve()
    try:
        for line in run(["git", "-C", str(repo), "worktree", "list", "--porcelain"]).split("\n"):
            if line.startswith("worktree "):
                p = Path(line[9:])
                if p.is_dir():
                    paths.setdefault(str(p.resolve()), p.resolve())
    except (RuntimeError, OSError, subprocess.SubprocessError):
        pass
    return list(paths.values())


def git_info(path):
    try:
        branch = run(["git", "-C", str(path), "rev-parse", "--abbrev-ref", "HEAD"]).strip()
        sha, _, subject = run(["git", "-C", str(path), "log", "-1", "--format=%h%x00%s"]).strip().partition("\0")
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return {"branch": "?", "head": "", "subject": ""}
    if branch == "HEAD":
        branch = "(detached)"
    return {"branch": branch, "head": sha, "subject": subject}


def jobq_jobs(exe=None):
    """sdr-gate-* jobs in jobq's queue, when jobq exists; anything else (or no jobq) gives an empty list."""
    exe = exe or shutil.which("jobq") or str(Path.home() / ".local" / "bin" / "jobq")
    if not os.access(exe, os.X_OK):
        return []
    try:
        st = json.loads(run([exe, "status", "--json"], timeout=5))
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
        return []
    out = []
    queue = st.get("queue") or []
    for state, recs in (("running", st.get("running") or []), ("queued", queue)):
        for j in recs:
            if not str(j.get("label") or "").startswith("sdr-gate"):
                continue
            out.append(
                {
                    "label": j.get("label"),
                    "state": state,
                    "seq": j.get("seq"),
                    "weight": j.get("weight"),
                    "age_s": j.get("age_s"),
                    "position": queue.index(j) + 1 if state == "queued" else None,
                    "worktree": j.get("worktree"),
                }
            )
    return out


class PRs:
    """`gh pr list`, refreshed in the background at most every five minutes; a failure just means no links."""

    def __init__(self, repo, ttl=PR_TTL):
        self.repo, self.ttl = str(repo), ttl
        self.by_branch, self.at, self.busy = {}, 0.0, False

    def _load(self):
        try:
            out = run(
                ["gh", "pr", "list", "--state", "open", "--json", "number,headRefName,title,url", "--limit", "100"],
                cwd=self.repo,
                timeout=15,
            )
            self.by_branch = {p["headRefName"]: p for p in json.loads(out)}
        except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError):
            self.by_branch = {}
        self.at, self.busy = time.time(), False

    def get(self, wait=False):
        if not self.busy and time.time() - self.at > self.ttl:
            self.busy = True
            if wait:
                self._load()
            else:
                self.at = time.time() - self.ttl + 30  # a failing gh is retried in 30 s, not on every poll
                threading.Thread(target=self._load, daemon=True).start()
        return self.by_branch


# ---------------------------------------------------------------- stored step times
def default_state_file():
    """The monitor's own memory of step times, outside every checkout so a removed worktree takes none of it."""
    if os.environ.get(STATE_ENV):
        return Path(os.environ[STATE_ENV])
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "sdr-ci-watch" / "step-times.json"


def load_step_times(path):
    """{step: (finished, seconds)} from the state file; a missing or damaged file, or a bad entry, is skipped."""
    out = {}
    data = read_json(path) if path else None
    steps = (data or {}).get("steps")
    for name, v in (steps if isinstance(steps, dict) else {}).items():
        try:
            finished, seconds = float(v["finished"]), float(v["seconds"])
        except (TypeError, KeyError, ValueError):
            continue
        if finished > 0 and seconds >= 0:
            out[str(name)] = (finished, seconds)
    return out


def save_step_times(path, seen):
    """Write the state file atomically (temp file in the same folder, then rename). Returns an error text or None;
    a failure is logged and never stops the monitor."""
    if not path:
        return None
    tmp = None
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        body = {"steps": {n: {"finished": f, "seconds": v} for n, (f, v) in sorted(seen.items())}}
        tmp.write_text(json.dumps(body, indent=1) + "\n")
        os.replace(tmp, path)
        return None
    except OSError as e:
        print(f"ci_watch: cannot write {path}: {e}", file=sys.stderr, flush=True)
        try:
            if tmp:
                tmp.unlink()
        except OSError:
            pass
        return f"{path}: {e}"


def jobq_history(exe=None):
    """Whole-run wall times of the newest passed `scripts/check.sh` jobs labelled sdr-gate*: {"plain": s, "e2e": s}.
    Rougher than per-step times (it includes a run's own pauses); empty without jobq."""
    exe = exe or shutil.which("jobq") or str(Path.home() / ".local" / "bin" / "jobq")
    if not os.access(exe, os.X_OK):
        return {}
    try:
        jobs = json.loads(run([exe, "history", "-n", "300", "--json"], timeout=8))
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
        return {}
    out, best = {}, {}
    for j in jobs if isinstance(jobs, list) else []:
        cmd = [str(c) for c in j.get("cmd") or []]
        wall = j.get("wall_s")
        if (
            not str(j.get("label") or "").startswith("sdr-gate")
            or j.get("exit") != 0
            or not isinstance(wall, (int, float))
            or wall <= 0
            or not any(os.path.basename(c) == "check.sh" for c in cmd)
        ):
            continue
        kind = "e2e" if "--e2e" in cmd else "plain"
        fin = j.get("finished_at") or 0
        if kind not in best or fin > best[kind]:
            best[kind], out[kind] = fin, wall
    return out


# ---------------------------------------------------------------- gate state
def step_refs(last, recent_runs):
    """Seconds each step took last time it passed: this checkout's last.json, else the newest run anywhere in which
    that step passed (the run as a whole may have failed later)."""
    refs = {}
    for run_ in [last] + list(recent_runs):
        for s in (run_ or {}).get("steps") or []:
            if s.get("state") == "passed" and s.get("name") not in refs and s.get("seconds") is not None:
                refs[s["name"]] = s["seconds"]
    return refs


def remember_refs(seen, runs):
    """Update `seen` ({step: (finished, seconds)}) with each step's time from the newest run in which it passed.

    An older surviving run never replaces a newer time remembered from a run whose worktree has since gone."""
    for run_ in runs:
        finished = run_.get("finished") or 0
        for s in run_.get("steps") or []:
            name, seconds = s.get("name"), s.get("seconds")
            if s.get("state") != "passed" or not isinstance(seconds, (int, float)):
                continue
            if not finished:
                continue  # a run with no end says nothing about how long a step takes
            if name not in seen or finished > seen[name][0]:
                seen[name] = (finished, seconds)
    return seen


LONG_STEPS = ("unit", "slow", "e2e")  # with no estimate for one of these the gate's ETA is unknown, not zero


def expected_steps(args):
    flags = (args or "").split()
    return GATE_STEPS + [name for name in ("slow", "e2e") if f"--{name}" in flags]


def gate_state(path, now, recent_runs, alive=pid_alive, history=None):
    gdir = Path(path) / "tmp" / "gate"
    rj = read_json(gdir / "run.json")
    if not rj:
        return {"state": "never"}
    last = read_json(gdir / "last.json")
    g = {
        "args": rj.get("args") or "",
        "pid": rj.get("pid"),
        "started": rj.get("started"),
        "finished": rj.get("finished"),
        "exit": rj.get("exit"),
        "run_head": (rj.get("head") or "")[:7],
        "run_branch": rj.get("branch"),
    }
    steps = [dict(s) for s in rj.get("steps") or []]
    refs = step_refs(last, recent_runs)
    running = rj.get("finished") is None
    if running and not alive(rj.get("pid")):
        g["state"], running = "stopped", False  # the script died without writing its end
    elif running:
        g["state"] = "running"
    else:
        g["state"] = "passed" if rj.get("exit") == 0 else "failed"
    end = rj.get("finished") or now
    g["elapsed"] = max(0, (end if not running else now) - (g["started"] or now))
    seen = {s["name"] for s in steps}
    if running:  # the steps still to come, so the page can list them
        steps += [{"name": n, "state": "pending"} for n in expected_steps(g["args"]) if n not in seen]
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    failures, tail = [], []
    eta = 0.0
    unknown = []  # long steps with neither pytest's own percentage nor a previous time
    for s in steps:
        s["ref_s"] = refs.get(s["name"])
        log = gdir / f"{s['name']}.log"
        if s["state"] in ("running", "passed", "failed") and s["name"] in ("unit", "e2e"):
            pr = parse_pytest(read_text(log))
            s["counts"] = pr["counts"]
            s["pct"] = pr["pct"]
            for k in counts:
                counts[k] += pr["counts"][k]
            failures += [dict(f, step=s["name"]) for f in pr["failures"]]
        if s["state"] == "failed" and s["name"] not in ("unit", "e2e"):
            tail = tail_lines(read_text(log), 4)
        if s["state"] == "running":
            s["seconds"] = max(0, now - (s.get("started") or now))
            pct, ref = s.get("pct"), s["ref_s"]
            if pct and pct >= 5:
                eta += s["seconds"] * (100 - pct) / pct
            elif ref:
                eta += max(ref - s["seconds"], 5)
            else:
                g["eta_partial"] = True
                if s["name"] in LONG_STEPS:
                    unknown.append(s["name"])
        elif s["state"] == "pending":
            if s["ref_s"]:
                eta += s["ref_s"]
            else:
                g["eta_partial"] = True
                if s["name"] in LONG_STEPS:
                    unknown.append(s["name"])
    g["steps"], g["counts"], g["failures"], g["tail"] = steps, counts, failures[:20], tail
    cur = next((s for s in steps if s["state"] == "running"), None)
    g["current"] = cur["name"] if cur else None
    g["eta_unknown"] = unknown
    whole = (history or {}).get("e2e" if "--e2e" in g["args"].split() else "plain")
    if running and unknown and whole:  # no per-step time anywhere: the last whole run's wall time, a rougher guide
        eta = max(whole - g["elapsed"], 60)
        g["eta_rough"], g["eta_unknown"] = True, []
        g["eta_s"] = round(eta)
        g["finish_at"] = now + eta
        g["pct"] = round(100 * g["elapsed"] / (g["elapsed"] + eta))
    elif running and unknown:  # a zero estimate for a 30-minute step would read 100 %
        g["eta_s"] = g["finish_at"] = g["pct"] = None
    elif running:
        g["eta_s"] = round(eta)
        g["finish_at"] = now + eta
        g["pct"] = round(100 * g["elapsed"] / (g["elapsed"] + eta)) if eta + g["elapsed"] else 0
    return g


def describe_proc(p, now, table):
    argv = p["argv"]
    out = {
        "pid": p["pid"],
        "kind": p["kind"],
        "cmd": " ".join(os.path.basename(argv[0]) if i == 0 else a for i, a in enumerate(argv))[:160],
        "elapsed": max(0, now - p["start"]),
        "started": p["start"],
    }
    if p["kind"] == "pytest":
        out["markers"] = markers_of(argv)
    else:
        out["args"] = " ".join(a for a in argv[1:] if os.path.basename(a) != "check.sh")
    out["children"] = [describe_proc(c, now, table) for c in table.values() if c["parent"] == p["pid"]]
    return out


def finished_runs(path):
    runs = []
    for name in ("run.json", "last.json"):
        r = read_json(Path(path) / "tmp" / "gate" / name)
        if r and r.get("finished") is not None:
            runs.append(r)
    return runs


# ---------------------------------------------------------------- reader
class Reader:
    def __init__(
        self, repo, now=time.time, proc_table_fn=proc_table, prs=None, state_file=None, history_fn=jobq_history
    ):
        self.repo = Path(repo)
        self.now, self.proc_table, self.prs = now, proc_table_fn, prs or PRs(repo)
        self.state_file = Path(state_file) if state_file else default_state_file()
        # {step: (finished, seconds)}: what the state file held at start, then what was seen; it outlives a worktree
        self.seen_refs = load_step_times(self.state_file)
        self.saved = dict(self.seen_refs)
        self.history_fn, self.history, self.history_at = history_fn, {}, 0.0

    def whole_runs(self, now):
        """jobq's whole-run wall times, looked up at most every five minutes."""
        if now - self.history_at > HISTORY_TTL:
            self.history, self.history_at = self.history_fn(), now
        return self.history

    def snapshot(self, wait_prs=False):
        now = self.now()
        out = {"now": now, "repo": REPO_NAME, "errors": []}
        out["headroom"] = headroom()
        paths = checkout_paths(self.repo)
        try:
            table = self.proc_table()
        except OSError as e:
            table, _ = {}, out["errors"].append(f"/proc: {e}")
        prs = self.prs.get(wait=wait_prs)
        by_path = {}
        recent = []
        for p in paths:
            for r in finished_runs(p):
                recent.append({**r, "checkout": p.name if p != self.repo.resolve() else "main checkout"})
        recent.sort(key=lambda r: r.get("finished") or 0, reverse=True)
        remember_refs(self.seen_refs, recent)
        if self.seen_refs != self.saved:
            err = save_step_times(self.state_file, self.seen_refs)
            if err:
                out["errors"].append(f"cannot save step times: {err}")
            self.saved = dict(self.seen_refs)  # a failed write is reported once per change, not on every poll
        remembered = {"steps": [{"name": n, "state": "passed", "seconds": v} for n, (_, v) in self.seen_refs.items()]}
        refs_from = [*recent, remembered]
        rows = []
        for p in paths:
            info = git_info(p)
            row = {"path": str(p), "name": p.name if p != self.repo.resolve() else "main checkout", **info}
            pr = prs.get(info["branch"])
            row["pr"] = {k: pr[k] for k in ("number", "title", "url")} if pr else None
            row["gate"] = gate_state(p, now, refs_from, history=self.whole_runs(now))
            by_path[str(p)] = row
            rows.append(row)
        # Processes outside an instrumented run: a check.sh or pytest whose pid the checkout's run.json does not own.
        owned = {r["gate"].get("pid") for r in rows if r["gate"]["state"] == "running"}
        for r in rows:
            r["procs"] = []
        for pid, pr_ in table.items():
            if pr_["parent"] is not None or pid in owned:
                continue
            row = owner_row(pr_.get("cwd"), rows)
            if not row:
                continue
            row["procs"].append(describe_proc(pr_, now, table))
        out["checkouts"] = sorted(rows, key=sort_key)
        out["recent"] = [
            {
                "checkout": r["checkout"],
                "branch": r.get("branch"),
                "head": (r.get("head") or "")[:7],
                "args": r.get("args") or "",
                "exit": r.get("exit"),
                "started": r.get("started"),
                "finished": r.get("finished"),
                "seconds": (r.get("finished") or 0) - (r.get("started") or 0),
                "steps": [{k: s.get(k) for k in ("name", "state", "seconds")} for s in (r.get("steps") or [])],
            }
            for r in recent[:RECENT]
        ]
        out["jobq"] = jobq_jobs()
        out["prs_known"] = bool(prs)
        return out


def owner_row(cwd, rows):
    if not cwd:
        return None
    best = None
    for r in rows:
        if (cwd == r["path"] or cwd.startswith(r["path"] + "/")) and (
            best is None or len(r["path"]) > len(best["path"])
        ):
            best = r
    return best


def sort_key(row):
    g = row["gate"]
    live = g["state"] == "running" or bool(row["procs"])
    return (0 if live else 1, -(g.get("finished") or g.get("started") or 0), row["name"])


# ---------------------------------------------------------------- output
def fmt_dur(s):
    if s is None:
        return "-"
    s = round(s)
    if s >= 3600:
        return f"{s // 3600}h{s % 3600 // 60:02d}m"
    if s >= 60:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s}s"


def fmt_clock(t):
    return time.strftime("%H:%M", time.localtime(t)) if t else "-"


def render_proc(p, indent="  "):
    what = f"markers {p['markers']!r}" if p["kind"] == "pytest" and p.get("markers") else p["cmd"][:70]
    lines = [f"{indent}{p['kind']} pid {p['pid']} {fmt_dur(p['elapsed'])} {what} (not instrumented: no progress)"]
    for c in p["children"]:
        lines += render_proc(c, indent + "  ")
    return lines


def render_text(s):
    h = s["headroom"]
    L = [
        f"memory free {h['mem_available_mb']} of {h['mem_total_mb']} MB, load {' '.join(map(str, h['load']))} on {h['cpus']} cpus"
    ]
    L += [f"error: {e}" for e in s["errors"]]
    for r in s["checkouts"]:
        g = r["gate"]
        pr = f" PR #{r['pr']['number']}" if r["pr"] else ""
        L.append(f"{r['name']} [{r['branch']}] {r['head']} {r['subject'][:60]}{pr}")
        st = g["state"]
        if st == "never":
            L.append("  gate: never run")
        elif st == "running":
            c = g["counts"]
            if g.get("eta_s") is not None:
                rough = " (rough: from jobq's last whole run)" if g.get("eta_rough") else ""
                eta = f", ETA {fmt_dur(g['eta_s'])} (~{fmt_clock(g['finish_at'])}){rough}"
            elif g.get("eta_unknown"):
                eta = f", ETA unknown (no previous time for {', '.join(g['eta_unknown'])})"
            else:
                eta = ""
            pct = "?" if g["pct"] is None else g["pct"]
            L.append(
                f"  gate: RUNNING {pct}% {g['current'] or '-'} for {fmt_dur(g['elapsed'])}{eta}  {g['args']}".rstrip()
            )
            L.append(
                f"    {c['passed']} passed, {c['failed']} failed, {c['skipped']} skipped, {c['errors']} errors so far"
            )
        else:
            word = {"passed": "PASSED", "failed": f"FAILED (exit {g['exit']})", "stopped": "STOPPED (script died)"}[st]
            L.append(
                f"  gate: {word} in {fmt_dur(g['elapsed'])}, finished {fmt_clock(g['finished'])}  {g['args']}".rstrip()
            )
            if st != "passed":
                c = g["counts"]
                L.append(
                    f"    {c['passed']} passed, {c['failed']} failed, {c['skipped']} skipped, {c['errors']} errors"
                )
        if st in ("running", "passed", "failed", "stopped"):
            for x in g["steps"]:
                tm = (
                    fmt_dur(x.get("seconds"))
                    if x.get("seconds") is not None
                    else (f"~{fmt_dur(x['ref_s'])}" if x.get("ref_s") else "-")
                )
                pct = f" {x['pct']}%" if x["state"] == "running" and x.get("pct") is not None else ""
                L.append(f"    {x['name']:12} {x['state']:8} {tm:>8}{pct}")
            for f in g["failures"]:
                L.append(f"    FAIL {f['test']} {f['why']}".rstrip())
            for t in g["tail"]:
                L.append(f"    | {t}")
        for p in r["procs"]:
            L += render_proc(p, "  ")
    for j in s.get("jobq") or []:
        pos = f" #{j['position']} in line" if j["position"] else ""
        L.append(f"jobq {j['label']} {j['state']}{pos} w{j['weight']} {fmt_dur(j['age_s'])}")
    if s["recent"]:
        L.append("recent runs")
        for x in s["recent"]:
            ok = "ok  " if x["exit"] == 0 else "FAIL"
            L.append(
                f"  {ok} {fmt_clock(x['finished'])} {fmt_dur(x['seconds']):>7} {x['checkout']} [{x['branch']}] {x['args']}".rstrip()
            )
    return "\n".join(L)


PAGE_FILE = HERE / "page.html"


def serve(reader, host, port, ttl=3.0):
    lock = threading.Lock()
    cache = {"t": 0.0, "body": b""}

    def status_body():
        with lock:
            if time.time() - cache["t"] > ttl:
                cache["body"] = json.dumps(reader.snapshot()).encode()
                cache["t"] = time.time()
            return cache["body"]

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            p = self.path.split("?")[0]
            if p in ("/", "/index.html"):
                body, ct = PAGE_FILE.read_bytes(), "text/html; charset=utf-8"
            elif p == "/status.json":
                body, ct = status_body(), "application/json"
            elif p == "/healthz":
                body, ct = b"ok\n", "text/plain"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)

        do_HEAD = do_GET

    srv = http.server.ThreadingHTTPServer((host, port), H)
    print(f"ci_watch: serving http://{host}:{port}/ (read-only, GET only)", flush=True)
    srv.serve_forever()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", nargs="?", default="show", choices=["show", "json", "serve"])
    ap.add_argument(
        "--repo", default=str(DEFAULT_REPO), help="the main checkout (worktrees are under .claude/worktrees)"
    )
    ap.add_argument("--state-file", default=None, help=f"step-time memory (default: ${STATE_ENV}, else XDG state dir)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8707, help="serve: port (the live copy uses 9707)")
    a = ap.parse_args(argv)
    r = Reader(a.repo, state_file=a.state_file)
    if a.mode == "serve":
        serve(r, a.host, a.port)
    elif a.mode == "json":
        print(json.dumps(r.snapshot(wait_prs=True), indent=1))
    else:
        print(render_text(r.snapshot(wait_prs=True)))


if __name__ == "__main__":
    sys.exit(main())
