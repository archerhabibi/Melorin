#!/usr/bin/env python3
"""Turn the end of a failed CI drill into GitHub error annotations.

    python3 -I scripts/ci_annotate_failure.py "menu drill" drill.log      (.github/workflows/e2e-server.yml)

Job logs need a signed-in GitHub user; annotations of a public repository can be read without a token, so whoever continues the work
can see why an intermittent drill failed. Annotations are public: lines that can carry a secret are dropped and long random-looking
values are masked, although the drills only ever hold throw-away secrets.
"""

import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>78]")
SENSITIVE = re.compile(r"(?i)password|passwd|totp|AGE-SECRET-KEY|authorization|\w*(secret|token|key)\w*\s*[=:]\s*\S|://[^/\s:]+:[^@\s]+@")
RANDOM = re.compile(r"[A-Za-z0-9+_=-]{32,}")
CHUNK, CHUNKS = 3500, 3  # one annotation is cut off when it is too long


def redact(text):
    lines = []
    for line in ANSI.sub("", text).replace("\r", "\n").splitlines():
        line = line.rstrip()
        if line:
            lines.append("<masked line>" if SENSITIVE.search(line) else RANDOM.sub("<masked>", line))
    return "\n".join(lines)


def annotations(title, text):
    clean = redact(text)
    steps = [line[3:] for line in clean.splitlines() if line.startswith(">> ")]
    tail = clean[-CHUNK * CHUNKS :]
    parts = [tail[max(end - CHUNK, 0) : end] for end in range(len(tail), 0, -CHUNK)]  # newest first
    parts = parts or ["the drill printed nothing"]
    parts[0] = f"last step: {steps[-1] if steps else 'none reached'}\n{parts[0]}"
    for number, part in enumerate(parts, 1):
        escaped = part.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        yield f"::error title={title} ({number} of {len(parts)}, 1 is the end)::{escaped}"


def main():
    title, path = sys.argv[1], sys.argv[2]
    try:
        with open(path, errors="replace") as handle:
            text = handle.read()
    except OSError as error:
        text = f"no drill output: {error}"
    for line in annotations(title, text):
        print(line)


if __name__ == "__main__":
    main()
