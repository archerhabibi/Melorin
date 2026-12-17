"""``Manifest.from_json`` must turn every wrong-typed or out-of-range number into ``bad_manifest``, never into another exception.

The signature is judged before the manifest is parsed, so only a signer can produce such a manifest; the check exists so that a signer
bug (or a future change of the order) shows up as one clean refusal instead of a traceback, and so that a size or a count can never be
negative, fractional or a boolean in the tool that sizes the disk check and the checksum comparison from them.
"""

import json

import pytest

from melorin.backup.errors import BackupError
from melorin.backup.manifest import Manifest

from tests.unit.test_backup_manifest_bundle import _manifest

_BAD_NUMBER = [
    float("inf"),  # json.dumps writes Infinity; int(inf) raised OverflowError
    float("-inf"),
    1e999,
    float("nan"),
    -1,
    True,
    1.9,
    "12",
    None,
]


@pytest.mark.parametrize("field", ["dump_size", "storage_files", "storage_bytes", "db_bytes"])
@pytest.mark.parametrize("bad", _BAD_NUMBER, ids=repr)
def test_scalar_numbers_must_be_non_negative_integers(field, bad):
    data = json.loads(_manifest().to_json())
    data[field] = bad
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(data).encode())
    assert exc.value.code == "bad_manifest"


@pytest.mark.parametrize("bad", _BAD_NUMBER, ids=repr)
def test_row_counts_must_be_non_negative_integers(bad):
    data = json.loads(_manifest().to_json())
    data["row_counts"] = {"users": bad}
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(data).encode())
    assert exc.value.code == "bad_manifest"


@pytest.mark.parametrize("bad", ["false", "true", 1, 0, None, []], ids=repr)
def test_keys_included_must_be_a_boolean(bad):
    data = json.loads(_manifest().to_json())
    data["keys_included"] = bad
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(data).encode())
    assert exc.value.code == "bad_manifest"


def test_zero_is_a_valid_size_and_count():
    m = _manifest(dump_size=0, storage_files=0, storage_bytes=0, db_bytes=0, row_counts={"users": 0}, keys_included=False)
    assert Manifest.from_json(m.to_json()) == m
