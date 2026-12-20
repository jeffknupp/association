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

from association.query.entities import FORMER_NAMES, PLAYER_NICKNAMES, _initials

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


def test_a_former_name_on_record_or_a_later_name_off_it_fails_the_check() -> None:
    """A former legal name is an alias only where the later name is one row
    and the former name none (#598): "chris jackson" held by a player on
    record would be his, never Mahmoud Abdul-Rauf's."""
    names = ["Metta World Peace", "Chris Jackson", "Mahmoud Abdul-Rauf", "Nene "]
    assert check.former_name_faults({"ron artest": "Metta World Peace", "nene hilario": "Nene "}, names) == []
    assert len(check.former_name_faults({"chris jackson": "Mahmoud Abdul-Rauf"}, names)) == 1
    assert len(check.former_name_faults({"ron artest": "Ron Artest"}, names)) == 1


def test_every_former_name_checks_out_on_the_roster() -> None:
    """The nearest the offline suite can hold: the roster the tests read
    names from holds every later name once and no former name."""
    roster = [name for _id, name in json.loads((ROOT / "tests" / "names" / "players.json").read_text()) if name]
    assert check.former_name_faults(FORMER_NAMES, roster) == []
