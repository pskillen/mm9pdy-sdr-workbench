import argparse
import ipaddress
import json
import sys
import webbrowser
from pathlib import Path

import segno

from workbench import decoders, tls
from workbench.analysis import analog_options, digital_options, plugins
from workbench.analysis.builtins import DIGITAL_MODES, MODES
from workbench.config import Config, ConfigError, load_config, resolve_tls
from workbench.paths import default_config_path
from workbench.project import Problem, builtin_projects, read_project, registry, validate_project
from workbench.project.registry import _read as read_raw_config
from workbench.project.registry import _write as write_raw_config
from workbench.secret import SecretError, TokenSource, rotate_token
from workbench.server.runtime import (
    PUBLIC_NEEDS_NO_PAIRING,
    ServerError,
    live_address,
    live_auth,
    live_public_url,
    live_tls,
    pairing_public_url,
    pairing_url,
)
from workbench.store.runs import write_json


def _bind_address(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    wildcard_error = "Refusing to listen on every interface: name one LAN address, e.g. --lan 192.168.1.20"
    if value in ("*", ""):
        raise ServerError(wildcard_error)
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise ServerError(f"Use a numeric LAN or loopback address: {value}") from None

    if address.is_unspecified:
        raise ServerError(wildcard_error)
    if isinstance(address, ipaddress.IPv6Address) and (address.scope_id or address.ipv4_mapped):
        raise ServerError(f"Use an unscoped IPv6 address or a native IPv4 address: {value}")
    if not address.is_loopback and (not address.is_private or address.is_multicast or address.is_reserved):
        raise ServerError(f"Refusing to listen on {value}: use a private LAN or loopback address")
    return address


def _token(args: argparse.Namespace, cfg: Config) -> int:
    if args.rotate:
        if not args.yes:
            print("Every paired browser will be signed out. Rotate? [y/N] ", file=sys.stderr, end="", flush=True)
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                return 0
        token = rotate_token(cfg.data_dir)
    else:
        token = TokenSource(cfg.data_dir).current()
    print(token)
    return 0


def _paired_address(cfg: Config) -> tuple[str, int]:
    address = live_address(cfg.data_dir)
    if address is None:
        address = cfg.bind, cfg.port
        print("server not running: this is the address it will use", file=sys.stderr)
    host, port = address
    return str(_bind_address(host)), port


def _paired_tls(cfg: Config, host: str) -> bool:
    """The live server's scheme, else the one the config would give a server on `host`."""
    live = live_tls(cfg.data_dir)
    return live if live is not None else resolve_tls(cfg.tls, host)


def _pair(args: argparse.Namespace, cfg: Config) -> int:
    host, port = _paired_address(cfg)
    token = TokenSource(cfg.data_dir).current()
    secure = _paired_tls(cfg, host)
    auth = live_auth(cfg.data_dir, cfg.auth)
    public = pairing_public_url(live_public_url(cfg.data_dir, cfg.public_url), auth)
    url = pairing_url(host, port, token, tls=secure, public_url=public)
    if args.json:
        print(json.dumps({"url": url, "host": host, "port": port, "token": token, "auth": auth}))
    else:
        print(url)
        if not args.no_qr:
            segno.make_qr(url).terminal(compact=True)
    if auth != "token":
        print(PUBLIC_NEEDS_NO_PAIRING[auth], file=sys.stderr)
    if not public and ipaddress.ip_address(host).is_loopback:
        print("LAN is off: start with `--lan <address>` to pair a phone", file=sys.stderr)
    return 0


def _serve(args: argparse.Namespace, cfg: Config) -> int:
    from workbench.server.runtime import serve

    address = _bind_address(args.lan if args.lan is not None else cfg.bind)
    port = args.port if args.port is not None else cfg.port
    if not 0 <= port <= 65535:
        raise ServerError("--port must be an integer from 0 to 65535")
    secure = args.tls if args.tls is not None else resolve_tls(cfg.tls, str(address))
    serve(
        cfg,
        address,
        port,
        demo=args.demo or args.demo_scenario is not None,
        demo_iq=args.demo_iq,
        demo_scenario=args.demo_scenario,
        tls=secure,
    )
    return 0


def _tls(args: argparse.Namespace, cfg: Config) -> int:
    live = live_address(cfg.data_dir)
    bind = str(_bind_address(live[0] if live else cfg.bind))
    if args.action == "rotate-ca":
        if not args.yes:
            raise ServerError(
                "Rotating makes a new CA: every phone and browser that installed the old one must install the "
                "new one. Run it again with --yes to go ahead."
            )
        files = tls.rotate_ca(cfg.data_dir, bind)
        print("New workbench CA made. Every phone must install it again; restart a running workbench.")
    else:
        files = tls.ensure(cfg.data_dir, bind)
    pem = files.ca.read_bytes()
    fingerprint = tls.fingerprint(pem)
    if args.action == "ca" and args.json:
        print(json.dumps({"path": str(files.ca), "fingerprint": fingerprint, "not_after": tls.not_after(pem)}))
    else:
        print(f"CA certificate: {files.ca}")
        print(f"SHA-256:        {fingerprint}")
        print(f"Expires:        {tls.not_after(pem)}")
        if args.action != "ca":
            print(f"Server certificate made for {bind}.")
    return 0


def _open(args: argparse.Namespace, cfg: Config) -> int:
    address = live_address(cfg.data_dir)
    if address is None:
        print("No workbench is running on this data dir: start it with `sdr-workbench serve`", file=sys.stderr)
        return 1
    host, port = address
    bind = _bind_address(host)
    if not bind.is_loopback:
        raise ServerError("The workbench is configured for a LAN address. Use the link from sdr-workbench pair.")
    url = pairing_url(str(bind), port, TokenSource(cfg.data_dir).current(), tls=_paired_tls(cfg, str(bind)))
    if not webbrowser.open(url):
        raise ServerError("Could not open a browser. Use the link from sdr-workbench pair.")
    return 0


def _print_problems(label: str, items: list[Problem]) -> None:
    for item in items:
        print(f"{label}  {item.where}")
        print(f"       {item.message}")
        print(f"       fix: {item.fix}")


def _validate_results(args: argparse.Namespace) -> int:
    """Check a results file (docs/reference/results-file.md) the way a run would, minus the files it names."""
    from workbench.analysis import external

    try:
        raw, _ = external._read(args.results)  # at most the cap plus one byte, and only from a plain file
    except external.NotPlain:
        print(
            f"{args.results}: not a plain file (a results file is a regular file, not a pipe or device)",
            file=sys.stderr,
        )
        return 2
    except OSError as error:
        print(f"{args.results}: cannot read the file: {error.strerror or error}", file=sys.stderr)
        return 2
    found, problems = external.check_text(raw)
    if args.json:
        print(
            json.dumps(
                {
                    "path": str(args.results),
                    "ok": found is not None,
                    "errors": [{"where": w, "message": m} for w, m in problems],
                },
                indent=2,
            )
        )
    elif problems:
        for where, message in problems:
            print(f"ERROR  {where}: {message}")
        print(f"{args.results}: {len(problems)} error(s)")
    else:
        count = len(found["checks"])
        print(
            f"{args.results}: valid results file ({len(found['values'])} value(s), {count} check(s), {len(found['files'])} file(s) named)"
        )
    return 0 if found is not None else 1


def _validate(args: argparse.Namespace, cfg: Config) -> int:
    if args.results is not None:
        return _validate_results(args)
    report = validate_project(args.path, data_dir=cfg.data_dir)
    if args.json:
        print(json.dumps({"path": str(args.path), **report.as_dict()}, indent=2))
    else:
        _print_problems("ERROR  ", report.errors)
        _print_problems("WARNING", report.warnings)
        counts = f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)"
        print(f"{args.path}: {'no problems' if not report.errors and not report.warnings else counts}")
    return 0 if report.ok else 1


