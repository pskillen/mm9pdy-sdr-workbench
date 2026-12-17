"""5RM and encrypted TEXT packet analyser. See text5rm.md."""

import sys

from workbench.analysis import text_results as text_common
from workbench.analysis.result import source_sha256

NAME = "text5rm"
VERSION = "1.1.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Reads 5RM messages and encrypted headers. Off unless the project turns it on."
OPTIONS = text_common.OPTIONS
VALUES = text_common.declarations(NAME, text_common.COMMON + text_common.EYE + text_common.FIVE)


def run(key, *, expect=False):
    return text_common.run(sys.modules[__name__], key, "5rm", expect)
