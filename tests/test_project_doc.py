import os

from tests.project_helpers import DM32, UV5R, copy_project
from tests.test_runs_api import authorize, make_client
from workbench import markdown


def test_raw_html_is_text_and_bad_links_are_not_links():
    out = markdown.render(
        "# Title\n<script>alert(1)</script>\n"
        "[a](javascript:alert(1)) [b](data:text/html,x) [c](JaVa\tScript:1) [d](https://example.org) "
        "[e](docs/x.md) ![pic](http://evil.example/x.png)\n\n<img src=x onerror=alert(1)>\n"
    )
    assert "<script" not in out and "&lt;script&gt;" in out
    assert "<img" not in out and "&lt;img" in out
    assert 'href="javascript' not in out.lower() and 'href="data' not in out.lower()
    assert 'href="https://example.org"' in out and 'rel="noopener noreferrer nofollow"' in out
    assert 'href="docs/x.md"' not in out  # a relative path is not a link from here
    assert "evil.example" not in out  # an image is its alt text, not a request
    assert out.count("<a href") == 1 and "<a>e</a>" in out  # the https link, and the relative one left inert


def test_markdown_keeps_tables_lists_and_code():
    out = markdown.render("| a | b |\n|--|--|\n| 1 | 2 |\n\n- one\n- `two`\n")
    assert "<table>" in out and "<li>one</li>" in out and "<code>two</code>" in out
    assert markdown.render("") == ""


def test_the_doc_route_needs_the_token(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        assert client.get("/api/projects/uv5r-mini-messaging/doc?path=README.md").status_code == 401


def test_doc_renders_a_project_markdown_file_and_a_built_in(tmp_path):
    folder = copy_project(UV5R, tmp_path / "uv5r")
    (folder / "analysers" / "fsk_frame_timing.md").write_text("# fsk\n<script>x</script>\n", encoding="utf-8")
    with make_client(tmp_path, projects=[folder]) as client:
        authorize(client)
        got = client.get("/api/projects/uv5r-mini-messaging/doc", params={"path": "analysers/fsk_frame_timing.md"})
        assert got.status_code == 200 and got.headers["content-type"].startswith("text/html")
        assert "<h1>fsk</h1>" in got.text and "<script" not in got.text
        readme = client.get("/api/projects/uv5r-mini-messaging/doc", params={"path": "README.md"})
        assert readme.status_code == 200 and "<h1>" in readme.text
        built = client.get("/api/projects/uv5r-mini-messaging/doc", params={"builtin": "levels"})
        assert built.status_code == 200 and "<h1>levels 1.3.0</h1>" in built.text


def test_doc_refuses_paths_outside_the_project_and_non_markdown(tmp_path):
    folder = copy_project(UV5R, tmp_path / "uv5r")
    (tmp_path / "secret.md").write_text("outside", encoding="utf-8")
    (folder / "link.md").symlink_to(tmp_path / "secret.md")
    with make_client(tmp_path, projects=[folder]) as client:
        authorize(client)
        url = "/api/projects/uv5r-mini-messaging/doc"
        for bad in ("../secret.md", "/etc/passwd.md", "project.json", "analysers/fsk_frame_timing.py", "link.md", ""):
            assert client.get(url, params={"path": bad}).status_code == 404, bad
        assert client.get(url).status_code == 400
        assert client.get(url, params={"path": "README.md", "builtin": "levels"}).status_code == 400
        for bad in ("../levels", "nope", "Levels", "a/b"):
            assert client.get(url, params={"builtin": bad}).status_code == 404, bad
        assert client.get("/api/projects/nope/doc", params={"path": "README.md"}).status_code == 404


def test_detail_has_profiles_files_builtins_and_env_names_without_values(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_SRC", "secret-value")
    monkeypatch.delenv("OTHER_VAR", raising=False)
    with make_client(tmp_path, projects=[UV5R, DM32]) as client:
        authorize(client)
        uv5r = client.get("/api/projects/uv5r-mini-messaging").json()
        assert [row["name"] for row in uv5r["builtin_analysers"]] == [
            "am", "audio", "detector", "dmr", "dpmr", "dtmf", "fm", "fsk2", "fsk4", "levels", "lora", "m17", "meshcore", "meshtastic", "nxdn", "p25", "spectra", "ssb", "text5rm", "textk5", "ysf"
        ]  # fmt: skip
        assert next(row for row in uv5r["builtin_analysers"] if row["name"] == "levels")["version"] == "1.3.0"
        [profile] = uv5r["decode_profile_rows"]
        assert profile["ref"] == "bk4819-2fsk@2" and profile["source"] == "project" and profile["problem"] is None
        assert profile["status"] in ("inferred", "verified")
        assert uv5r["files"] == {"present": False, "files": [], "truncated": False}
        dm32 = client.get("/api/projects/dm32-m17-rx").json()
        assert dm32["env_set"] == {"LAB_SRC": True}
        assert [item["path"] for item in dm32["files"]["files"]] == ["files/lab_layout.json"]
        assert "secret-value" not in client.get("/api/projects/dm32-m17-rx").text
        assert "secret-value" not in client.get("/api/projects").text
        monkeypatch.delenv("LAB_SRC")
        assert client.get("/api/projects/dm32-m17-rx").json()["env_set"] == {"LAB_SRC": False}
    assert os.environ.get("LAB_SRC") is None


def test_the_project_state_part_names_the_workbench_range(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        detail = client.get("/api/projects/uv5r-mini-messaging").json()
        assert detail["manifest"]["workbench"] == ">=1.0,<2"