def _project_folder(target: str, cfg: Config) -> Path:
    """A project folder given as a path, or as the id of a built-in or registered project."""
    path = Path(target).expanduser()
    if path.is_dir():
        return path
    for project in builtin_projects(include_demo=True):
        if project.id == target:
            return project.dir
    for folder in cfg.projects:
        project, _problems = read_project(folder)
        if project is not None and project.id == target:
            return folder
    raise ServerError(f"No project folder or registered project called {target!r}")


def _analyser_settings(project, name: str) -> dict:
    """`analysers.<name>` of the project's manifest as the plug-in code reads it (`options`, `references`)."""
    found = project.manifest.analysers.get(name)
    return found.model_dump(exclude={"mode"}) if found is not None else {}


def _builtin_options(project) -> dict:
    """The built-in options and mode settings a project passes to its self-tests."""
    wanted = {"levels": ("silent_rms_hz",), "fm": ("channel", "ctcss_hz"), "lora": ("sf", "bw_hz")}
    found: dict = {}
    for name, keys in wanted.items():
        settings = project.manifest.analysers.get(name)
        given = {key: settings.options[key] for key in keys if settings and key in settings.options}
        if given:
            found[name] = given
    for name in analog_options.VALIDATORS:
        settings = project.manifest.analysers.get(name)
        if settings is not None:
            found[name] = analog_options.normalize(name, settings.options)
    for name in MODES:
        settings = project.manifest.analysers.get(name)
        if settings is None:
            continue
        if name in DIGITAL_MODES and (options := digital_options.normalize(settings.options)):
            found[name] = options
        if settings.mode is not None:
            found.setdefault(name, {})["mode"] = settings.mode
    return found


