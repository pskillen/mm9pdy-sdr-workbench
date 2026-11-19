import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from workbench.secret import SecretError, TokenSource, cookie_for, rotate_token


def test_created_exclusively_with_private_permissions(tmp_path, monkeypatch):
    data = tmp_path / "data"
    secret = data / "secret"
    original_link = os.link
    linked = []

    def track_link(temp, destination):
        assert destination == secret
        assert not destination.exists()
        assert temp.parent == data
        assert stat.S_IMODE(temp.stat().st_mode) == 0o600
        original_link(temp, destination)
        linked.append(temp)

    monkeypatch.setattr(os, "link", track_link)
    token = TokenSource(data).current()
    assert re.fullmatch(r"[0-9a-f]{32}", token)
    assert secret.read_text(encoding="ascii") == token + "\n"
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert len(linked) == 1
    assert list(data.iterdir()) == [secret]


def test_first_token_is_complete_and_synced_before_publication(tmp_path, monkeypatch):
    source = TokenSource(tmp_path)
    original_fsync = os.fsync
    original_link = os.link
    synced = set()
    published = []

    def track_fsync(fd):
        original_fsync(fd)
        synced.add(os.fstat(fd).st_ino)

    def check_link(temp, destination):
        assert temp.parent == tmp_path
        assert destination == source.path
        assert not destination.exists()
        assert temp.stat().st_ino in synced
        assert stat.S_IMODE(temp.stat().st_mode) == 0o600
        assert re.fullmatch(r"[0-9a-f]{32}\n", temp.read_text(encoding="ascii"))
        original_link(temp, destination)
        published.append(temp)

    monkeypatch.setattr(os, "fsync", track_fsync)
    monkeypatch.setattr(os, "link", check_link)
    token = source.current()
    assert source.path.read_text(encoding="ascii") == token + "\n"
    assert len(published) == 1
    assert not published[0].exists()


def test_failed_publication_leaves_no_secret_or_temp_file(tmp_path, monkeypatch):
    source = TokenSource(tmp_path)

    def fail_link(temp, destination):
        raise OSError("publication failed")

    monkeypatch.setattr(os, "link", fail_link)
    with pytest.raises(OSError, match="publication failed"):
        source.current()
    assert list(tmp_path.iterdir()) == []


def test_empty_secret_explains_recovery(tmp_path):
    source = TokenSource(tmp_path)
    source.path.touch(mode=0o600)
    with pytest.raises(SecretError) as error:
        source.current()
    assert str(error.value) == f"secret is empty: delete {source.path} and run `sdr-workbench token`"
    assert source.path.read_bytes() == b""


def test_concurrent_first_reads_agree(tmp_path):
    with ThreadPoolExecutor(max_workers=8) as pool:
        tokens = list(pool.map(lambda _: TokenSource(tmp_path).current(), range(24)))
    assert len(set(tokens)) == 1


def test_wrong_mode_refused_even_after_cache_hit(tmp_path):
    source = TokenSource(tmp_path)
    source.current()
    source.path.chmod(0o640)
    with pytest.raises(SecretError, match="chmod 600"):
        source.current()


def test_wrong_owner_refused(tmp_path, monkeypatch):
    source = TokenSource(tmp_path)
    source.current()
    original_stat = os.stat

    def fake_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == source.path:
            fields = list(info)
            fields[stat.ST_UID] = os.getuid() + 1
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(os, "stat", fake_stat)
    with pytest.raises(SecretError, match="chown"):
        source.current()


def test_symlink_refused(tmp_path):
    source = TokenSource(tmp_path)
    source.current()
    target = tmp_path / "target"
    source.path.rename(target)
    source.path.symlink_to(target)
    with pytest.raises(SecretError, match="regular file: move"):
        source.current()


def test_rotate_changes_token_cookie_and_cached_value(tmp_path):
    source = TokenSource(tmp_path)
    before = source.current()
    inode = source.path.stat().st_ino
    after = rotate_token(tmp_path)
    assert source.path.stat().st_ino != inode
    assert stat.S_IMODE(source.path.stat().st_mode) == 0o600
    assert after != before
    assert cookie_for(before) != cookie_for(after)
    assert source.current() == after
