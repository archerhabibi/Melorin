"""The restore's own leftovers are cleaned up; nothing else that lives next to the uploads folder is."""

from __future__ import annotations

from melorin.backup import restore


def test_only_folders_named_like_our_staging_area_are_removed(tmp_path):
    """Review finding: ``.restore-*`` was removed wholesale from the parent of the uploads folder, which is not the restore's alone."""
    ours = tmp_path / ".restore-20261214T120000Z"
    (ours / "storage").mkdir(parents=True)
    (ours / "storage" / "half-extracted").write_bytes(b"x")
    keep_dir = tmp_path / ".restore-notes"
    keep_dir.mkdir()
    (keep_dir / "important.txt").write_text("keep me")
    keep_file = tmp_path / ".restore-20261214T120000Z.txt"
    keep_file.write_text("a file, not a staging folder")
    linked = tmp_path / ".restore-20261214T130000Z"
    linked.symlink_to(keep_dir, target_is_directory=True)

    restore._clear_stale_staging(tmp_path)

    assert not ours.exists()
    assert (keep_dir / "important.txt").read_text() == "keep me"
    assert keep_file.exists()
    assert linked.is_symlink() and (keep_dir / "important.txt").exists()  # a link is never followed into


def test_a_missing_parent_is_not_an_error(tmp_path):
    restore._clear_stale_staging(tmp_path / "nowhere")
