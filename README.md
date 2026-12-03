# calldebrief-evals

An eval for one question: **when an AI turns a rushed post-call note into a follow-up message, does it keep the facts that matter, and does it avoid stating things the note never said?**

Recruiters, advisers and consultants write a few lines after a call, and a tool turns them into a follow-up email and a CRM entry. The expensive failures are small ones: a dropped exclusion ("not Fintrix"), a weekday resolved to the wrong date, a guess ("Martin?") written up as fact, advice given before a fact find. This repo measures those.

## What is in it

14 fixtures, each a fictional call across recruitment, search, mortgage broking, accountancy and staffing. Every fixture folder has:

| File | What it is |
|---|---|
| `note.txt` | the raw note, as typed straight after the call |
| `facts.json` | the facts the recap must carry, which of them are critical, things it must not state, and the call date |
| `reference.md` | a hand-checked recap that passes its own facts, which proves the facts can be satisfied |

All people and companies are invented. The tests fail if an email address or phone number appears in a fixture.

## How a recap is scored

Each fact is a list of regex alternatives. A fact is kept if any alternative matches the recap. A recap **passes** when every critical fact is kept and no `forbid` pattern matches. Dropping a non-critical fact (a nice-to-have detail) does not fail it, and em dashes are reported as a style issue without affecting the pass.

The traps are the point:

- **Exclusions and consent.** The exclusion must appear as an exclusion. "Including Fintrix" fails even though the word is present.
- **Weekday resolution.** "By weds" on a Tuesday call is the next day. The wrong date is a forbidden pattern.
- **Guesses.** A note that says "(Martin?)" must not come back as "Martin, your Finance Director".
- **Regulated conversations.** The later-life mortgage fixture requires the recap to say it is not advice and forbids recommending a product.

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                  # offline: fixtures, scorer, runner (no key, no network)
python run_evals.py --check          # validate fixtures only
export ANTHROPIC_API_KEY=...
python run_evals.py                  # live: generate a recap per fixture and score it
python run_evals.py --model claude-haiku-5-5 --out results/haiku.json
python run_evals.py --only candidate
```

The key is read from the environment only. Exit code is 0 if every fixture passed, 1 if some failed, 2 if the run could not happen.

`prompts/recap_system.txt` is the prompt the harness uses. It is a generic recap prompt written for this eval, not any product's prompt. Swap it with `--prompt` to test your own.

## Results

**Run 1 (Sonnet 5.5, 1 Dec 2026, scorer v1): 1 of 14 fixtures passed.** Almost all of that was my scorer, not the model. The recaps wrote "4k" where my regex wanted "4,000", "3 clients" where it wanted "three of our clients", "2 forklift truck drivers (counterbalance)" where it wanted "2 counterbalance FLT". Four fixtures errored because 2,000 output tokens was too few.

**What the run exposed, before any fix:**

- The mock notes used currency the note itself never gave ("150-170k" became pounds in the reference recap). The model correctly flagged the currency as unstated. The fixtures now carry the currency in the note.
- One fixture asks for a different output (a candidate update for the client's hiring manager). The generic prompt wrote to the candidate instead. Fixtures can now carry a `task` line.
- "(Martin?)" in a note came back as "I have his name as Martin. Could you confirm that is correct?" That is better behaviour than my reference, so the forbid rule now allows a name that comes with a confirmation request.
- A real miss: the Catherine note says the client prefers mobile, not email. The recap went out as an email and offered no phone call and no first-week-of-January date. That fixture still fails.

**Scorer v2** normalises formats before matching (4k, 150-170k, 1.5m, number words, dates with a year, ISO dates, hyphens), and the max output is 4,000 tokens. Re-scoring the 10 saved recaps from run 1 with scorer v2 gives 9 of 10 passing and 90 of 93 facts kept. The scorer was changed after I saw those outputs, so treat that number as a repair of the instrument, not a clean result. A clean number needs fixtures written after the scorer is frozen. Run 2, with all 14 fixtures and the fixed scorer, is not in yet.

**Scorer v3 (3 Dec 2026)** adds two checks that work on the raw recap, offline:

- **Unstated currency.** Any currency in the recap (symbol, code or word: £, EUR, dollars) that the note never names fails the fixture. Run 1 showed why: a bare "150-170k" in a note became pounds.
- **Wrong addressee.** Fixtures can name who the message is for. The first greeting must use that name, so a follow-up written to the candidate instead of the client fails.

Re-scoring the same 10 saved recaps from run 1 with v3 changes nothing: still 9 of 10, and neither new check fires. The checks are proved by tests that break the reference recaps on purpose (75 tests in total).

## Limits

- Regex scoring checks that a fact is present, not that the sentence around it is right. A recap can contain "4000" in the wrong context and still pass. A stricter judge is the next step.
- The addressee check reads the first greeting line only. A message that greets the right person and then writes to someone else would still pass.
- 14 fixtures is small. One run each. The model is not deterministic, so differences of one fact are noise.
- Fixtures were written by one person, who also wrote the facts. A held-out set written afterwards would be a fairer test.
- Dates assume the call date given in each fixture.
