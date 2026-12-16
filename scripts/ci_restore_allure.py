"""CI helper: bring back the Allure history and recent runs before the tests run.

A CI machine starts empty every time. So that trends and the runs list keep growing, this script
fills Reports/ with what earlier runs left behind:
  1. the runs committed in docs/allure (each has a run.json), then
  2. the history and runs published on the live site by the previous CI run
     (docs/allure/history.jsonl and runs.json, written by run_tests.py --publish).

Run from the project folder:  python scripts/ci_restore_allure.py https://shemesh-hezi.github.io/qa-device-lab
Never fails the build: if the site can't be reached, the pipeline just starts a fresh history.
"""
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "Reports"
RUNS = REPORTS / "allure-runs"
HISTORY = REPORTS / "allure-history.jsonl"


def _get(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except Exception as error:                      # noqa: BLE001 - any failure just means "nothing to restore"
        print(f"  could not fetch {url}: {error}")
        return None


def from_repo() -> int:
    count = 0
    for run_json in (ROOT / "docs" / "allure").glob("*/run.json"):
        target = RUNS / run_json.parent.name
        if not target.exists():
            shutil.copytree(run_json.parent, target)
            count += 1
    return count


def from_site(site: str) -> int:
    site = site.rstrip("/")
    history = _get(f"{site}/allure/history.jsonl")
    if history:
        HISTORY.write_bytes(history)
        print(f"  history: {len(history.splitlines())} earlier run(s)")
    manifest = _get(f"{site}/allure/runs.json")
    if not manifest:
        return 0
    count = 0
    for name in json.loads(manifest):
        target = RUNS / name
        if (target / "index.html").exists():
            continue
        page, info = _get(f"{site}/allure/{name}/index.html"), _get(f"{site}/allure/{name}/run.json")
        if page and info:
            target.mkdir(parents=True, exist_ok=True)
            (target / "index.html").write_bytes(page)
            (target / "run.json").write_bytes(info)
            count += 1
    return count


def main() -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    print(f"Restored {from_repo()} run(s) from docs/allure")
    if len(sys.argv) > 1:
        print(f"Restored {from_site(sys.argv[1])} run(s) from {sys.argv[1]}")


if __name__ == "__main__":
    main()
