import ctypes
import resource

VERSION = "1.0.0"


def analyse(keyup, ctx):
    names = ("RLIMIT_AS", "RLIMIT_CPU", "RLIMIT_NOFILE", "RLIMIT_FSIZE")
    values = {name: resource.getrlimit(getattr(resource, name))[1] for name in names}
    signal_number = ctypes.c_int(-1)
    ctypes.CDLL(None).prctl(2, ctypes.byref(signal_number))  # PR_GET_PDEATHSIG
    values["pdeathsig"] = signal_number.value
    values["soft_as"] = resource.getrlimit(resource.RLIMIT_AS)[0]
    return {"values": values}
