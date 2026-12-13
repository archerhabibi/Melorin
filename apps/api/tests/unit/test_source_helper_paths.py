"""The source-reading helper of the contract tests must not depend on where the repository is checked out."""

from _source import web_file


def test_web_file_resolves_a_moved_file_when_the_checkout_lives_under_a_directory_named_src(tmp_path):
    repo = tmp_path / "src" / "melorin-py" / "apps"  # e.g. ~/src/melorin-py: a very common developer layout
    moved = repo / "admin-web" / "src" / "features" / "dashboard" / "Dashboard.tsx"
    moved.parent.mkdir(parents=True)
    moved.write_text("export {}")
    other = repo / "store-web" / "src" / "Dashboard.tsx"  # same name elsewhere in the repo must not make the lookup ambiguous
    other.parent.mkdir(parents=True)
    other.write_text("export {}")
    assert web_file(repo / "admin-web" / "src" / "Dashboard.tsx") == moved


def test_web_file_returns_the_path_unchanged_when_it_exists_or_is_not_an_admin_web_path(tmp_path):
    here = tmp_path / "admin-web" / "src" / "App.tsx"
    here.parent.mkdir(parents=True)
    here.write_text("export {}")
    assert web_file(here) == here
    elsewhere = tmp_path / "store-web" / "src" / "Missing.tsx"
    assert web_file(elsewhere) == elsewhere
