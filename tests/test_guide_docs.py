"""The guide's pictures and links must resolve."""

import re
from pathlib import Path

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "guide"
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s#]+)(?:#[^)]*)?\)")
PAGES = sorted(GUIDE.glob("*.md"))


def test_every_image_has_alt_text_and_exists():
    for page in PAGES:
        for alt, target in IMAGE.findall(page.read_text(encoding="utf-8")):
            assert alt.strip(), f"{page.name}: image {target} has no alt text"
            assert (page.parent / target).is_file(), f"{page.name}: missing image {target}"


def test_every_relative_link_resolves():
    for page in PAGES:
        for target in LINK.findall(page.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("mailto:"):
                continue
            assert (page.parent / target).exists(), f"{page.name}: broken link {target}"


def test_every_picture_is_used():
    used = {target for page in PAGES for _, target in IMAGE.findall(page.read_text(encoding="utf-8"))}
    unused = [p.name for p in (GUIDE / "img").glob("*.png") if f"img/{p.name}" not in used]
    assert not unused, f"pictures no page shows: {unused}"
