import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from workbench.secret import SecretError, TokenSource, cookie_for, rotate_token


def test_created_exclusively_with_private_permissions(tmp_path, monkeypatch):
    data = tmp_path / "data"
    secret = data / "secret"
    original_open = os.open
    creations = []

    def track_open(path, flags, mode=0o777, **kwargs):
        if path == secret and flags & os.O_CREAT:
            creations.append((flags, mode))
        return original_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", track_open)
    token = TokenSource(data).current()
    assert re.fullmatch(r"[0-9a-f]{32}", token)
    assert secret.read_text(encoding="ascii") == token + "\n"
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert creations == [(os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)]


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
