import os
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryFile

from workbench.recorder.counters import BUFFER_BYTES

# rtl_sdr stores the byte limit in an unsigned 32-bit counter.
_MAX_RTL_SDR_SAMPLES = (2**32 - 1) // 2


def build_argv(tune_hz: int, sample_rate: int, gain_db: float | str, ppm: int, samples: int, path: Path | str):
    gain = "0" if gain_db == "auto" else str(gain_db)
    if float(gain).is_integer():
        gain = str(int(float(gain)))
    return [
        "rtl_sdr",
        "-f",
        str(tune_hz),
        "-s",
        str(sample_rate),
        "-g",
        gain,
        "-p",
        str(ppm),
        "-b",
        str(BUFFER_BYTES),
        "-n",
        str(samples),
        str(path),
    ]


def classify_rtl(stderr: str, *, user_stop: bool, nbytes: int, returncode: int | None, elapsed: float, max_s: float):
    """Translate the receiver's diagnostics while leaving the raw output in the log."""
    low = (stderr or "").lower()
    if any(text in low for text in ("usb_claim", "device busy", "resource busy", "access denied")):
        return "Dongle busy: another program has it open"
    if "no supported device" in low or "failed to open" in low:
        return "Dongle missing"
    if "no space" in low or "disk full" in low:
        return "Disk full"
    if any(text in low for text in ("library error", "read failed", "short write")):
        return "rtl_sdr exited early"
    if user_stop and returncode in (0, None, -signal.SIGTERM):
        return None
    if returncode not in (0, None) and (nbytes < max(1000, int(elapsed * 1000)) or elapsed + 1 < max_s):
        return "rtl_sdr exited early"
    if returncode in (0, None) and elapsed + 1 < max_s and nbytes < 1000:
        return "rtl_sdr wrote nothing"
    return None


def capture(args, write, stopped) -> None:
    # An armed recorder discards samples until told to write, so rtl_sdr cannot count the limit for it.
    unlimited = args.max_samples > _MAX_RTL_SDR_SAMPLES or getattr(args, "armed", False)
    argv = build_argv(args.freq, args.rate, args.gain, args.ppm, 0 if unlimited else args.max_samples, "-")
    started = time.monotonic()
    nbytes = 0
    with TemporaryFile() as log:
        try:
            child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log)
        except FileNotFoundError:
            raise RuntimeError("rtl_sdr is missing. Install the RTL-SDR tools.") from None

        with child.stdout:
            try:
                pending = b""
                while not stopped():
                    if not select.select([child.stdout], [], [], 0.1)[0]:
                        continue
                    chunk = os.read(child.stdout.fileno(), BUFFER_BYTES - len(pending))
                    if not chunk:
                        break
                    data = pending + chunk
                    end = len(data) // 2 * 2
                    nbytes += write(data[:end])
                    if unlimited and nbytes == args.max_samples * 2:
                        break
                    pending = data[end:]
                reached_limit = unlimited and nbytes == args.max_samples * 2
                if not stopped() and not reached_limit:
                    child.wait()
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                log.seek(0)
                diagnostics = log.read(65536).decode("utf-8", errors="replace")
                log.seek(0)
                shutil.copyfileobj(log, sys.stderr.buffer)
                sys.stderr.buffer.flush()

    rc = child.returncode
    cancelled = (stopped() or reached_limit) and rc in (0, -signal.SIGTERM)
    error = classify_rtl(
        diagnostics,
        user_stop=cancelled,
        nbytes=nbytes,
        returncode=rc,
        elapsed=time.monotonic() - started,
        max_s=args.max_samples / args.rate,
    )
    if not cancelled and not error and (rc != 0 or nbytes < args.max_samples * 2):
        error = "rtl_sdr exited early" if nbytes else "rtl_sdr wrote nothing"
    if error:
        raise RuntimeError(error)
