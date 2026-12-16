"""QA Device Lab test runner: run the test suites by hand.

    python run_tests.py --ui                          # UI tests (Playwright) against http://127.0.0.1:8000
    python run_tests.py --be                          # BE tests (REST API over HTTP)
    python run_tests.py --be --ui                     # both, one after the other, one report
    python run_tests.py --ui --headed --slowmo 300    # watch the browser do it
    python run_tests.py --be --base-url https://qa-device-lab.onrender.com
    python run_tests.py --ui -k login                 # only tests whose name contains "login"
    python run_tests.py --be --ui --allure            # also build an Allure report (needs the Allure CLI)
    python run_tests.py --unit --be --ui --allure     # all 256 tests, one Allure report
    python run_tests.py --unit --be --ui --allure --publish   # ... and put the runs on the site (docs/allure)
    python run_tests.py --publish                     # only publish the existing runs to docs/allure

Both suites test a RUNNING app at --base-url. Every run writes its HTML report to the
Reports folder (Reports/<suite>-report_<date-time>.html) and opens it in your browser when
the run finishes (use --no-open to skip that). With --allure it also builds an Allure report
(Reports/allure-report/index.html), adds it to the runs index (Reports/allure-runs/index.html) and opens the index.
"""
import argparse
import getpass
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORTS_DIR = ROOT / "Reports"          # all HTML reports go here
ALLURE_RESULTS = REPORTS_DIR / "allure-results"    # raw results pytest writes during the run
ALLURE_REPORT = REPORTS_DIR / "allure-report"      # the latest Allure report (index.html)
ALLURE_RUNS = REPORTS_DIR / "allure-runs"          # one folder per run + index.html listing every run


def check_environment(need_browser: bool, need_allure: bool = False) -> None:
    """Stop with clear instructions when run with a Python that doesn't have the project's packages."""
    needed = ["pytest", "fastapi", "sqlalchemy", "httpx"] + (["playwright"] if need_browser else []) \
        + (["allure_pytest"] if need_allure else [])
    missing = [m for m in needed if importlib.util.find_spec(m) is None]
    if not missing:
        return
    print(f"\nThis Python is missing packages the tests need: {', '.join(missing)}")
    print(f"  Python used: {sys.executable}")
    if (ROOT / ".venv").exists():
        print("\nUse the project's virtual environment:")
        print("  .venv\\Scripts\\activate          (the prompt then starts with (.venv))")
        print("  python run_tests.py --ui        (use 'python', not 'python3')")
    print("\nIf the packages aren't installed yet:")
    print("  pip install -r requirements-dev.txt")
    print("  python -m playwright install chromium")
    sys.exit(2)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run QA Device Lab tests", formatter_class=argparse.RawTextHelpFormatter)
    suites = p.add_argument_group("what to run (any combination)")
    suites.add_argument("--unit", action="store_true",
                        help="unit tests: API & business rules, in-process, no server needed (tests/api, tests/rules)")
    suites.add_argument("--ui", action="store_true", help="Playwright UI tests (tests/ui)")
    suites.add_argument("--be", action="store_true", help="REST API tests over HTTP (tests/be)")

    app = p.add_argument_group("app under test")
    app.add_argument("--base-url", default="http://127.0.0.1:8000", help="app to test (default: %(default)s)")
    app.add_argument("--user", default="hezi-qa", help="app user to log in with (default: %(default)s)")
    app.add_argument("--password", default="hezi123", help="that user's password (default: the demo password)")
    app.add_argument("--admin-user", default="admin", help="admin user for admin-only actions (default: %(default)s)")
    app.add_argument("--admin-password", default="admin123", help="the admin's password (default: the demo password)")

    ui = p.add_argument_group("UI options")
    ui.add_argument("--browser", default="chromium", choices=["chromium", "firefox", "webkit"])
    ui.add_argument("--headed", action="store_true", help="show the browser window")
    ui.add_argument("--slowmo", type=int, default=0, metavar="MS", help="pause MS milliseconds between actions")

    out = p.add_argument_group("report")
    out.add_argument("--report", default=None, help="report file (default: Reports/<suite>-report_<date-time>.html)")
    out.add_argument("--no-open", action="store_true", help="don't open the report in the browser when done")
    out.add_argument("--publish", action="store_true",
                     help="put the newest Allure runs (docs/allure) + BE/UI report (docs/report/live.html) on the site")
    out.add_argument("--allure", action="store_true",
                     help="also build an Allure report: Reports/allure-report/index.html (needs the Allure CLI)")

    p.add_argument("-k", dest="keyword", help="only tests whose name matches this expression, e.g. -k login")
    args = p.parse_args()
    if not (args.ui or args.be or args.unit or args.publish):
        p.error("choose what to run: --unit, --be, --ui (any combination)")
    return args


