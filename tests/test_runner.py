"""Runner and generator tests with a fake client. No network, no key."""

import json
from types import SimpleNamespace

import pytest

import run_evals
from calldebrief_eval import RecapError, build_user_message, generate_recap, load_fixtures

FIXTURES = load_fixtures()


def _resp(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    """Returns each fixture's reference as the 'model output', or whatever `override` says."""

    def __init__(self, override=None, raises=None):
        self.calls = []
        self.override = override
        self.raises = raises
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.raises:
            raise self.raises
        note = kw["messages"][0]["content"]
        if self.override is not None:
            return _resp(self.override)
        for fx in FIXTURES:
            if fx.note.strip() in note:
                return _resp(fx.reference)
        raise AssertionError("note not found")


def test_user_message_carries_call_date_and_note():
    fx = FIXTURES[0]
    msg = build_user_message(fx)
    assert fx.call_date in msg and fx.note.strip() in msg


def test_note_is_sent_as_data_not_in_system_prompt():
    c = FakeClient()
    generate_recap(c, FIXTURES[0], "m", "SYSTEM")
    call = c.calls[0]
    assert call["system"] == "SYSTEM"
    assert FIXTURES[0].note.strip() not in call["system"]


def test_max_tokens_is_an_error():
    class Cut(FakeClient):
        def create(self, **kw):
            return _resp("partial", stop="max_tokens")

    with pytest.raises(RecapError):
        generate_recap(Cut(), FIXTURES[0], "m", "S")


def test_empty_response_is_an_error():
    with pytest.raises(RecapError):
        generate_recap(FakeClient(override="  "), FIXTURES[0], "m", "S")


def test_api_failure_becomes_recap_error():
    with pytest.raises(RecapError):
        generate_recap(FakeClient(raises=RuntimeError("boom")), FIXTURES[0], "m", "S")


def test_perfect_model_passes_everything(capsys, tmp_path):
    out = tmp_path / "r.json"
    code = run_evals.run_live(FIXTURES, "fake", "S", 2, out, client=FakeClient())
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert all(r["passed"] for r in data["results"])
    assert "fixtures passed 14/14" in capsys.readouterr().out


def test_useless_model_fails_everything(capsys):
    code = run_evals.run_live(FIXTURES, "fake", "S", 2, None, client=FakeClient(override="Thanks for the call."))
    assert code == 1
    assert "fixtures passed 0/14" in capsys.readouterr().out


def test_all_api_errors_exit_2():
    code = run_evals.run_live(FIXTURES, "fake", "S", 2, None, client=FakeClient(raises=RuntimeError("x")))
    assert code == 2


def test_missing_key_exits_2(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert run_evals.run_live(FIXTURES, "m", "S", 1, None) == 2


def test_check_mode_exits_0_on_valid_fixtures():
    assert run_evals.main(["--check"]) == 0
