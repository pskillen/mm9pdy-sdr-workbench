import ctypes as ct

from workbench.recorder.counters import BUFFER_BYTES

_CALLBACK = ct.CFUNCTYPE(None, ct.POINTER(ct.c_ubyte), ct.c_uint32, ct.c_void_p)


class LibraryMissing(RuntimeError):
    pass


def _load():
    # Use the Linux SONAME directly. find_library may start external commands.
    try:
        lib = ct.CDLL("librtlsdr.so.0")
        for name, argtypes in {
            "open": [ct.POINTER(ct.c_void_p), ct.c_uint32],
            "close": [ct.c_void_p],
            "set_sample_rate": [ct.c_void_p, ct.c_uint32],
            "set_center_freq": [ct.c_void_p, ct.c_uint32],
            "set_freq_correction": [ct.c_void_p, ct.c_int],
            "set_tuner_gain_mode": [ct.c_void_p, ct.c_int],
            "get_tuner_gains": [ct.c_void_p, ct.POINTER(ct.c_int)],
            "set_tuner_gain": [ct.c_void_p, ct.c_int],
            "set_agc_mode": [ct.c_void_p, ct.c_int],
            "reset_buffer": [ct.c_void_p],
            "read_async": [ct.c_void_p, _CALLBACK, ct.c_void_p, ct.c_uint32, ct.c_uint32],
            "cancel_async": [ct.c_void_p],
        }.items():
            function = getattr(lib, f"rtlsdr_{name}")
            function.argtypes = argtypes
            function.restype = ct.c_int
    except (OSError, AttributeError):
        raise LibraryMissing("librtlsdr could not be loaded. Using rtl_sdr.") from None
    return lib


def _configure(lib, dev, args):
    def check(result: int, setting: str) -> None:
        if result < 0:
            raise RuntimeError(f"Could not set {setting} on the dongle")

    check(lib.rtlsdr_set_sample_rate(dev, args.rate), "sample rate")
    check(lib.rtlsdr_set_center_freq(dev, args.freq), "frequency")
    if args.ppm:
        # librtlsdr returns -2 when the correction already matches.
        result = lib.rtlsdr_set_freq_correction(dev, args.ppm)
        if result != -2:
            check(result, "frequency correction")
    check(lib.rtlsdr_set_tuner_gain_mode(dev, args.gain != "auto"), "gain mode")
    if args.gain != "auto":
        count = lib.rtlsdr_get_tuner_gains(dev, None)
        if count <= 0:
            raise RuntimeError("Could not read the dongle's gain settings")
        gains = (ct.c_int * count)()
        if lib.rtlsdr_get_tuner_gains(dev, gains) != count:
            raise RuntimeError("Could not read the dongle's gain settings")
        nearest = min(gains, key=lambda value: abs(value - args.gain * 10))
        check(lib.rtlsdr_set_tuner_gain(dev, nearest), "tuner gain")
    check(lib.rtlsdr_set_agc_mode(dev, args.dagc == "on"), "digital AGC")
    if lib.rtlsdr_reset_buffer(dev) < 0:
        raise RuntimeError("Could not reset the dongle's receive buffer")


def capture(args, write, stopped) -> None:
    if stopped():
        return
    lib = _load()
    dev = ct.c_void_p()
    result = lib.rtlsdr_open(ct.byref(dev), 0)
    if result in (-3, -6):
        raise RuntimeError("Dongle busy: another program has it open")
    if result < 0:
        raise RuntimeError("Dongle missing" if result in (-1, -4) else "Could not open the dongle")

    remaining = args.max_samples * 2
    skip = 2
    failure = None

    @_CALLBACK
    def on_data(buffer, length, _context):
        nonlocal remaining, skip, failure
        if stopped() or failure is not None:
            lib.rtlsdr_cancel_async(dev)
            return
        if skip:
            skip -= 1
            return
        try:
            remaining -= write(ct.string_at(buffer, min(length, remaining)))
        except Exception as exc:  # noqa: BLE001 - ctypes would otherwise swallow callback exceptions.
            failure = exc
        if not remaining or failure is not None:
            lib.rtlsdr_cancel_async(dev)

    try:
        _configure(lib, dev, args)
        if not stopped():
            result = lib.rtlsdr_read_async(dev, on_data, None, 0, BUFFER_BYTES)
            if failure is not None:
                raise failure
            if not stopped() and (result < 0 or remaining):
                raise RuntimeError("The dongle stopped sending samples")
    finally:
        lib.rtlsdr_close(dev)
