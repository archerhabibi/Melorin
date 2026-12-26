#!/usr/bin/env bash
# The terminal menu, driven through a real pseudo-terminal inside a THROW-AWAY container: no network, no docker socket, and a
# fake `docker` that only records its calls. melorin.sh must never run against a real docker from a test: docker-compose.yml
# fixes `name: melorin`, so any copy of the menu would control the live stack of that host.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${MELORIN_TEST_IMAGE:-python:3.12-bookworm}"
command -v docker >/dev/null || { echo "test_menu.sh needs docker to create its sandbox" >&2; exit 1; }
exec docker run --rm --network none --memory 512m --cpus 1 -e MELORIN_MENU_SANDBOX=1 -v "$SRC:/src:ro" "$IMAGE" \
  python3 -I /src/scripts/menu_driver.py "$@"