def main() -> int:
    args = parse_args()
    if args.publish and not (args.ui or args.be or args.unit):     # only publish runs that already exist
        publish_to_site()
        return 0
    check_environment(need_browser=args.ui, need_allure=args.allure)

    # unit first, then BE (fast), then UI; one pytest session, so one report with a section per live suite
    selected = [name for name, on in (("unit", args.unit), ("be", args.be), ("ui", args.ui)) if on]
    live = [s for s in selected if s != "unit"]
    REPORTS_DIR.mkdir(exist_ok=True)
    report = Path(args.report).resolve() if args.report else \
        REPORTS_DIR / f"{'-'.join(selected)}-report_{datetime.now():%Y-%m-%d_%H-%M-%S}.html"

    print(f"\n=== {' + '.join(s.upper() for s in selected)} tests  ->  {args.base_url} ===\n")
    paths = ([str(ROOT / "tests" / "api"), str(ROOT / "tests" / "rules")] if args.unit else []) + \
        [str(ROOT / "tests" / s) for s in live]
    pytest_args = paths + [f"--run-{s}" for s in live] + [
        f"--app-url={args.base_url}",
        f"--app-user={args.user}",
        f"--app-password={args.password}",
        f"--app-admin-user={args.admin_user}",
        f"--app-admin-password={args.admin_password}",
        f"--ui-browser={args.browser}",
        f"--ui-slowmo={args.slowmo}",
        f"--test-report={report}",
        "-v", "-p", "no:cacheprovider",
    ]
    if args.headed:
        pytest_args.append("--ui-headed")
    if args.keyword:
        pytest_args += ["-k", args.keyword]
    if args.allure:
        pytest_args += [f"--alluredir={ALLURE_RESULTS}", "--clean-alluredir"]

    import pytest  # imported here so check_environment() can explain a missing install first

    code = pytest.main(pytest_args)
    if report.exists():
        print(f"\nTest report: {report}")
        if not args.no_open:
            webbrowser.open(report.as_uri())     # opens in your default browser
    else:
        print("\nNo report was written (no tests ran?)")
    if args.allure:
        build_allure_report(args, selected, open_it=not args.no_open)
    if args.publish:
        publish_to_site(report if live else None)
    return int(code)


def _run_info(args, selected: list[str], started: datetime) -> dict:
    """The run details shown at the top of the Allure report (and in the runs index)."""
    info = {
        "Run date / time": f"{started:%Y-%m-%d %H:%M:%S}",
        "Suites": " + ".join(s.upper() for s in selected),
        "Run by": getpass.getuser(),
        "Machine": f"{platform.node()} ({platform.system()} {platform.release()})",
        "Python": platform.python_version(),
    }
    if os.environ.get("GITHUB_ACTIONS") == "true":            # running in the CI pipeline
        env = os.environ
        run_no, event = env.get("GITHUB_RUN_NUMBER", "?"), env.get("GITHUB_EVENT_NAME", "")
        info["Run by"] = f"GitHub Actions, run #{run_no} ({event})"
        info["Triggered by"] = env.get("GITHUB_ACTOR", "")
        info["Commit"] = f"{env.get('GITHUB_SHA', '')[:7]} on {env.get('GITHUB_REF_NAME', '')}"
        info["CI run"] = (f"{env.get('GITHUB_SERVER_URL', '')}/{env.get('GITHUB_REPOSITORY', '')}"
                          f"/actions/runs/{env.get('GITHUB_RUN_ID', '')}")
        info["Machine"] = f"GitHub-hosted runner ({platform.system()} {platform.release()})"
    if any(s in ("be", "ui") for s in selected):
        info["Tested URL"] = args.base_url
        info["Tester user"] = args.user
        info["Admin user"] = args.admin_user
    if "ui" in selected:
        info["Browser"] = f"{args.browser} ({'headed' if args.headed else 'headless'})"
    if args.keyword:
        info["Filter (-k)"] = args.keyword
    return info


