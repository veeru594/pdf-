"""
ab_compare.py — head-to-head: PRODUCTION (regex+Claude) vs NATIVE (regex-free).
Runs BOTH pipelines on each PDF and prints verdict / score / key extraction
side by side. PAID: 2 Claude calls per letter. Keep the letter count small.

Usage: ./.venv/Scripts/python.exe native/ab_compare.py "A.pdf" ["B.pdf" ...]
"""
import sys, asyncio, logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fitz; fitz.TOOLS.mupdf_display_errors(False)
logging.basicConfig(level=logging.WARNING)

from main import _run_pipeline           # production pipeline (regex + Claude)
from native.run_native import run_one    # native pipeline (regex-free)
import time


async def production(path: str):
    data = Path(path).read_bytes()
    return await _run_pipeline(data, Path(path).name, len(data)//1024, time.time())


def line(tag, r, ls):
    print(f"  {tag:11} {r.verdict:14} {r.overall_score:>3}/100  "
          f"gate={'Y' if r.hard_gate_triggered else '-'}  "
          f"company={ls.get('company_name')!r} type={ls.get('employment_type')!r} "
          f"phone={ls.get('company_email') and '' or ''}{ls.get('company_domain')!r}")


async def main():
    for path in sys.argv[1:]:
        print("\n" + "=" * 78 + f"\n{Path(path).name}\n" + "=" * 78)
        # production
        try:
            pr = await production(path)
            pls = pr.letter_summary
            print(f"  PRODUCTION  {pr.verdict:14} {pr.overall_score:>3}/100  gate={'Y' if pr.hard_gate_triggered else '-'}")
            print(f"              company={pls.get('company_name')!r}  type={pls.get('employment_type')!r}  phone={pls.get('company_domain')!r}")
        except Exception as e:
            print(f"  PRODUCTION  FAILED: {e}")
        # native
        try:
            out = run_one(path); nr = out["result"]; nf = out["fields"]; u = out["usage"]
            print(f"  NATIVE      {nr.verdict:14} {nr.overall_score:>3}/100  gate={'Y' if nr.hard_gate_triggered else '-'}")
            print(f"              company={nf.company_name!r}  type={nf.employment_type!r}  phone={nf.company_phone!r}")
            print(f"              native pillars img/sig/text/date = "
                  f"{nr.score_breakdown.image_tampering.score:g}/{nr.score_breakdown.signature_tampering.score:g}/"
                  f"{nr.score_breakdown.text_tampering.score:g}/{nr.score_breakdown.date_tampering.score:g}  "
                  f"(out={u['output']} tok)")
        except Exception as e:
            print(f"  NATIVE      FAILED: {e}")


if __name__ == "__main__":
    asyncio.run(main())
