import argparse
import errno
import signal
import sys
import time
from pathlib import Path

from workbench.recorder.counters import Counters
from workbench.store.runs import write_json


def _arguments():
    parser = argparse.ArgumentParser(description="Record receive-only unsigned IQ samples")
    parser.add_argument("--source", choices=("librtlsdr", "rtl_sdr", "demo"), required=True)
    parser.add_argument("--freq", type=int, required=True)
    parser.add_argument("--rate", type=int, required=True)
    parser.add_argument("--gain", type=lambda value: "auto" if value == "auto" else float(value), required=True)
    parser.add_argument("--ppm", type=int, required=True)
    parser.add_argument("--dagc", choices=("on", "off"), required=True)
    parser.add_argument("--max-samples", type=int, required=True)
    parser.add_argument("--demo-iq", type=Path)
    parser.add_argument("--demo-scenario", type=Path)
    parser.add_argument("--offset", type=int, default=50000)
    parser.add_argument("--wait-for-start", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--armed",
        action="store_true",
        help="open the device and read, but write nothing until SIGUSR1 arrives (then from the next buffer)",
    )
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.rate <= 0 or args.max_samples <= 0:
        parser.error("Sample rate and sample limit must be positive")
    return args


def main():
    args = _arguments()
    stop = False

    def terminate(_signal, _frame):
        nonlocal stop
        stop = True

    go = not args.armed

    def begin(_signal, _frame):
        nonlocal go
        go = True

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    if args.armed:
        signal.signal(signal.SIGUSR1, begin)

    # EOF means the server died before it could save our process identity.
    if args.wait_for_start and (sys.stdin.buffer.read(1) != b"\x01" or stop):
        return 0

    counters = Counters(args.rate)
    meta_path = args.output.with_name("rec.json")
    source = args.source
    error = None
    first_buffer_unix = None
    first_buffer_samples = None
    last_save = None
    armed_saved = False

    def save(state):
        write_json(
            meta_path,
            {
                "state": state,
                "source": source,
                **counters.snapshot(),
                "first_buffer_unix": first_buffer_unix,
                "first_buffer_samples": first_buffer_samples,
                "digital_agc": source == "librtlsdr" and args.dagc == "on",
                "error": error,
            },
        )

    try:
        with args.output.open("wb", buffering=0) as iq:

            def write(data: bytes) -> int:
                nonlocal first_buffer_unix, first_buffer_samples, last_save, armed_saved
                if not go:
                    # Armed: the device is open and streaming. Say so once, and keep nothing.
                    if not armed_saved:
                        armed_saved = True
                        save("armed")
                    return 0
                limit = (args.max_samples - counters.samples) * 2
                data = data[: min(len(data) // 2 * 2, limit)]
                if not data:
                    return 0
                now = time.monotonic()
                pending = memoryview(data)
                while pending:
                    pending = pending[iq.write(pending) :]
                counters.on_buffer(data, now)
                if first_buffer_unix is None:
                    first_buffer_unix = time.time() - (time.monotonic() - now)
                    first_buffer_samples = len(data) // 2
                if last_save is None or now - last_save >= 1:
                    save("recording")
                    last_save = now
                return len(data)

            def stopped():
                return stop

            write.waiting = lambda: not go  # sources that read a file keep their place while this is true

            if source == "librtlsdr":
                from workbench.recorder import librtlsdr

                try:
                    librtlsdr.capture(args, write, stopped)
                except librtlsdr.LibraryMissing as exc:
                    print(exc, file=sys.stderr)
                    source = "rtl_sdr"
            if source == "rtl_sdr":
                from workbench.recorder import fallback

                if not stop:
                    fallback.capture(args, write, stopped)
            if source == "demo":
                from workbench.recorder import demo

                demo.capture(args, write, stopped)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            error = "Disk full"
        elif args.demo_scenario and exc.filename == str(args.demo_scenario):
            error = "Could not read the scenario file"
        elif args.demo_iq and exc.filename == str(args.demo_iq):
            error = "Could not read the demo IQ file"
        else:
            error = "Could not write the recording"
    except RuntimeError as exc:
        error = str(exc)
    if error:
        print(error, file=sys.stderr)
    try:
        save("error" if error else "stopped")
    except OSError as exc:
        print("Disk full" if exc.errno == errno.ENOSPC else "Could not save the recorder status", file=sys.stderr)
        return 1
    return int(error is not None)


if __name__ == "__main__":
    sys.exit(main())
