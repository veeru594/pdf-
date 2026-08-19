"""
_ab_cli.py — internal helper for the root-level ab_compare.py A/B tool.

Runs the PRODUCTION pipeline on one PDF and prints its result as JSON on
stdout. Exists only so ab_compare.py can get a production result via
subprocess (its own Python process) instead of importing production.app in
the same interpreter as native.app — both packages are named "app", so they
can't share one process. Not part of the production service itself.
"""
import sys, json, time, asyncio
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import _run_pipeline


async def _main(path: str):
    data = Path(path).read_bytes()
    result = await _run_pipeline(data, Path(path).name, len(data) // 1024, time.time())
    print(json.dumps(result.model_dump()))


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1]))
