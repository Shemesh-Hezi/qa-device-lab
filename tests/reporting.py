"""Builds the run report for the live test suites (UI and BE): one self-contained HTML file.

Part 1: summary (number of tests, date/time, who ran it, browser, results per suite).
Then one drill-down section per suite that ran: description / expected / actual / result / comment.
"""
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from tests.allure_support import on_record

SUITE_TITLES = {"ui": "UI tests (Playwright)", "be": "BE tests (REST API)"}


@dataclass
class TestRecord:
    __test__ = False              # tell pytest this is not a test class

    nodeid: str
    suite: str = ""               # "ui" or "be"
    title: str = ""
    expected: list[str] = field(default_factory=list)
    actuals: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    status: str = "Not run"
    error: str = ""
    screenshot: str = ""          # base64 PNG, only for failed UI tests
    duration: float = 0.0

    # used by the tests
    def expect(self, text: str) -> None:
        self.expected.append(text)
        on_record(self, "expect", text)

    def actual(self, text: str) -> None:
        self.actuals.append(text)
        on_record(self, "actual", text)

    def note(self, text: str) -> None:
        self.comments.append(text)
        on_record(self, "note", text)


def _lines(items: list[str]) -> str:
    return "<br>".join(escape(i) for i in items) if items else '<span class="muted">–</span>'


def _counts(records: list[TestRecord]) -> dict:
    passed = sum(r.status == "Passed" for r in records)
    failed = sum(r.status == "Failed" for r in records)
    skipped = sum(r.status == "Skipped" for r in records)
    rate = f"{passed / (passed + failed) * 100:.0f}%" if passed + failed else "–"
    return {"passed": passed, "failed": failed, "skipped": skipped, "total": len(records), "rate": rate}


def _rows(records: list[TestRecord]) -> str:
    rows = []
    for i, r in enumerate(records, 1):
        actual = list(r.actuals)
        if r.status == "Failed" and r.error:
            actual.append(f"FAILED: {r.error}")
        shot = (f'<details><summary>Screenshot</summary><img src="data:image/png;base64,{r.screenshot}" '
                f'alt="screenshot at failure"></details>') if r.screenshot else ""
        rows.append(f"""
        <tr class="{r.status.lower()}">
          <td class="num">{i}</td>
          <td><b>{escape(r.title)}</b><div class="node">{escape(r.nodeid)}</div></td>
          <td>{_lines(r.expected)}</td>
          <td>{_lines(actual)}{shot}</td>
          <td><span class="pill {r.status.lower()}">{r.status}</span><div class="muted">{r.duration:.1f}s</div></td>
          <td>{_lines(r.comments)}</td>
        </tr>""")
    return "".join(rows) or '<tr><td colspan="6">No tests were run.</td></tr>'


