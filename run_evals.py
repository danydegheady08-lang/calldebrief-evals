"""Run the recap eval.

Usage:
    python run_evals.py --check                         # validate fixtures only, no API calls
    python run_evals.py                                 # live: generate and score every fixture
    python run_evals.py --only candidate                # fixtures whose id or kind contains the text
    python run_evals.py --model claude-haiku-5-5
    python run_evals.py --prompt prompts/recap_system.txt --workers 4 --out results/last_run.json

The API key is read from the ANTHROPIC_API_KEY environment variable only.
Exit code: 0 all passed, 1 some fixture failed, 2 could not run (bad fixtures, no key).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from calldebrief_eval import (
    DEFAULT_MODEL,
    DEFAULT_PROMPT,
    Fixture,
    RecapError,
    Score,
    generate_recap,
    load_fixtures,
    score_recap,
    validate_fixture,
)


def check_fixtures(fixtures: list[Fixture]) -> int:
    bad = 0
    for fx in fixtures:
        problems = validate_fixture(fx)
        status = "ok" if not problems else "PROBLEM"
        print(f"{status:8} {fx.id}  ({len(fx.facts)} facts, {sum(1 for f in fx.facts if f.get('critical'))} critical)")
        for p in problems:
            print(f"         - {p}")
        bad += bool(problems)
    print(f"\n{len(fixtures) - bad}/{len(fixtures)} fixtures valid")
    return 2 if bad else 0


def run_live(fixtures: list[Fixture], model: str, prompt: str, workers: int, out: Path | None, client=None) -> int:
    if client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
            return 2
        import anthropic

        client = anthropic.Anthropic()

    def one(fx: Fixture) -> tuple[Fixture, str | None, Score | None, str | None]:
        try:
            recap = generate_recap(client, fx, model, prompt)
        except RecapError as exc:
            return fx, None, None, str(exc)
        return fx, recap, score_recap(fx, recap), None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, fixtures))

    passed = errors = kept = total = 0
    rows = []
    print(f"model: {model}   fixtures: {len(fixtures)}\n")
    print(f"{'fixture':40} {'facts':>7}  result")
    print("-" * 70)
    for fx, recap, score, err in results:
        if err:
            errors += 1
            print(f"{fx.id:40} {'-':>7}  ERROR {err}")
            rows.append({"fixture": fx.id, "error": err})
            continue
        kept += len(score.kept)
        total += score.total
        passed += score.passed
        flag = "pass" if score.passed else "FAIL"
        print(f"{fx.id:40} {len(score.kept):>3}/{score.total:<3}  {flag}")
        for fid in score.critical_dropped:
            print(f"{'':40} {'':>7}  dropped (critical): {fid}")
        for pat in score.forbidden_hits:
            print(f"{'':40} {'':>7}  stated something forbidden: {pat}")
        for st in score.style_hits:
            print(f"{'':40} {'':>7}  style: {st}")
        rows.append({**score.to_dict(), "recap": recap})
    print("-" * 70)
    print(f"facts kept {kept}/{total}   fixtures passed {passed}/{len(fixtures)}   errors {errors}")
    print("pass = every critical fact kept and nothing forbidden stated")

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"model": model, "results": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"saved {out}")
    return 2 if errors == len(fixtures) else (0 if passed == len(fixtures) else 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="validate fixtures only")
    ap.add_argument("--only", help="filter fixtures by id or kind")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    fixtures = load_fixtures(only=args.only)
    if not fixtures:
        print("no fixtures matched", file=sys.stderr)
        return 2
    if args.check:
        return check_fixtures(fixtures)
    return run_live(fixtures, args.model, args.prompt.read_text(encoding="utf-8"), args.workers, args.out)


if __name__ == "__main__":
    sys.exit(main())
