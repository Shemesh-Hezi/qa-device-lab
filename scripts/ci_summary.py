"""CI helper: writes a short results summary onto the GitHub Actions run page.

GitHub shows whatever is written to the file in $GITHUB_STEP_SUMMARY at the top of the run page.
Reads this run's Allure summary (Reports/allure-report/summary.json) and adds links to the reports.
Run from the project folder:  python scripts/ci_summary.py https://shemesh-hezi.github.io/qa-device-lab
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    site = (sys.argv[1] if len(sys.argv) > 1 else "").rstrip("/")
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    summary_file = ROOT / "Reports" / "allure-report" / "summary.json"
    stats = json.loads(summary_file.read_text(encoding="utf-8")).get("stats", {}) if summary_file.exists() else {}
    total, passed = stats.get("total", 0), stats.get("passed", 0)
    failed = stats.get("failed", 0) + stats.get("broken", 0)
    green = total > 0 and failed == 0

    run_url = (f"{os.environ.get('GITHUB_SERVER_URL', '')}/{os.environ.get('GITHUB_REPOSITORY', '')}"
               f"/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}")
    lines = [
        f"## {'✅ All tests passed' if green else '❌ Tests failed' if total else '⚠️ No test results'}",
        "",
        "| Total | Passed | Failed | Skipped |",
        "|---|---|---|---|",
        f"| {total} | {passed} | {failed} | {stats.get('skipped', 0)} |",
        "",
    ]
    if green:
        lines += [
            "**Reports (published to the site):**",
            f"- [Allure run history]({site}/allure/) (this run is on top, marked *latest*)",
            f"- [BE + UI report]({site}/report/live.html)",
            f"- [Coverage]({site}/coverage/)",
            "",
            "The site updates a minute or two after this run finishes. The app on Render is **not** deployed by CI.",
        ]
    else:
        lines += [
            "**The site was not updated.** To see what failed: scroll down to **Artifacts** on "
            f"[this run's page]({run_url}), download `test-reports-run-{os.environ.get('GITHUB_RUN_NUMBER', '')}`, "
            "unzip it and open `Reports/allure-report/index.html`.",
        ]
    text = "\n".join(lines) + "\n"
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(text)
    print(text)


if __name__ == "__main__":
    main()
