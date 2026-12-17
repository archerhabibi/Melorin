"""A backup that is killed (reboot, OOM, restart, time limit) runs no ``finally``: what it leaves behind must not stay."""

from __future__ import annotations

from melorin.backup import catalog


def _file(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_what_a_dead_create_left_is_removed_at_once(tmp_path):
    dump = _file(tmp_path / ".work-20261217T044221Z-2a859d" / "melorin.dump")  # unencrypted copy of the whole database
    part = _file(tmp_path / "melorin-20261217T044221Z.mbk.age.part")
    meta_part = _file(tmp_path / "melorin-20261217T044221Z.mbk.age.meta.json.part")

    assert catalog.sweep_leftovers(tmp_path) == 3
    assert not dump.parent.exists() and not part.exists() and not meta_part.exists()


def test_a_drill_and_the_published_backups_are_not_touched(tmp_path):
    drill = _file(tmp_path / ".work-drill-ab12cd" / "melorin.dump")  # a drill does not hold the create lock
    bundle = _file(tmp_path / "melorin-20261217T044221Z.mbk.age")
    panel = _file(tmp_path / "panel-20261217T024000Z.tar.age")

    assert catalog.sweep_leftovers(tmp_path) == 0
    assert drill.exists() and bundle.exists() and panel.exists()
    assert catalog.sweep_leftovers(tmp_path, now=drill.parent.stat().st_mtime + 90_000) == 1  # a day later the drill's goes too
    assert not drill.parent.exists() and bundle.exists() and panel.exists()
