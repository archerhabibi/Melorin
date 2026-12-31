"""A store moved to another bot must not inherit the old bot's update counter or half-finished steps."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner import TelegramRunner  # noqa: E402


@pytest.fixture(autouse=True)
def core_env(monkeypatch):
    monkeypatch.setenv("MELORIN_CORE_URL", "http://core.invalid")
    monkeypatch.setenv("MELORIN_BOT_SERVICE_SECRET", "s")


def runner(tmp_path, token):
    return TelegramRunner(token=token, offset_file=tmp_path / "offset.json")


def leave_behind(tmp_path, token="111:old"):
    old = runner(tmp_path, token)
    old._save_offset(900_000)
    old._set_state("42", {"step": "receipt"})


def test_the_same_bot_resumes_where_it_was(tmp_path):
    leave_behind(tmp_path)
    again = runner(tmp_path, "111:regenerated-secret")
    assert again.offset == 900_000 and again.state["42"] == {"step": "receipt"}


def test_another_bot_starts_fresh(tmp_path):
    leave_behind(tmp_path)
    new = runner(tmp_path, "222:new")
    assert new.offset is None and new.state == {}
    new._save_offset(7)
    assert runner(tmp_path, "222:new").offset == 7 and runner(tmp_path, "222:new").state == {}


def test_a_counter_without_an_owner_is_ignored(tmp_path):
    (tmp_path / "offset.json").write_text(json.dumps({"offset": 900_000}))
    assert runner(tmp_path, "111:x").offset is None


def test_the_secret_half_of_the_token_is_not_written(tmp_path):
    leave_behind(tmp_path, "111:very-secret")
    assert "very-secret" not in (tmp_path / "offset.json").read_text()
