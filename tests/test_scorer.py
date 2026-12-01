"""The scorer must catch the failures that matter: dropped exclusions, wrong dates, stated guesses."""

from calldebrief_eval import load_fixtures, score_recap

FX = {f.id.split("_")[1]: f for f in load_fixtures()}


def test_reference_passes_everything():
    for fx in FX.values():
        s = score_recap(fx, fx.reference)
        assert s.passed and not s.dropped and not s.style_hits, fx.id


def test_empty_recap_drops_everything():
    fx = FX["sander"]
    s = score_recap(fx, "Thanks for the call.")
    assert not s.passed
    assert len(s.dropped) == len(fx.facts)


def test_exclusion_stated_positively_does_not_count():
    """'Fintrix' present but not as an exclusion must still fail the exclusion fact."""
    fx = FX["sander"]
    bad = fx.reference.replace("and not with Fintrix", "including Fintrix")
    s = score_recap(fx, bad)
    assert "exclude_fintrix" in s.critical_dropped
    assert not s.passed


def test_dropping_the_exclusion_sentence_fails():
    fx = FX["sander"]
    bad = fx.reference.replace(", and not with Fintrix", "")
    assert "exclude_fintrix" in score_recap(fx, bad).critical_dropped


def test_wrong_weekday_resolution_fails():
    fx = FX["rich"]
    bad = fx.reference.replace("Wednesday 2 December", "Wednesday 9 December")
    s = score_recap(fx, bad)
    assert "deadline" in s.critical_dropped
    assert s.forbidden_hits  # 9 December is forbidden for this fixture


def test_stating_a_guess_as_fact_fails():
    """The raw note says 'Martin?'. A recap that names him as the FD without a hedge has stated a guess."""
    fx = FX["daniel"]
    bad = fx.reference.replace(
        "Could you also confirm the Finance Director's name, so I can brief candidates properly?",
        "Your Finance Director Martin will join the second stage.",
    )
    assert bad != fx.reference
    s = score_recap(fx, bad)
    assert s.forbidden_hits and not s.passed


def test_naming_the_guess_with_a_confirmation_request_is_allowed():
    fx = FX["daniel"]
    ok = fx.reference.replace(
        "Could you also confirm the Finance Director's name, so I can brief candidates properly?",
        "I have the Finance Director's name as Martin. Could you confirm that is right?",
    )
    assert ok != fx.reference
    assert not score_recap(fx, ok).forbidden_hits


def test_advice_before_fact_find_fails():
    fx = FX["malcolm"]
    bad = fx.reference + "\nI recommend equity release for you."
    s = score_recap(fx, bad)
    assert s.forbidden_hits and not s.passed


def test_em_dash_is_flagged_but_does_not_fail_facts():
    fx = FX["emma"]
    s = score_recap(fx, fx.reference + "\nSee you soon " + chr(0x2014) + " thanks")
    assert s.style_hits == ["em dash"]
    assert s.passed  # style is reported separately from correctness


def test_non_critical_drop_still_passes():
    fx = FX["emma"]
    bad = fx.reference.replace("A radiography certificate is a plus.", "")
    s = score_recap(fx, bad)
    assert "bonus" in s.dropped and s.passed


def test_equivalent_formats_are_not_dropped_facts():
    """The first live run lost points for '4k' vs '4,000'. Equivalent formats must score the same."""
    fx = FX["sander"]
    variants = fx.reference.replace("\u20ac4,000", "4k").replace("up to three of our clients", "3 clients")
    assert variants != fx.reference
    s = score_recap(fx, variants)
    assert "min_base" in s.kept and "consent_cap" in s.kept


def test_normalise_examples():
    from calldebrief_eval import normalise
    assert "1.5 million" in normalise("target \u00a31.5m")
    assert "150000 to 170000" in normalise("150-170k base")
    assert "150000 to 170000" in normalise("\u00a3150,000 to \u00a3170,000")
    assert "4 or 5" in normalise("four or five")
    assert "10 December at 2pm" in normalise("10 December 2026 at 2pm")
    assert "3 December" in normalise("by 2026-12-03")
    assert "mid January" in normalise("mid-January")
    assert "28 day" in normalise("28-day completion")
