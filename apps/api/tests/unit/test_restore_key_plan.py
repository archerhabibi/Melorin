"""Pure checks of ``restore._key_plan``: which ``.env`` updates a restore asks for, and that key material read out of a bundle is only
accepted when it is a plain token (it is written to ``.env`` through the CLI's ``ENV KEY=VALUE`` lines)."""

from types import SimpleNamespace

import pytest

from melorin.backup import restore
from melorin.backup.errors import BackupError
from melorin.backup.manifest import key_fingerprint

HOST_KEY = "host-key-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
OLD_KEY = "old-key-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB="
HOST_JWT = "h" * 64  # pragma: allowlist secret
BUNDLE_JWT = "b" * 64  # pragma: allowlist secret


def _cfg(**over):
    base = {"encryption_key": HOST_KEY, "encryption_key_previous": (), "jwt_secret": HOST_JWT}
    return SimpleNamespace(**{**base, **over})


def _manifest(*keys: str):
    return SimpleNamespace(key_fingerprints=[key_fingerprint(k) for k in keys])


def test_matching_keys_need_no_key_update():
    action, env, warnings = restore._key_plan(_cfg(), _manifest(HOST_KEY), {"current": HOST_KEY, "previous": []}, False)
    assert (action, env, warnings) == ("none", {}, [])


def test_other_signing_secret_is_carried_over():
    keys = {"current": HOST_KEY, "previous": [], "jwt_secret": BUNDLE_JWT}
    action, env, warnings = restore._key_plan(_cfg(), _manifest(HOST_KEY), keys, False)
    assert action == "none"
    assert env == {"MELORIN_JWT_SECRET": BUNDLE_JWT}
    assert warnings and "sign in again" in warnings[0]


def test_unknown_backup_key_is_added_to_previous():
    keys = {"current": OLD_KEY, "previous": [], "jwt_secret": HOST_JWT}
    action, env, _ = restore._key_plan(_cfg(), _manifest(OLD_KEY), keys, False)
    assert action == "add_previous"
    assert env == {"MELORIN_ENCRYPTION_KEY_PREVIOUS": OLD_KEY}


def test_missing_keys_are_refused_unless_allowed():
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(OLD_KEY), None, False)
    assert exc.value.code == "key_missing"
    action, env, _ = restore._key_plan(_cfg(), _manifest(OLD_KEY), None, True)
    assert (action, env) == ("unreadable", {})


@pytest.mark.parametrize("evil", [OLD_KEY + "\nENV MELORIN_DATABASE_URL=postgresql://evil/db", OLD_KEY + "\r", "a b", "x,y", "", None, 7])
def test_unsafe_encryption_key_in_bundle_is_refused(evil):
    keys = {"current": evil, "previous": []}
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(OLD_KEY), keys, False)
    assert exc.value.code == "bad_keys"


def test_unsafe_previous_key_in_bundle_is_refused():
    keys = {"current": OLD_KEY, "previous": ["fine", "bad\nENV X=1"]}
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(OLD_KEY), keys, False)
    assert exc.value.code == "bad_keys"


@pytest.mark.parametrize(
    "evil",
    [
        BUNDLE_JWT + "\nENV MELORIN_REDIS_URL=redis://evil",
        "two words",
        BUNDLE_JWT + "\x00",
        "a$(id)",  # compose would interpolate it
        "a#b",
        "it's",
        'q"q',
        "back\\slash",
        "a,b",
        "x" * 513,
        5,  # str() used to turn these into plain-looking text
        ["list"],
        {"k": "v"},
        True,
    ],
)
def test_unsafe_signing_secret_in_bundle_is_refused(evil):
    keys = {"current": HOST_KEY, "previous": [], "jwt_secret": evil}
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(HOST_KEY), keys, False)
    assert exc.value.code == "bad_keys"


@pytest.mark.parametrize("keys", [["not", "a", "dict"], "text", 5])
def test_keys_file_of_the_wrong_shape_is_refused(keys):
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(OLD_KEY), keys, False)
    assert exc.value.code == "bad_keys"


def test_previous_of_the_wrong_type_is_refused():
    with pytest.raises(BackupError) as exc:
        restore._key_plan(_cfg(), _manifest(OLD_KEY), {"current": OLD_KEY, "previous": "oops"}, False)
    assert exc.value.code == "bad_keys"


@pytest.mark.parametrize("good", ["a" * 64, "AbC-_+/=.~0123", "x"])
def test_real_looking_tokens_are_accepted(good):
    keys = {"current": HOST_KEY, "previous": [], "jwt_secret": good}
    action, env, _ = restore._key_plan(_cfg(), _manifest(HOST_KEY), keys, False)
    assert action == "none" and env == {"MELORIN_JWT_SECRET": good}


def test_the_engine_only_ever_asks_for_two_env_keys():
    """The CLI accepts exactly these two names (scripts/lib/backup_cli.sh); if the engine learns a third, both sides must change together."""
    keys = {"current": OLD_KEY, "previous": [], "jwt_secret": BUNDLE_JWT}
    _, env, _ = restore._key_plan(_cfg(), _manifest(OLD_KEY), keys, False)
    assert set(env) <= {"MELORIN_ENCRYPTION_KEY_PREVIOUS", "MELORIN_JWT_SECRET"}
