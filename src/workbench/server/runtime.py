import fcntl
import json
import os
import socket
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

import uvicorn

from workbench import decoders, version
from workbench import tls as tls_files
from workbench.config import Config
from workbench.reader import build_reader
from workbench.run.engine import RunEngine
from workbench.secret import TokenSource
from workbench.server.action_lane import ActionLane
from workbench.server.analysis_lane import AnalysisLane
from workbench.server.jobs import JobsState, LaneHub
from workbench.server.projects import ProjectManager
from workbench.server.reader_lane import ReaderLane
from workbench.server.recording import RecordingController
from workbench.server.ws import Hub
from workbench.store.runs import runs_root

_HTTPS_ON_STDERR = "HTTPS on: install the workbench CA on the phone once, see `sdr-workbench tls ca`"


class Workbench:
    def __init__(
        self, cfg: Config, *, demo: bool = False, demo_iq: Path | None = None, demo_scenario: Path | None = None
    ):
        self.cfg = cfg
        self.tokens = TokenSource(cfg.data_dir)
        self.started = datetime.now(UTC).isoformat()
        self.demo = demo
        self.tls = False  # whether this server serves HTTPS (set by serve())
        self.demo_iq = demo_iq
        self.demo_scenario = demo_scenario
        # `runs_dir` is where the runs live (it follows `--data`), so a page can write a run's folder for an agent.
        self.hub = Hub(
            self.tokens,
            {
                **version.describe(),
                "runs_dir": str(runs_root(cfg.data_dir)),
                # Each mode's voice decoder: whether the owner set it, and its program name (the page's status lines).
                "decoders": {
                    mode: {
                        "label": info["label"],
                        "set": bool(cfg.decoders.get(mode)),
                        "program": decoders.program_name(cfg.decoders[mode]) if cfg.decoders.get(mode) else None,
                    }
                    for mode, info in decoders.MODES.items()
                },
            },
            demo=demo,
            auth=cfg.auth,
        )
        self.projects = ProjectManager(cfg, self.hub, demo=demo)
        self.recording = RecordingController(
            cfg, self.hub, demo=demo, demo_iq=demo_iq, demo_scenario=demo_scenario, projects=self.projects
        )
        self.jobs = JobsState(self.hub)
        self.analysis = AnalysisLane(
            self.recording.store,
            LaneHub(self.hub, self.jobs),
            plugin_memory_bytes=cfg.plugin_memory_bytes,
            voice_decoders=cfg.decoders,
            mesh_keys=cfg.mesh_keys,
        )
        self.recording.on_stopped = self.analysis.request
        # What an action may be given by name (a secret is an environment variable name): read once, here.
        self.env_snapshot = dict(os.environ)
        self.actions = ActionLane(self.hub, self.jobs)
        self.reader = build_reader(cfg.screen_reader, self.env_snapshot, demo=demo)
        self.reader_lane = ReaderLane(self.reader)
        self.engine = RunEngine(
            self.recording,
            self.hub,
            self.recording.store,
            self.analysis,
            lane=self.actions,
            env=self.env_snapshot,
            reader=self.reader,
            reader_lane=self.reader_lane,
        )
        self.reader_lane.attach(self.engine)
        self.recording.on_ended = self.engine.recording_ended
        self.recording.on_mark = self.engine.mark_added
        self.recording.keyup_context = self.engine.keyup_context


class ServerError(ValueError):
    pass


@contextmanager
def acquire_lock(data_dir: Path):
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(data_dir / "workbench.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="ascii") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pid = lock.read(32).strip()
            detail = f" (pid {pid})" if pid.isdecimal() else ""
            raise ServerError(f"Another workbench is already running on this data dir{detail}") from None
        lock.write(f"{os.getpid()}\n")
        lock.truncate()
        lock.flush()
        yield


def write_server_json(
    data_dir: Path,
    host: str,
    port: int,
    *,
    started: str | None = None,
    tls: bool = False,
    public_url: str | None = None,
    auth: str = "token",
) -> None:
    state = {
        "host": host,
        "port": port,
        "tls": tls,
        "public_url": public_url,
        "auth": auth,
        "pid": os.getpid(),
        "started": started if started is not None else datetime.now(UTC).isoformat(),
    }
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=data_dir, prefix=".server-", delete=False) as temp:
        path = Path(temp.name)
        try:
            json.dump(state, temp)
            temp.write("\n")
            temp.flush()
            os.replace(path, data_dir / "server.json")
        finally:
            path.unlink(missing_ok=True)


def _live_state(data_dir: Path) -> dict | None:
    try:
        state = json.loads((data_dir / "server.json").read_text(encoding="utf-8"))
        host, port, pid = state["host"], state["port"], state["pid"]
        if not isinstance(host, str) or type(port) is not int or not 0 < port <= 65535:
            return None
        if type(pid) is not int or pid <= 0:
            return None
        os.kill(pid, 0)
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        console_script = any(arg.rsplit(b"/", 1)[-1] == b"sdr-workbench" for arg in argv[:2])
        module = argv[1:3] == [b"-m", b"workbench"]
        if not (console_script or module):
            return None
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None
    return state


