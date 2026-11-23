"""
run_fixtures.py — check the native pipeline against hand-reviewed fixture letters.

Each fixtures/<id>.expected.json holds the CORRECT answers from manual review (never
model output). The PDFs live OUTSIDE the repo in FIXTURE_DIR and are matched by sha256.

  ../.venv/Scripts/python.exe run_fixtures.py            # PAID: 1 Claude call per fixture, writes dumps
  ../.venv/Scripts/python.exe run_fixtures.py --check    # FREE: grade the newest existing dump per fixture
  ../.venv/Scripts/python.exe run_fixtures.py --replay   # FREE: re-score newest live dump through current code

Expected-file keys:
  sha256         the letter's sha256 (hex)
  as_of          "YYYY-MM-DD" — pins offer-age / future-date checks
  expect         {"dotted.path.into.dump": value | [any, of, these]}
                 e.g. "label", "extracted.employment_type", "salary_math.math_consistent"
  must_flag      [{"any": [substring, ...], "severity": "yellow"?, "desc": "..."}]
                 — some flag's title+text contains one of the substrings (and has that severity)
  must_not_flag  [substring, ...]  — no flag's title+text contains it (case-insensitive)
  must_not_repeat [substring, ...] — at most one flag contains it
  skip           "reason" — fixture not runnable yet (e.g. PDF not available)
  truth, ungraded — kept for later stages; NOT graded
"""
import sys, os, re, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_native as rn

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def get(d, dotted):
    for k in dotted.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def same(want, got):
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try: return float(got) == float(want)
        except (TypeError, ValueError): return False
    if isinstance(want, str) and isinstance(got, str):
        norm = lambda x: " ".join(x.lower().replace("-", " ").replace("_", " ").split())
        # "Fixed-Term" == "fixed term" == "Fixed-Term Contract" (until employment_type is an enum)
        alias = lambda x: norm(x).removesuffix(" contract").removeprefix("contract/")
        return alias(want) == alias(got)   # + "Contract/Fixed-term" (the prompt's own label)
    return want == got


def grade(exp: dict, dump: dict) -> list[str]:
    """Return the list of failures (empty = pass)."""
    fails = []
    for path, want in exp.get("expect", {}).items():
        got = get(dump, path)
        ok = any(same(w, got) for w in want) if isinstance(want, list) else same(want, got)
        if not ok:
            fails.append(f"{path}: want {want!r}, got {got!r}")
    flags = [(f"{f['title']}: {f.get('text', '')}".lower(), f.get("severity")) for f in dump.get("flags", [])]
    notes = [(f"{f['title']}: {f.get('text', '')}".lower(), f.get("severity")) for f in dump.get("notes", [])]
    for need in exp.get("must_flag", []):        # flags or notes; must_not_flag checks flags only
        if not any(any(k.lower() in t for k in need["any"]) and sev == need.get("severity", sev)
                   for t, sev in flags + notes):
            fails.append(f"missing flag: {need.get('desc') or need['any']}")
    for bad in exp.get("must_not_flag", []):
        rx = re.compile(rf"(?<!\w){re.escape(bad.lower())}(?!\w)")   # whole word: "CIN" ≠ "medicine"
        hit = [t[:70] for t, _ in flags if rx.search(t)]
        if hit:
            fails.append(f"flag must NOT appear: {bad!r} (got {hit})")
    for once in exp.get("must_not_repeat", []):
        n = sum(once.lower() in t for t, _ in flags)
        if n > 1:
            fails.append(f"flag repeated {n}x: {once!r}")
    return fails


def newest_dump(sha: str, live_only=False):
    ds = sorted(rn.DUMP_DIR.glob(f"{sha[:12]}_*.json"), key=lambda p: p.stat().st_mtime)
    if live_only:
        ds = [p for p in ds if "_replay_" not in p.name]
    return ds[-1] if ds else None


def main():
    # run_fixtures.py [--live|--check|--replay] [F2 F5 ...]   (ids filter; default = all)
    args = sys.argv[1:]
    mode = args.pop(0) if args and args[0].startswith("--") else "--live"
    ids = set(args)
    total = passed = 0
    for ef in sorted(FIXTURES.glob("*.expected.json")):
        fid = ef.name.split(".")[0]
        if ids and fid not in ids:
            continue
        exp = json.loads(ef.read_text(encoding="utf-8"))
        if exp.get("skip"):
            print(f"[SKIP] {fid}: {exp['skip']}"); continue
        sha, as_of = exp["sha256"], rn._as_of(exp.get("as_of"))
        try:
            if mode == "--check":     # grade EVERY live dump of this fixture, one row per run
                dps = sorted((p for p in rn.DUMP_DIR.glob(f"{sha[:12]}_*.json") if "_replay_" not in p.name),
                             key=lambda p: p.stat().st_mtime)
                if not dps: raise FileNotFoundError("no dump yet")
            elif mode == "--replay":
                src = newest_dump(sha, live_only=True)
                if not src: raise FileNotFoundError("no live dump to replay")
                os.environ["AS_OF"] = exp.get("as_of") or ""
                dps = [rn.replay(str(src))[1]]
            else:
                out = rn.run_one(rn.find_pdf(sha), as_of)
                dps = [rn.write_dump(out, as_of)]
                print(f"  cost ~Rs {rn.cost_inr(out['usage']):.2f}")
        except Exception as e:
            print(f"[ERROR] {fid}: {e}"); total += 1; continue
        for run, dp in enumerate(dps, 1):
            fails = grade(exp, json.loads(dp.read_text(encoding="utf-8")))
            total += 1; passed += not fails
            print(f"[{'PASS' if not fails else 'FAIL'}] {fid} run {run}  ({dp.name})")
            for f in fails:
                print(f"     - {f}")
    print(f"\n{passed}/{total} pass")


if __name__ == "__main__":
    main()
