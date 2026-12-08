"""QA Device Lab test runner: run the live test suites by hand.

    python run_tests.py --ui                          # UI tests (Playwright) against http://127.0.0.1:8000
    python run_tests.py --be                          # BE tests (REST API over HTTP)
    python run_tests.py --be --ui                     # both, one after the other, one report
    python run_tests.py --ui --headed --slowmo 300    # watch the browser do it
    python run_tests.py --be --base-url https://qa-device-lab.onrender.com
    python run_tests.py --ui -k login                 # only tests whose name contains "login"

Both suites test a RUNNING app at --base-url. Every run writes its HTML report to the
Reports folder (Reports/<suite>-report_<date-time>.html) and opens it in your browser when
the run finishes (use --no-open to skip that).
"""
import argparse
import importlib.util
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORTS_DIR = ROOT / "Reports"          # all HTML reports go here


def check_environment(need_browser: bool) -> None:
    """Stop with clear instructions when run with a Python that doesn't have the project's packages."""
    needed = ["pytest", "fastapi", "sqlalchemy", "httpx"] + (["playwright"] if need_browser else [])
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
    suites = p.add_argument_group("what to run (one or both)")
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

    p.add_argument("-k", dest="keyword", help="only tests whose name matches this expression, e.g. -k login")
    args = p.parse_args()
    if not (args.ui or args.be):
        p.error("choose what to run: --ui, --be, or both")
    return args


def main() -> int:
    args = parse_args()
    check_environment(need_browser=args.ui)

    # BE first (fast), then UI; one pytest session, so one report with a section per suite
    selected = [name for name, on in (("be", args.be), ("ui", args.ui)) if on]
    REPORTS_DIR.mkdir(exist_ok=True)
    report = Path(args.report).resolve() if args.report else \
        REPORTS_DIR / f"{'-'.join(selected)}-report_{datetime.now():%Y-%m-%d_%H-%M-%S}.html"

    print(f"\n=== {' + '.join(s.upper() for s in selected)} tests  ->  {args.base_url} ===\n")
    pytest_args = [str(ROOT / "tests" / s) for s in selected] + [f"--run-{s}" for s in selected] + [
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

    import pytest  # imported here so check_environment() can explain a missing install first

    code = pytest.main(pytest_args)
    if report.exists():
        print(f"\nTest report: {report}")
        if not args.no_open:
            webbrowser.open(report.as_uri())     # opens in your default browser
    else:
        print("\nNo report was written (no tests ran?)")
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
