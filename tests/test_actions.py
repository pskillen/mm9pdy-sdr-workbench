"""Filling in an action's argv: placeholders inside one argument, paths, secrets by name."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from workbench.actions import Redactor, ResolveContext, TemplateError, child_env, redact, resolve, secrets_of
from workbench.project.schema import Action

BIN = Path(__file__).parent / "fixtures" / "bin"
SRC = Path(__file__).resolve().parents[1] / "src"


def make(tmp_path, **extra):
    project = tmp_path / "proj"
    (project / "tools").mkdir(parents=True, exist_ok=True)
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    settings = {
        "run_dir": run,
        "run_id": "20260101-000000-t",
        "project_dir": project,
        "step": "send",
        "firmware": "7c4f06c",
        "tags": {"variant": "A3-RF"},
        "declared": {"variant": ["A3-RF", "A1-80"]},
        "env": {"PATH": os.defpath, "HOME": str(tmp_path), "LANG": "C.UTF-8"},
    }
    return ResolveContext(**{**settings, **extra})


def action(argv, **extra):
    return Action.model_validate({"kind": "action", "argv": argv, **extra})


def test_a_placeholder_is_filled_inside_one_argument_and_never_splits_or_joins(tmp_path):
    ctx = make(tmp_path, tags={"variant": "A3-RF"})
    resolved = resolve(action([sys.executable, "{variant}x", "--out={run_dir}/pull/{variant}", "a b", "{step}"]), ctx)
    assert resolved.argv[1:] == ["A3-RFx", f"--out={ctx.run_dir}/pull/A3-RF", "a b", "send"]
    assert len(resolved.argv) == 5  # five arguments in, five out
    pieces = resolved.parts[2]
    assert pieces == [("--out=", False), (f"{ctx.run_dir}", True), ("/pull/", False), ("A3-RF", True)]


def test_every_known_placeholder_has_a_value(tmp_path):
    ctx = make(tmp_path)
    argv = ["{run_dir}", "{run_id}", "{project_dir}", "{step}", "{capture}", "{firmware}", "{variant}", "{{x}}"]
    resolved = resolve(action([sys.executable, *argv]), ctx)
    assert resolved.argv[1:] == [
        str(ctx.run_dir),
        "20260101-000000-t",
        str(ctx.project_dir),
        "send",
        str(ctx.run_dir / "iq.u8"),
        "7c4f06c",
        "A3-RF",
        "{x}",
    ]


@pytest.mark.parametrize("value", ["a b", "x;rm", "a$(b)", "../x", "", "x" * 65, "a\nb"])
def test_a_tag_value_that_is_not_declared_and_not_plain_is_refused(tmp_path, value):
    ctx = make(tmp_path, tags={"variant": value})
    with pytest.raises(TemplateError, match="variant"):
        resolve(action([sys.executable, "{variant}"]), ctx)


def test_a_declared_value_is_allowed_even_when_it_is_not_plain(tmp_path):
    ctx = make(tmp_path, tags={"mode": "a b"}, declared={"mode": ["a b"]})
    assert resolve(action([sys.executable, "{mode}"]), ctx).argv[1] == "a b"


def test_an_unset_or_unknown_placeholder_is_named(tmp_path):
    with pytest.raises(TemplateError, match=r"\{nope\}"):
        resolve(action([sys.executable, "{nope}"]), make(tmp_path))
    with pytest.raises(TemplateError, match=r"\{variant\} has no value yet"):
        resolve(action([sys.executable, "{variant}"]), make(tmp_path, tags={}))
    with pytest.raises(TemplateError, match="firmware"):
        resolve(action([sys.executable, "{firmware}"]), make(tmp_path, firmware=""))


def test_cwd_may_use_a_tilde_and_placeholders_and_must_exist(tmp_path, monkeypatch):
    ctx = make(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert resolve(action([sys.executable], cwd="~"), ctx).cwd == tmp_path
    assert resolve(action([sys.executable], cwd="{project_dir}/tools"), ctx).cwd == ctx.project_dir / "tools"
    assert resolve(action([sys.executable], cwd="tools"), ctx).cwd == ctx.project_dir / "tools"
    assert resolve(action([sys.executable]), ctx).cwd == ctx.project_dir
    with pytest.raises(TemplateError, match="working folder"):
        resolve(action([sys.executable], cwd="{project_dir}/missing"), ctx)


def test_argv0_may_start_with_a_tilde_or_be_relative_to_cwd(tmp_path, monkeypatch):
    ctx = make(tmp_path)
    tool = ctx.project_dir / "tools" / "go.py"
    tool.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    tool.chmod(0o755)
    resolved = resolve(action(["tools/go.py", "x"]), ctx)
    assert resolved.argv[0] == str(tool)
    assert resolve(action(["./go.py"], cwd="tools"), ctx).argv[0] == str(tool)
    monkeypatch.setenv("HOME", str(ctx.project_dir))
    assert resolve(action(["~/tools/go.py"]), ctx).argv[0] == str(tool)
    # A venv's python is a symlink and must keep its own path, or it would lose its site-packages.
    venv = ctx.project_dir / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python3").symlink_to(sys.executable)
    assert resolve(action([".venv/bin/python3", "-V"]), ctx).argv[0] == str(venv / "python3")
    with pytest.raises(TemplateError, match="not an executable file"):
        resolve(action(["tools/missing.py"]), ctx)
    with pytest.raises(TemplateError, match="not on PATH"):
        resolve(action(["no-such-program-anywhere"]), ctx)


def test_env_names_are_reported_set_or_missing_and_values_are_never_resolved(tmp_path):
    ctx = make(tmp_path, env={"PATH": os.defpath, "LAB_SRC": "hunter2", "EMPTY": ""})
    resolved = resolve(action([sys.executable], env=["LAB_SRC", "NEEDED", "EMPTY"]), ctx)
    assert resolved.env_names == ["LAB_SRC", "NEEDED", "EMPTY"]
    assert resolved.missing_env == ["NEEDED", "EMPTY"]
    assert "hunter2" not in repr(resolved)


def test_the_child_gets_a_minimal_environment_plus_the_named_variables():
    server = {"PATH": "/bin", "HOME": "/h", "LANG": "C", "LAB_SRC": "s", "OTHER": "x", "AWS_SECRET": "y"}
    env = child_env(["LAB_SRC", "ABSENT"], server)
    assert env == {"PATH": "/bin", "HOME": "/h", "LANG": "C", "PYTHONUNBUFFERED": "1", "LAB_SRC": "s"}
    assert secrets_of(["LAB_SRC", "ABSENT"], server) == ["s"]


def test_redact_hides_every_secret_value():
    assert redact("key=abc and abcdef", ["abcdef", "abc"]) == "key=*** and ***"
    assert redact("nothing here", ["abc"]) == "nothing here"
    assert redact("keep", [""]) == "keep"


def test_no_shell_is_used_anywhere_in_the_package():
    found = subprocess.run(
        ["grep", "-rn", "--include=*.py", r"shell\s*=\s*True\|os\.system\|os\.popen", str(SRC)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert found.stdout == ""
    # and the one place a process starts says so
    lane = (SRC / "workbench" / "server" / "action_lane.py").read_text(encoding="utf-8")
    assert re.search(r"shell=False", lane)


@pytest.mark.parametrize("value", ["--help", "-oX=1", "..", "a..b", "."])
def test_an_undeclared_value_may_not_look_like_an_option_or_a_path_step(tmp_path, value):
    ctx = make(tmp_path, tags={"mode": value}, declared={"mode": ["x"]})
    with pytest.raises(TemplateError, match="mode"):
        resolve(action([sys.executable, "{mode}"]), ctx)


def test_a_nul_byte_anywhere_in_the_command_is_refused(tmp_path):
    ctx = make(tmp_path, tags={"mode": "a\0b"}, declared={"mode": ["a\0b"]})
    with pytest.raises(TemplateError, match="NUL"):
        resolve(action([sys.executable, "{mode}"]), ctx)
    with pytest.raises(TemplateError, match="NUL"):
        resolve(action([sys.executable, "x\0y"]), ctx)
    with pytest.raises(TemplateError, match="NUL"):
        resolve(action([sys.executable], cwd="tools\0"), ctx)


def test_a_shell_with_dash_c_is_allowed_but_marked(tmp_path):
    ctx = make(tmp_path)
    assert resolve(action(["sh", "-c", "echo {step}"]), ctx).shell is True
    assert resolve(action([sys.executable, "-c", "pass"]), ctx).shell is False


def test_redact_hides_base64_and_hex_forms_and_the_lines_of_a_multi_line_secret():
    import base64
    import binascii

    secret = "hunter2-value"
    assert redact(base64.b64encode(secret.encode()).decode(), [secret]) == "***"
    assert redact(base64.b64encode(secret.encode()).decode().rstrip("="), [secret]) == "***"
    assert redact(binascii.hexlify(secret.encode()).decode(), [secret]) == "***"
    assert redact(binascii.hexlify(secret.encode()).decode().upper(), [secret]) == "***"
    assert redact("one-part and two-part", ["one-part\ntwo-part"]) == "*** and ***"


def test_the_redactor_catches_a_secret_split_across_two_lines_and_lets_other_lines_through_at_once():
    redactor = Redactor(["abcdefgh"])
    assert redactor.feed("plain line") == ["plain line"]
    assert redactor.feed("key=abcd") == []  # ends like the start of a secret: waits for the next line
    assert redactor.feed("efgh and more") == ["key=***", " and more"]
    assert redactor.feed("key=abcd") == []
    assert redactor.feed("nothing") == ["key=abcd", "nothing"]
    assert redactor.feed("tail abc") == []
    assert redactor.flush() == ["tail abc"]