def _selftest(args: argparse.Namespace, cfg: Config) -> int:
    """Run every custom analyser's self-test on synthetic IQ (no dongle, no run) and record the result."""
    folder = _project_folder(args.project, cfg)
    project, problems = read_project(folder)
    if project is None:
        raise ServerError(f"{folder}: {problems[0].where}: {problems[0].message}" if problems else str(folder))
    limits = plugins.Limits(memory_bytes=cfg.plugin_memory_bytes)
    results = {
        item.name: plugins.run_selftest(
            folder,
            item.name,
            settings=_analyser_settings(project, item.name),
            builtin_options=_builtin_options(project),
            limits=limits,
        )
        for item in project.analysers
    }
    if results:
        target = plugins.selftest_file(cfg.data_dir, project.id)
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json(target, results)
    failed = [name for name, result in results.items() if result["status"] in ("fail", "timeout")]
    if args.json:
        print(json.dumps({"project": project.id, "ok": not failed, "analysers": results}, indent=2))
    else:
        for name, result in results.items():
            label = {"pass": "PASS", "fail": "FAIL", "timeout": "TIMEOUT", "none": "NO TEST"}[result["status"]]
            print(f"{label:<8}{name} {result.get('version') or ''}".rstrip())
            if result["status"] in ("fail", "timeout"):
                for line in result["output_tail"].splitlines():
                    print(f"        {line}")
        passed = sum(result["status"] == "pass" for result in results.values())
        if results:
            print(f"{project.id}: {passed} of {len(results)} analyser(s) passed their self-test")
        else:
            print(f"{project.id}: no custom analysers")
    return 1 if failed else 0


def _projects(args: argparse.Namespace, cfg: Config) -> int:
    config_path = args.config if args.config is not None else default_config_path()
    refresh = "A running workbench shows the change after **Refresh projects** (in the project menu)."
    if args.action == "add":
        project = registry.add(args.target, config_path)
        print(f"Registered {project.id}: {project.name} ({project.dir})")
        if live_address(cfg.data_dir) is not None:
            print(refresh)
    elif args.action == "remove":
        folder = registry.remove(args.target, config_path)
        print(f"Removed {args.target} ({folder} and its runs are untouched)")
        if live_address(cfg.data_dir) is not None:
            print(refresh)
    else:
        rows = []
        for project in builtin_projects(include_demo=True):
            rows.append(
                {"id": project.id, "name": project.name, "path": str(project.dir), "builtin": True, "problem": None}
            )
        for folder in cfg.projects:
            project, problems = read_project(folder)
            rows.append(
                {
                    "id": project.id if project else folder.name,
                    "name": project.name if project else "",
                    "path": str(folder),
                    "builtin": False,
                    "problem": None if not problems else f"{problems[0].where}: {problems[0].message}",
                }
            )
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                tag = "built in" if row["builtin"] else (row["problem"] and f"PROBLEM {row['problem']}") or "ok"
                print(f"{row['id']:<24} {row['name']:<32} {tag}  {'' if row['builtin'] else row['path']}".rstrip())
    return 0