def write_report(path: str, records: list[TestRecord], info: dict) -> str:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    suites = list(dict.fromkeys(r.suite for r in records if r.suite in SUITE_TITLES))   # in the order they ran
    total = _counts(records)
    verdict = "PASSED" if total["failed"] == 0 and total["passed"] > 0 else ("FAILED" if total["failed"] else "NO TESTS RUN")
    suite_names = " + ".join(s.upper() for s in suites) or "No"

    per_suite_rows = "".join(
        f"""<tr><td>{SUITE_TITLES[s]}</td><td class="n">{c['passed']}</td><td class="n">{c['failed']}</td>
            <td class="n">{c['skipped']}</td><td class="n"><b>{c['total']}</b></td><td class="n">{c['rate']}</td></tr>"""
        for s in suites for c in [_counts([r for r in records if r.suite == s])])

    sections = "".join(f"""
  <h2>{n}. {SUITE_TITLES[s]}</h2>
  <table>
    <thead><tr><th>#</th><th>Test description</th><th>Expected</th><th>Actual</th><th>Result</th><th>Comment</th></tr></thead>
    <tbody>{_rows([r for r in records if r.suite == s])}</tbody>
  </table>""" for n, s in enumerate(suites, 2))

    browser_row = (f"<tr><td>Browser</td><td>{escape(info.get('browser', ''))}</td></tr>" if "ui" in suites else "")

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QA Device Lab · {suite_names} test report · {info['started']:%Y-%m-%d %H:%M}</title>
<style>
  :root {{ --line:#e7e7ec; --ink:#1b1d29; --muted:#6b7080; --accent:#d6246e;
           --ok:#1f8a5b; --ok-soft:#e7f6ee; --bad:#c93636; --bad-soft:#fdecec; --gray:#f0f0f3; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:#f8f8fa; color:var(--ink); font:14px/1.5 Inter,"Segoe UI",system-ui,sans-serif; }}
  .wrap {{ max-width:1280px; margin:0 auto; padding:28px 24px 60px; }}
  h1 {{ margin:0 0 4px; font-size:24px; }} h2 {{ font-size:18px; margin:30px 0 12px; }}
  .muted {{ color:var(--muted); font-size:12.5px; }}
  .verdict {{ display:inline-block; padding:4px 12px; border-radius:999px; font-weight:700; font-size:13px; margin-left:10px; vertical-align:middle; }}
  .verdict.PASSED {{ background:var(--ok-soft); color:var(--ok); }} .verdict.FAILED {{ background:var(--bad-soft); color:var(--bad); }}
  .verdict.NO {{ background:var(--gray); color:var(--muted); }}
  .grid {{ display:grid; grid-template-columns: 1fr 1.2fr; gap:18px; align-items:start; }}
  table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); border-radius:10px; overflow:hidden; }}
  th {{ text-align:left; font-size:11.5px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted);
        padding:10px 12px; border-bottom:1px solid var(--line); background:#fcfcfd; }}
  td {{ padding:10px 12px; border-bottom:1px solid #f0f0f4; vertical-align:top; }}
  tr:last-child td {{ border-bottom:0; }}
  table.info td:first-child {{ color:var(--muted); width:150px; }}
  .counts td {{ font-size:15px; }} .counts .n, .counts th.n {{ text-align:right; }}
  .counts tr.total td {{ font-weight:700; background:#fcfcfd; }}
  .num {{ color:var(--muted); width:36px; }}
  .node {{ color:var(--muted); font-size:11.5px; font-family:ui-monospace,Consolas,monospace; margin-top:2px; word-break:break-all; }}
  .pill {{ display:inline-block; padding:2px 9px; border-radius:999px; font-size:12px; font-weight:700; }}
  .pill.passed {{ background:var(--ok-soft); color:var(--ok); }} .pill.failed {{ background:var(--bad-soft); color:var(--bad); }}
  .pill.skipped, .pill.not {{ background:var(--gray); color:var(--muted); }}
  tr.failed td {{ background:#fffafa; }}
  details summary {{ cursor:pointer; color:var(--accent); margin-top:6px; }}
  details img {{ margin-top:8px; max-width:520px; border:1px solid var(--line); border-radius:6px; }}
  .bar {{ height:10px; border-radius:999px; background:var(--gray); overflow:hidden; display:flex; margin-top:12px; }}
  .bar span.p {{ background:var(--ok); }} .bar span.f {{ background:var(--bad); }}
</style></head>
<body><div class="wrap">
  <h1>QA Device Lab · Test report <span class="verdict {verdict.split()[0]}">{verdict}</span></h1>
  <div class="muted">{suite_names} tests · generated by run_tests.py</div>

  <h2>1. Summary</h2>
  <div class="grid">
    <table class="info">
      <tr><td>Number of tests</td><td><b>{total['total']}</b></td></tr>
      <tr><td>Date / time of run</td><td>{info['started']:%A, %d %b %Y, %H:%M:%S}</td></tr>
      <tr><td>Duration</td><td>{info.get('duration', 0):.1f} seconds</td></tr>
      <tr><td>Run by</td><td>{escape(info['run_by'])} <span class="muted">on {escape(info['machine'])}</span></td></tr>
      <tr><td>App user</td><td>{escape(info.get('app_user', ''))}</td></tr>
      {browser_row}
      <tr><td>Tested URL</td><td>{escape(info.get('base_url', ''))}</td></tr>
    </table>
    <div>
      <table class="counts">
        <tr><th>Suite</th><th class="n">Passed</th><th class="n">Failed</th><th class="n">Skipped</th><th class="n">Total</th><th class="n">Pass rate</th></tr>
        {per_suite_rows}
        <tr class="total"><td>All tests</td><td class="n">{total['passed']}</td><td class="n">{total['failed']}</td>
          <td class="n">{total['skipped']}</td><td class="n">{total['total']}</td><td class="n">{total['rate']}</td></tr>
      </table>
      <div class="bar"><span class="p" style="width:{total['passed'] / total['total'] * 100 if total['total'] else 0:.1f}%"></span>
        <span class="f" style="width:{total['failed'] / total['total'] * 100 if total['total'] else 0:.1f}%"></span></div>
    </div>
  </div>
  {sections or '<h2>2. Tests</h2><p>No tests were run.</p>'}
</div></body></html>"""
    out.write_text(html, encoding="utf-8")
    return str(out.resolve())
