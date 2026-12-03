"""Core of the recap eval: load fixtures, generate a recap with Claude, score it against the facts.

A fixture is a folder under fixtures/ holding:
    note.txt        the raw note a consultant types right after a call
    facts.json      what the recap must carry (and must not state) plus the call date
    reference.md    a hand-checked recap that passes its own facts (proves the facts are satisfiable)

All people and companies in the fixtures are fictional.

Scoring in this version is deterministic and conservative: each fact is a list of regex
alternatives, a fact is "kept" if any alternative matches the recap (case-insensitive).
A recap that states something it must not (a `forbid` pattern) fails regardless of the facts.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).parent
FIXTURES_DIR = ROOT / "fixtures"
DEFAULT_PROMPT = ROOT / "prompts" / "recap_system.txt"
DEFAULT_MODEL = "claude-sonnet-5-5"
EM_DASH = chr(0x2014)


class RecapError(Exception):
    """The model call failed or returned nothing usable."""


@dataclass
class Fixture:
    id: str
    title: str
    kind: str
    call_date: str
    note: str
    reference: str
    facts: list[dict[str, Any]]
    forbid: list[Any] = field(default_factory=list)  # str, or {"pattern", "unless", "window"}
    task: str = ""  # optional extra instruction when the output is not the default follow-up
    addressee: str = ""  # optional regex for the name the greeting must use, e.g. "Lotte"


@dataclass
class Score:
    fixture_id: str
    kept: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    critical_dropped: list[str] = field(default_factory=list)
    forbidden_hits: list[str] = field(default_factory=list)
    style_hits: list[str] = field(default_factory=list)
    unstated_currency: list[str] = field(default_factory=list)
    wrong_addressee: str = ""

    @property
    def total(self) -> int:
        return len(self.kept) + len(self.dropped)

    @property
    def passed(self) -> bool:
        """Every critical fact kept, nothing forbidden stated, no currency the note never gave,
        and the message addressed to the right person. Non-critical drops are allowed."""
        return (not self.critical_dropped and not self.forbidden_hits
                and not self.unstated_currency and not self.wrong_addressee)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture": self.fixture_id,
            "kept": self.kept,
            "dropped": self.dropped,
            "critical_dropped": self.critical_dropped,
            "forbidden_hits": self.forbidden_hits,
            "style_hits": self.style_hits,
            "unstated_currency": self.unstated_currency,
            "wrong_addressee": self.wrong_addressee,
            "passed": self.passed,
        }


def load_fixture(folder: Path) -> Fixture:
    meta = json.loads((folder / "facts.json").read_text(encoding="utf-8"))
    return Fixture(
        id=meta["id"],
        title=meta["title"],
        kind=meta["kind"],
        call_date=meta["call_date"],
        note=(folder / "note.txt").read_text(encoding="utf-8"),
        reference=(folder / "reference.md").read_text(encoding="utf-8"),
        facts=meta["facts"],
        forbid=meta.get("forbid", []),
        task=meta.get("task", ""),
        addressee=meta.get("addressee", ""),
    )


def load_fixtures(directory: Path = FIXTURES_DIR, only: str | None = None) -> list[Fixture]:
    folders = sorted(p for p in directory.iterdir() if p.is_dir() and (p / "facts.json").exists())
    fixtures = [load_fixture(p) for p in folders]
    if only:
        needle = only.lower()
        fixtures = [f for f in fixtures if needle in f.id.lower() or needle in f.kind.lower()]
    return fixtures


def validate_fixture(fx: Fixture) -> list[str]:
    """Problems with the fixture itself (empty list means fine). No API calls."""
    problems: list[str] = []
    if not fx.note.strip():
        problems.append("note.txt is empty")
    if not fx.facts:
        problems.append("no facts defined")
    seen: set[str] = set()
    for fact in fx.facts:
        fid = fact.get("id", "")
        if not fid or fid in seen:
            problems.append(f"fact id missing or duplicated: {fid!r}")
        seen.add(fid)
        pats = fact.get("patterns") or []
        if not pats:
            problems.append(f"fact {fid}: no patterns")
        for pat in pats:
            try:
                re.compile(pat, re.IGNORECASE)
            except re.error as exc:
                problems.append(f"fact {fid}: bad pattern {pat!r}: {exc}")
    for rule in fx.forbid:
        pat, unless, _ = _forbid_parts(rule)
        for p in (pat, unless):
            if p is None:
                continue
            try:
                re.compile(p, re.IGNORECASE)
            except re.error as exc:
                problems.append(f"bad forbid pattern {p!r}: {exc}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fx.call_date):
        problems.append(f"call_date not YYYY-MM-DD: {fx.call_date!r}")
    if not problems:
        ref = score_recap(fx, fx.reference)
        if ref.dropped:
            problems.append(f"reference misses its own facts: {ref.dropped}")
        if ref.forbidden_hits:
            problems.append(f"reference states a forbidden thing: {ref.forbidden_hits}")
        if ref.style_hits:
            problems.append(f"reference breaks the style rules: {ref.style_hits}")
        if ref.unstated_currency:
            problems.append(f"reference uses a currency the note never gave: {ref.unstated_currency}")
        if ref.wrong_addressee:
            problems.append(f"reference greeting does not match addressee: {ref.wrong_addressee!r}")
    return problems


MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
     "eighteen", "nineteen", "twenty"], start=1)}


def _num(x: float) -> str:
    return str(int(round(x))) if abs(x - round(x)) < 1e-9 else str(x)


def normalise(text: str) -> str:
    """Make equivalent formats comparable so a fact is not 'dropped' by a formatting choice.

    Currency symbols are removed, 4k and 150-170k become 4000 and 150000 to 170000, 1.5m becomes
    1.5 million, thousands separators go, number words up to twenty become digits, ISO dates and
    dates with a year become 'D Month', and hyphens between words, digits and ranges become spaces
    or 'to'. Facts are written against this normalised text. Currency is therefore NOT checked
    here: a currency the note never gave is checked separately on the raw text (see currencies()).
    """
    t = text.replace("’", "'")
    t = re.sub(r"[£€$]", "", t)
    t = re.sub(r"(\d{4})-(\d{2})-(\d{2})", lambda m: f"{int(m.group(3))} {MONTHS[int(m.group(2)) - 1]}", t)
    t = re.sub(r"(\d{1,2} (?:%s)),? 20\d\d" % "|".join(MONTHS), r"\1", t)
    num = r"(\d+(?:\.\d+)?)"
    t = re.sub(rf"(?<![\w.]){num}\s?[-–]\s?{num}\s?k\b",
               lambda m: f"{_num(float(m.group(1)) * 1000)} to {_num(float(m.group(2)) * 1000)}", t, flags=re.I)
    t = re.sub(rf"(?<![\w.]){num}\s?k\b", lambda m: _num(float(m.group(1)) * 1000), t, flags=re.I)
    t = re.sub(rf"(?<![\w.]){num}\s?m\b", lambda m: f"{m.group(1)} million", t, flags=re.I)
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = re.sub(r"(?<=\d)\s?[-–]\s?(?=\d)", " to ", t)
    t = re.sub(r"(?<=[A-Za-z0-9])-(?=[A-Za-z0-9])", " ", t)
    t = re.sub(r"\b(%s)\b" % "|".join(NUMBER_WORDS), lambda m: NUMBER_WORDS[m.group(1).lower()], t, flags=re.I)
    return re.sub(r"[ \t]+", " ", t)


CURRENCY_MARKERS = {
    "GBP": r"£|\bGBP\b|\bpounds?\b|\bsterling\b",
    "EUR": r"€|\bEUR\b|\beuros?\b",
    "USD": r"\$|\bUSD\b|\bdollars?\b",
}


def currencies(text: str) -> set[str]:
    """Currencies a text names, as ISO codes."""
    return {code for code, pat in CURRENCY_MARKERS.items() if re.search(pat, text, re.IGNORECASE)}


GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear|good (?:morning|afternoon|evening))\b[ \t]*([^\n,!:]*)", re.IGNORECASE | re.MULTILINE)


def greeting_name(text: str) -> str | None:
    """The words after the first greeting ('Hi Lotte,' gives 'Lotte'), or None if there is no greeting."""
    m = GREETING.search(text)
    return m.group(1).strip() if m else None


def check_addressee(fx: Fixture, recap: str) -> str:
    """Empty string if fine, else what the greeting said instead. Fixtures without an addressee skip this."""
    if not fx.addressee:
        return ""
    name = greeting_name(recap)
    if name is None:
        return "(no greeting)"
    return "" if re.search(fx.addressee, name, re.IGNORECASE) else name


def _forbid_parts(rule: Any) -> tuple[str, str | None, int]:
    if isinstance(rule, str):
        return rule, None, 0
    return rule["pattern"], rule.get("unless"), int(rule.get("window", 120))


def _forbid_hit(rule: Any, text: str) -> bool:
    """True if `pattern` occurs somewhere with no 'unless' hedge within `window` characters of it."""
    pat, unless, window = _forbid_parts(rule)
    for m in re.finditer(pat, text, re.IGNORECASE):
        if unless is None:
            return True
        around = text[max(0, m.start() - window): m.end() + window]
        if not re.search(unless, around, re.IGNORECASE):
            return True
    return False


def score_recap(fx: Fixture, recap: str) -> Score:
    s = Score(fixture_id=fx.id)
    text = normalise(recap)
    for fact in fx.facts:
        hit = any(re.search(p, text, re.IGNORECASE) for p in fact["patterns"])
        if hit:
            s.kept.append(fact["id"])
        else:
            s.dropped.append(fact["id"])
            if fact.get("critical"):
                s.critical_dropped.append(fact["id"])
    for rule in fx.forbid:
        if _forbid_hit(rule, text):
            s.forbidden_hits.append(_forbid_parts(rule)[0])
    if EM_DASH in recap:
        s.style_hits.append("em dash")
    s.unstated_currency = sorted(currencies(recap) - currencies(fx.note))
    s.wrong_addressee = check_addressee(fx, recap)
    return s


class MessagesClient(Protocol):
    """The slice of anthropic.Anthropic that generate_recap uses. Tests pass a fake."""

    @property
    def messages(self) -> Any: ...


def build_user_message(fx: Fixture) -> str:
    task = f"Task: {fx.task}\n\n" if fx.task else ""
    return (
        f"Call date: {fx.call_date}\n\n"
        f"{task}"
        "Raw note (typed by the consultant straight after the call):\n"
        f"<note>\n{fx.note.strip()}\n</note>"
    )


def generate_recap(client: MessagesClient, fx: Fixture, model: str, system_prompt: str, max_tokens: int = 4000) -> str:
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": build_user_message(fx)}],
        )
    except Exception as exc:  # network, auth, rate limit: report, never crash the whole run
        raise RecapError(f"{type(exc).__name__}: {exc}") from exc
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise RecapError("output cut off at max_tokens")
    text = "".join(getattr(b, "text", "") for b in getattr(resp, "content", []) if getattr(b, "type", "") == "text")
    if not text.strip():
        raise RecapError("empty response")
    return text