def build_allure_report(args, selected: list[str], open_it: bool) -> None:
    """Builds this run's Allure report, keeps a copy per run, and refreshes the runs index."""
    allure = shutil.which("allure")
    if not allure:
        print("\nAllure results are in Reports/allure-results, but the Allure CLI isn't installed,")
        print("so no Allure report was built.")
        print("  Install it once (needs Node.js from https://nodejs.org):  npm install -g allure")
        print("  Then build it:  allure generate Reports/allure-results -c allurerc.mjs -o Reports/allure-report")
        return
    started = datetime.now()
    info = _run_info(args, selected, started)
    run_dir = ALLURE_RUNS / f"{started:%Y-%m-%d_%H-%M-%S}"
    env = os.environ | {"ALLURE_RUN_INFO": json.dumps(info)}
    command = [allure, "generate", str(ALLURE_RESULTS), "-c", str(ROOT / "allurerc.mjs"), "-o", str(run_dir)]
    if subprocess.run(command, cwd=ROOT, env=env).returncode != 0 or not (run_dir / "index.html").exists():
        print("\nThe Allure CLI could not build the report (see its message above).")
        return

    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8")) \
        if (run_dir / "summary.json").exists() else {}
    (run_dir / "run.json").write_text(json.dumps({"info": info, "stats": summary.get("stats", {}),
                                                  "status": summary.get("status", "")}, indent=2), encoding="utf-8")
    shutil.copytree(run_dir, ALLURE_REPORT, dirs_exist_ok=True)          # Reports/allure-report = latest run
    index = write_runs_index()
    print(f"Allure report (this run): {ALLURE_REPORT / 'index.html'}")
    print(f"Allure runs index (history of every run): {index}")
    if open_it:
        webbrowser.open(index.as_uri())        # the runs index: newest run on top, each row opens its report


def write_runs_index(folder: Path = ALLURE_RUNS, on_site: bool = False) -> Path:
    """<folder>/index.html: one row per run, newest first, each linking to that run's report."""
    rows = []
    for n, run_json in enumerate(sorted(folder.glob("*/run.json"), reverse=True)):
        data = json.loads(run_json.read_text(encoding="utf-8"))
        info, stats = data.get("info", {}), data.get("stats", {})
        total, passed = stats.get("total", 0), stats.get("passed", 0)
        failed = stats.get("failed", 0) + stats.get("broken", 0)
        rate = f"{passed / total * 100:.0f}%" if total else "-"
        ok = data.get("status") == "passed"
        rows.append(
            f'<tr{" class=latest" if n == 0 else ""}><td><a href="{run_json.parent.name}/index.html">'
            f'{info.get("Run date / time", run_json.parent.name)}</a>{" <b>latest</b>" if n == 0 else ""}</td>'
            f'<td>{info.get("Suites", "")}</td><td>{total}</td><td class="p">{passed}</td>'
            f'<td class="{"f" if failed else ""}">{failed}</td><td>{stats.get("skipped", 0)}</td>'
            f'<td><span class="{"ok" if ok else "bad"}">{rate}</span></td>'
            f'<td>{info.get("Tested URL", "-")}</td><td>{info.get("Run by", "")}</td></tr>')
    html = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>QA Device Lab - Allure runs</title><style>"
            "body{font:15px system-ui,Segoe UI,sans-serif;margin:32px;color:#1b1d29;background:#f8f8fa}"
            "table{border-collapse:collapse;background:#fff;width:100%;border:1px solid #e7e7ec}"
            "th,td{padding:9px 14px;border-bottom:1px solid #eee;text-align:left}th{background:#fcfcfd;font-size:12px;"
            "text-transform:uppercase;color:#6b7080}a{color:#d6246e}.p{color:#1f8a5b}.f{color:#c93636;font-weight:600}"
            ".ok,.bad{padding:2px 9px;border-radius:99px;font-weight:600}.ok{background:#e7f6ee;color:#1f8a5b}"
            ".bad{background:#fdecec;color:#c93636}tr.latest td{background:#fdf6f9}tr.latest b{font-size:11px;"
            "color:#fff;background:#d6246e;border-radius:99px;padding:1px 7px;margin-left:6px}</style></head><body>"
            + ("<p><a href='../index.html'>&larr; QA Device Lab project site</a></p>" if on_site else "")
            + f"<h1>QA Device Lab - Allure runs</h1><p>{len(rows)} runs, newest first. Click a date to open that run's "
            "report. Trends across runs are in each report's History and the overview charts.</p>"
            "<table><tr><th>Run</th><th>Suites</th><th>Total</th><th>Passed</th><th>Failed</th><th>Skipped</th>"
            "<th>Pass rate</th><th>Tested URL</th><th>Run by</th></tr>" + "".join(rows) + "</table></body></html>")
    index = folder / "index.html"
    index.write_text(html, encoding="utf-8")
    return index


