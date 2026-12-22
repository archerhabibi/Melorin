"""A dependency-audit exception must stay narrow and temporary (docs/06, ADR-R4)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
ADVISORY = "GHSA-rr9w-vmjp-9cg9"  # pillow: ImageMath division / modulo crash, no fixed release on 2026-12-22


def test_only_the_reviewed_advisory_is_ignored():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert re.findall(r"--ignore-vuln[ =]+(\S+)", ci) == [ADVISORY] * 2


def test_the_exception_ends_when_pillow_moves():
    for lock in ("requirements.txt", "requirements-dev.txt"):
        text = (ROOT / "apps/api" / lock).read_text(encoding="utf-8")
        assert "pillow==13.0.0 " in text, f"pillow changed in {lock}: drop --ignore-vuln {ADVISORY} from ci.yml (ADR-R4)"


def test_the_reason_for_the_exception_still_holds():
    folders = ("apps/api/melorin", "apps/telegram-main", "apps/telegram-reseller", "scripts")
    users = [
        str(path.relative_to(ROOT))
        for folder in folders
        for path in (ROOT / folder).rglob("*.py")
        if "ImageMath" in path.read_text(encoding="utf-8")
    ]
    assert users == [], f"ImageMath is used, so {ADVISORY} can no longer be ignored (ADR-R4)"
