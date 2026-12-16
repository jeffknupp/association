"""``scripts/check_nicknames.py``'s rule for an abbreviation (Jeff,
2026-12-16): one unambiguous within basketball is held ("mpj", "kcp"), an
ambiguous one is not ("jb" is Jaylen Brown or Jalen Brunson) - so no key that
is its player's initials may be another active player's initials, but for the
two-letter ones listed on purpose."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

from association.query.entities import PLAYER_NICKNAMES, _initials

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    """Import the script by file path, since ``scripts`` is not a package."""
    spec = importlib.util.spec_from_file_location("check_nicknames_under_test", ROOT / "scripts" / "check_nicknames.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()


def test_an_ambiguous_abbreviation_fails_the_check() -> None:
    active = ["Jaylen Brown", "Jalen Brunson", "Michael Porter Jr."]
    assert check.initials_shared({"jb": "Jaylen Brown", "mpj": "Michael Porter Jr."}, active) == {"jb": ["Jalen Brunson"]}
    assert check.initials_shared({"kd": "Kevin Durant"}, ["Kevin Durant", "Kris Dunn"]) == {}


def test_no_key_of_three_letters_is_two_players_initials_on_record() -> None:
    """The nearest the offline suite can hold (the roster, no box scores):
    a key of three letters or more that is its player's initials is no other
    player's initials anywhere on record, and a two-letter one is listed on
    purpose. The script checks the active players against a warehouse."""
    roster = [name for _id, name in json.loads((ROOT / "tests" / "names" / "players.json").read_text()) if name]
    for key, target in PLAYER_NICKNAMES.items():
        if key != _initials(target):
            continue
        if len(key) < 3:
            assert key in check.DELIBERATE_INITIALS, key
            continue
        assert [name for name in roster if _initials(name) == key] == [target], key
