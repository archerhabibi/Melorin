"""``melorin backup prune`` must say something when there is nothing to remove, otherwise the operator cannot tell it ran."""

from __future__ import annotations

import argparse
from types import SimpleNamespace

from melorin.backup import catalog, cli


def test_prune_says_so_when_nothing_is_removed(monkeypatch, capsys):
    monkeypatch.setattr(catalog, "prune", lambda cfg, dry_run=False: [])
    assert cli._cmd_prune(argparse.Namespace(dry_run=True), object()) == cli.EXIT_OK
    assert "nothing to remove" in capsys.readouterr().err


def test_prune_lists_what_it_would_remove_and_stays_quiet_about_nothing(monkeypatch, capsys):
    monkeypatch.setattr(catalog, "prune", lambda cfg, dry_run=False: [SimpleNamespace(name="melorin-old.mbk.age")])
    assert cli._cmd_prune(argparse.Namespace(dry_run=True), object()) == cli.EXIT_OK
    err = capsys.readouterr().err
    assert "would remove melorin-old.mbk.age" in err and "nothing to remove" not in err
