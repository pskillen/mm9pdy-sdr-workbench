"""K5 TEXT packet analyser. See textk5.md."""

import sys

from workbench.analysis import text_results as text_common
from workbench.analysis.result import source_sha256

NAME = "textk5"
VERSION = "1.1.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Reads K5 messages and checks their CRC. Off unless the project turns it on."
OPTIONS = text_common.OPTIONS
VALUES = text_common.declarations(NAME, text_common.COMMON + text_common.EYE + text_common.K5)


def run(key, *, expect=False):
    return text_common.run(sys.modules[__name__], key, "k5", expect)