SITE_ALLURE = ROOT / "docs" / "allure"     # the Allure runs on the GitHub Pages site
SITE_MAX_RUNS = 5                          # newest runs kept on the site (each report is ~5 MB)
RUN_FOLDER = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")


SITE_LIVE_REPORT = ROOT / "docs" / "report" / "live.html"     # the custom BE + UI report on the site


def publish_to_site(live_report: Path | None = None) -> None:
    """Copies the newest Allure runs (and their index) to docs/allure, and the newest custom
    BE + UI report to docs/report/live.html, for GitHub Pages.

    docs/allure becomes a mirror of the newest SITE_MAX_RUNS runs in Reports/allure-runs:
    older run folders are removed from docs/allure (git history still has them).
    """
    runs = sorted((d for d in ALLURE_RUNS.glob("*") if d.is_dir() and (d / "run.json").exists()), reverse=True)
    if not runs:
        print("\nNothing to publish: no Allure runs yet. Run with --allure first.")
        return
    keep = runs[:SITE_MAX_RUNS]
    SITE_ALLURE.mkdir(parents=True, exist_ok=True)
    for old in SITE_ALLURE.iterdir():
        if old.is_dir() and RUN_FOLDER.match(old.name) and old.name not in {r.name for r in keep}:
            shutil.rmtree(old)
    for run in keep:
        target = SITE_ALLURE / run.name
        target.mkdir(exist_ok=True)
        for name in ("index.html", "run.json"):
            shutil.copy2(run / name, target / name)
    index = write_runs_index(SITE_ALLURE, on_site=True)
    # for the CI pipeline: the list of published runs and the history, so the next run can continue them
    (SITE_ALLURE / "runs.json").write_text(json.dumps([r.name for r in keep]), encoding="utf-8")
    history = REPORTS_DIR / "allure-history.jsonl"
    if history.exists():
        shutil.copy2(history, SITE_ALLURE / "history.jsonl")
    print(f"\nPublished {len(keep)} Allure run(s) to {index.parent}  (newest: {keep[0].name})")

    if live_report is None or not live_report.exists():      # publishing alone: take the newest BE / UI report
        candidates = sorted(REPORTS_DIR.glob("*report_*.html"), key=lambda f: f.stat().st_mtime, reverse=True)
        live_report = candidates[0] if candidates else None
    if live_report:
        SITE_LIVE_REPORT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(live_report, SITE_LIVE_REPORT)
        print(f"Published the BE + UI report {live_report.name} to {SITE_LIVE_REPORT.relative_to(ROOT)}")
    print("Commit and push docs/allure and docs/report to put them on the site.")


if __name__ == "__main__":
    sys.exit(main())