def live_address(data_dir: Path) -> tuple[str, int] | None:
    state = _live_state(data_dir)
    return None if state is None else (state["host"], state["port"])


def live_tls(data_dir: Path) -> bool | None:
    """Whether the live server serves HTTPS; None when no server is live (or its record is unreadable)."""
    state = _live_state(data_dir)
    return None if state is None else state.get("tls") is True


def live_public_url(data_dir: Path, configured: str | None) -> str | None:
    """The public address of the live server; with no server live, the one the config would give it."""
    state = _live_state(data_dir)
    return configured if state is None else state.get("public_url")


def live_auth(data_dir: Path, configured: str) -> str:
    """How the live server's public address signs in; with no server live, the config's setting."""
    state = _live_state(data_dir)
    auth = configured if state is None else state.get("auth", "token")
    return auth if auth in ("token", "cloudflare", "off") else "token"


def pairing_public_url(public_url: str | None, auth: str) -> str | None:
    """The public address a pairing link may use: only in token mode, where the public address takes the token."""
    return public_url if auth == "token" else None


PUBLIC_NEEDS_NO_PAIRING = {
    "cloudflare": "The public address needs no pairing: it signs in through Cloudflare Access",
    "off": "The public address needs no pairing (auth is off)",
}
_AUTH_OFF_WARNING = (
    "WARNING: auth is off for the public address {url}: the workbench asks nothing of a request there. "
    "Anything that reaches the proxy without passing Cloudflare (or whatever signs in in front of it) gets in."
)
_AUTH_CLOUDFLARE = "The public address {url} signs in through Cloudflare Access (team {team})"


def authority_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def pairing_url(host: str, port: int, token: str, *, tls: bool = False, public_url: str | None = None) -> str:
    """The link that pairs a browser: at the public address when one is configured, else at the listener."""
    base = public_url or f"{'https' if tls else 'http'}://{authority_host(host)}:{port}/"
    return f"{base}?{urlencode({'t': token})}"


class _Server(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, wb: Workbench):
        super().__init__(config)
        self.wb = wb

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets=sockets)
        if not self.started:
            return
        cfg = self.wb.cfg
        write_server_json(
            cfg.data_dir,
            cfg.bind,
            cfg.port,
            started=self.wb.started,
            tls=self.wb.tls,
            public_url=cfg.public_url,
            auth=cfg.auth,
        )
        token = self.wb.tokens.current()
        public = pairing_public_url(cfg.public_url, cfg.auth)
        print(pairing_url(cfg.bind, cfg.port, token, tls=self.wb.tls, public_url=public), flush=True)

    async def shutdown(self, sockets=None) -> None:
        try:
            await super().shutdown(sockets=sockets)
        finally:
            # Uvicorn can re-raise SIGTERM after shutdown, before run() returns.
            (self.wb.cfg.data_dir / "server.json").unlink(missing_ok=True)


def serve(
    cfg: Config,
    address: IPv4Address | IPv6Address,
    port: int,
    *,
    demo: bool,
    demo_iq: Path | None,
    demo_scenario: Path | None = None,
    tls: bool = False,
) -> None:
    from workbench.server.app import create_app

    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    with acquire_lock(cfg.data_dir), socket.socket(family, socket.SOCK_STREAM) as listener:
        host = str(address)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            listener.bind((host, port))
        except OSError as exc:
            raise ServerError(f"Could not listen on {authority_host(host)}:{port}: {exc.strerror or exc}") from None

        cfg = replace(cfg, bind=host, port=listener.getsockname()[1])
        # One listener, TLS only: a plain-HTTP request to the port fails and is never redirected.
        files = tls_files.ensure(cfg.data_dir, host) if tls else None
        if tls:
            print(_HTTPS_ON_STDERR, file=sys.stderr, flush=True)
        if cfg.auth == "off":
            print(_AUTH_OFF_WARNING.format(url=cfg.public_url), file=sys.stderr, flush=True)
        elif cfg.auth == "cloudflare":
            print(_AUTH_CLOUDFLARE.format(url=cfg.public_url, team=cfg.cloudflare["team"]), file=sys.stderr, flush=True)
        app = create_app(cfg, demo=demo, demo_iq=demo_iq, demo_scenario=demo_scenario)
        wb = app.state.wb
        wb.tls = tls
        wb.tokens.current()
        config = uvicorn.Config(
            app,
            host=cfg.bind,
            port=cfg.port,
            workers=1,
            proxy_headers=False,
            access_log=False,
            ssl_certfile=str(files.cert) if files else None,
            ssl_keyfile=str(files.key) if files else None,
        )
        try:
            _Server(config, wb).run(sockets=[listener])
        except KeyboardInterrupt:
            # Uvicorn re-raises Ctrl-C once the app has shut down (recorders stopped): say so, no traceback.
            print("Workbench stopped.", flush=True)
        finally:
            (cfg.data_dir / "server.json").unlink(missing_ok=True)