def _decoder_config(args: argparse.Namespace) -> tuple[Path, dict]:
    path = (args.config if args.config is not None else default_config_path()).expanduser()
    return path, read_raw_config(path)


def _stored_setting(values: dict, mode: str) -> dict | None:
    found = values.get("decoders")
    return found.get(mode) if isinstance(found, dict) else None


def _mode_of(frames: Path, given: str | None) -> str:
    """The decoder mode of a frames file: `--mode`, else the `format` in its `.json` description, else DMR."""
    if given:
        return given
    try:
        described = json.loads(frames.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "dmr"
    name = described.get("format") if isinstance(described, dict) else None
    if name is None:
        return "dmr"
    mode = decoders.mode_of_format(name)
    if mode is None:
        raise ServerError(f"{frames.with_suffix('.json')} says the format is {name}, which no voice decoder reads")
    return mode


def _frames_of(target: Path, mode: str | None) -> Path:
    """A frames file as given, or a run folder's first key-up of its newest revision that has any (of `mode`, or of
    any mode, DMR first)."""
    if target.is_file():
        return target
    if not target.is_dir():
        raise ServerError(f"{target} is neither a frames file nor a run folder")
    revisions = sorted(
        (int(p.name[4:]), p) for p in (target / "analysis").glob("rev-*") if p.name[4:].isdecimal() and p.is_dir()
    )
    modes = [mode] if mode else list(decoders.MODES)
    for _, folder in reversed(revisions):
        for each in modes:
            frames = folder / decoders.MODES[each]["folder"]
            found = sorted((p for p in frames.glob("*.frames") if p.stem.isdecimal()), key=lambda p: int(p.stem))
            if found:
                return found[0]
        # Fusion uses either decoder contract. Check the sidecar before selecting a file.
        fusion = (p for p in (folder / "ysf").glob("*.frames") if p.stem.isdecimal())
        for path in sorted(fusion, key=lambda p: int(p.stem)):
            if _mode_of(path, None) in modes:
                return path
    label = decoders.MODES[mode]["label"] + " " if mode else ""
    raise ServerError(f"{target} has no {label}frames file in any analysis revision")


def _decoder_test(path: Path, values: dict, args: argparse.Namespace) -> int:
    from workbench.dsp import voice as voice_levels

    frames = _frames_of(args.target, args.mode).resolve()
    mode = _mode_of(frames, args.mode)
    label = decoders.MODES[mode]["label"]
    stored = _stored_setting(values, mode)
    if stored is None:
        raise ServerError(f"No {label} voice decoder is set. Set one with: {decoders.setup_hint(mode)}")
    try:
        setting = decoders.validate(mode, stored)
    except ValueError as error:
        raise ServerError(f"The {label} voice decoder in {path} is not usable: {error}") from None
    try:
        done = decoders.run(setting, frames, mode)
    except decoders.DecoderError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        if error.stderr:
            print("Decoder stderr (last 4 KB):", file=sys.stderr)
            print(error.stderr, file=sys.stderr)
        return 1
    erasures = sum(slot is None for slot in done.slots)
    read = voice_levels.measure(done.pcm, done.slots, decoders.WAV_RATE)
    rms, peak = read["voice_rms_dbfs"], read["voice_peak_dbfs"]
    print(f"Mode:        {label}")
    print(f"Frames file: {frames}")
    print(f"Frames:      {len(done.slots)} ({erasures} erasures)")
    print(f"WAV:         {len(done.pcm) / decoders.WAV_RATE:.2f} s, mono 16-bit {decoders.WAV_RATE} Hz")
    level = "no speech above -55 dBFS" if rms is None else f"{rms:.1f} dBFS RMS"
    print(f"Level:       {level}, peak {'none' if peak is None else f'{peak:.1f} dBFS'}")
    if done.note:
        print(f"Note:        {done.note}")
    if done.stdout:
        print("Decoder stdout (last lines):")
        print("\n".join(f"  {line}" for line in done.stdout.splitlines()[-10:]))
    if done.stderr:
        print("Decoder stderr (last lines):")
        print("\n".join(f"  {line}" for line in done.stderr.splitlines()[-10:]))
    if args.out is not None:
        args.out.write_bytes(done.wav)
        print(f"WAV kept as {args.out}")
    return 0


def _decoder(args: argparse.Namespace) -> int:
    """`decoder set|show|clear|test`: the owner's voice decoders in the workbench config (never a project file)."""
    path, values = _decoder_config(args)
    if args.action == "set":
        mode = args.kind
        label = decoders.MODES[mode]["label"]
        argv = [item for item in args.argv]
        if not argv:
            raise ServerError("decoder set needs the program and its arguments after `--`")
        setting = {"argv": argv}
        if args.timeout is not None:
            setting["timeout_s"] = args.timeout
        try:
            setting = decoders.validate(mode, setting)
        except ValueError as error:
            raise ServerError(f"Not set: {error}") from None
        block = values.get("decoders")
        values["decoders"] = {**(block if isinstance(block, dict) else {}), mode: setting}
        write_raw_config(path, values)
        print(f"{label} voice decoder set ({decoders.program_name(setting)}), timeout {setting['timeout_s']:g} s")
        print("Try it with `sdr-workbench decoder test <frames file or run folder>`.")
        print("A running workbench uses it after it is restarted.")
        return 0
    if args.action == "clear":
        mode = args.kind
        label = decoders.MODES[mode]["label"]
        block = values.get("decoders")
        if isinstance(block, dict) and mode in block:
            block.pop(mode)
            if not block:
                values.pop("decoders")
            write_raw_config(path, values)
            print(f"{label} voice decoder cleared. A running workbench stops using it after it is restarted.")
        else:
            print(f"{label} voice decoder was not set.")
        return 0
    if args.action == "show":
        shown = []
        for mode, info in decoders.MODES.items():
            stored = _stored_setting(values, mode)
            if stored is None:
                shown.append((f"{info['label']} voice decoder: not set", None))
                continue
            try:
                setting = decoders.validate(mode, stored)
            except ValueError as error:
                raise ServerError(f"The {info['label']} voice decoder in {path} is not usable: {error}") from None
            shown.append((f"{info['label']} voice decoder: set ({decoders.program_name(setting)})", setting))
        for line, setting in shown:
            print(line)
            if setting:
                print(f"  argv:    {json.dumps(setting['argv'])}")
                print(f"  timeout: {setting['timeout_s']:g} s")
        if any(setting for _, setting in shown):
            print(f"  config:  {path}")
        return 0
    return _decoder_test(path, values, args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sdr-workbench")
    parser.add_argument("--config", type=Path, help="path to config.json")
    parser.add_argument("--data", type=Path, help="workbench data directory")
    commands = parser.add_subparsers(dest="command", required=True)

    token = commands.add_parser("token", help="print the pairing token")
    token.add_argument("--rotate", action="store_true", help="replace the token and sign out paired browsers")
    token.add_argument("--yes", action="store_true", help="confirm rotation")
    token.set_defaults(handler=_token)

    pair = commands.add_parser("pair", help="print a pairing URL and QR code")
    output = pair.add_mutually_exclusive_group()
    output.add_argument("--no-qr", action="store_true", help="print the URL without a QR code")
    output.add_argument("--json", action="store_true", help="print pairing details as JSON")
    pair.set_defaults(handler=_pair)

    server = commands.add_parser("serve", help="start the workbench")
    server.add_argument("--lan", metavar="ADDRESS", help="listen on one named local interface address")
    server.add_argument("--port", type=int, metavar="N", help="listen on port N, or 0 for a free port")
    server.add_argument(
        "--tls",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="serve HTTPS (default: on for a LAN address, off for loopback; config key tls)",
    )
    server.add_argument("--demo", action="store_true", help="request demo mode")
    server.add_argument("--demo-iq", type=Path, metavar="FILE", help="request a demo IQ file")
    server.add_argument("--demo-scenario", type=Path, metavar="FILE", help="play a JSON test scenario (implies --demo)")
    server.set_defaults(handler=_serve)

    validate = commands.add_parser("validate", help="check a project folder and print every problem with a fix")
    validate.add_argument("path", type=Path, nargs="?", help="the project folder")
    validate.add_argument("--results", type=Path, metavar="FILE", help="check an action's results file instead")
    validate.add_argument("--json", action="store_true", help="print the report as JSON")
    validate.set_defaults(handler=_validate)

    selftest = commands.add_parser("selftest", help="run every analyser's self-test on synthetic IQ (no dongle)")
    selftest.add_argument("project", help="a project folder, or the id of a built-in or registered project")
    selftest.add_argument("--json", action="store_true", help="print the results as JSON")
    selftest.set_defaults(handler=_selftest)

    projects = commands.add_parser("projects", help="list, add or remove registered projects")
    projects.add_argument("action", choices=("list", "add", "remove"))
    projects.add_argument("target", nargs="?", help="a project folder (add) or id (remove)")
    projects.add_argument("--json", action="store_true", help="print the list as JSON")
    projects.set_defaults(handler=_projects)

    certificates = commands.add_parser("tls", help="make or show the workbench's own CA for HTTPS on the LAN")
    certificates.add_argument("action", choices=("setup", "ca", "rotate-ca"))
    certificates.add_argument("--json", action="store_true", help="ca: print the details as JSON")
    certificates.add_argument("--yes", action="store_true", help="rotate-ca: confirm")
    certificates.set_defaults(handler=_tls)

    modes = tuple(decoders.MODES)
    decoder = commands.add_parser(
        "decoder", help="set up, show, clear or test your own voice decoders (dmr, p25, nxdn, dpmr)"
    )
    actions = decoder.add_subparsers(dest="action", required=True)
    put = actions.add_parser("set", help="name a decoder: set dmr [--timeout S] -- /abs/path/prog {frames} {wav}")
    put.add_argument("kind", choices=modes, metavar="mode", help="dmr, p25, nxdn or dpmr")
    put.add_argument("--timeout", type=float, metavar="S", help="seconds before it is stopped (default 60)")
    put.add_argument("argv", nargs="*", help="after `--`: the program (an absolute path) and its arguments")
    actions.add_parser("show", help="print every mode's setting")
    drop = actions.add_parser("clear", help="remove one mode's setting")
    drop.add_argument("kind", choices=modes, metavar="mode", help="dmr, p25, nxdn or dpmr")
    check = actions.add_parser("test", help="run a decoder on one frames file or a run folder")
    check.add_argument("target", type=Path, help="a frames file, or a run folder (its first key-up with frames)")
    check.add_argument("--mode", choices=modes, help="the decoder to use (default: the frames file's .json format)")
    check.add_argument("--out", type=Path, metavar="WAV", help="keep the decoder's WAV here")
    decoder.set_defaults(handler=_decoder)

    browser = commands.add_parser("open", help="open the loopback pairing URL in a browser")
    browser.set_defaults(handler=_open)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate" and args.path is None and args.results is None:
        parser.error("validate needs a project folder, or --results FILE")
    if args.command == "projects" and args.action != "list" and not args.target:
        parser.error(f"projects {args.action} needs a {'folder' if args.action == 'add' else 'project id'}")
    try:
        if args.command == "decoder":
            return _decoder(args)  # reads the raw config: it must work to repair a decoder that no longer loads
        return args.handler(args, load_config(args.config, data=args.data))
    except (ConfigError, SecretError, ServerError, tls.TlsError, registry.RegistryError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
