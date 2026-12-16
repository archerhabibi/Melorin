"""The admin panel serves backup downloads through nginx, whose root filesystem is read-only: its spool directory is a small tmpfs.

With nginx's default buffering a client slower than the API made it spool the rest of the file there, run out of space after a few
megabytes and end the download early. The browser kept a truncated bundle that no restore accepts.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def test_the_admin_api_proxy_never_spools_a_response_to_disk():
    conf = (ROOT / "apps/admin-web/nginx.conf").read_text(encoding="utf-8")
    location = re.search(r"location /api/ \{([^}]*)\}", conf)
    assert location is not None
    assert "proxy_max_temp_file_size 0;" in location.group(1) or "proxy_buffering off;" in location.group(1)
