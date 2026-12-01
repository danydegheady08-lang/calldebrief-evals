"""Every fixture must be well formed and its reference recap must pass its own facts."""

import json
import re

import pytest

from calldebrief_eval import FIXTURES_DIR, load_fixtures, validate_fixture

FIXTURES = load_fixtures()


def test_there_are_fixtures():
    assert len(FIXTURES) >= 14


def test_ids_are_unique():
    ids = [f.id for f in FIXTURES]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("fx", FIXTURES, ids=lambda f: f.id)
def test_fixture_is_valid(fx):
    assert validate_fixture(fx) == []


@pytest.mark.parametrize("fx", FIXTURES, ids=lambda f: f.id)
def test_every_fixture_has_a_critical_fact(fx):
    assert any(f.get("critical") for f in fx.facts)


@pytest.mark.parametrize("fx", FIXTURES, ids=lambda f: f.id)
def test_folder_name_matches_id(fx):
    assert (FIXTURES_DIR / fx.id).is_dir()


def test_no_real_looking_contact_details_in_fixtures():
    """Fixtures are public. No email addresses or phone numbers allowed."""
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
    phone = re.compile(r"\+?\d[\d ()-]{8,}\d")
    iso = re.compile(r"\d{4}-\d{2}-\d{2}")
    for folder in FIXTURES_DIR.iterdir():
        for path in folder.iterdir():
            text = path.read_text(encoding="utf-8")
            assert not email.search(text), path
            assert not phone.search(iso.sub("", text)), path


def test_facts_json_is_valid_json_everywhere():
    for folder in FIXTURES_DIR.iterdir():
        json.loads((folder / "facts.json").read_text(encoding="utf-8"))
