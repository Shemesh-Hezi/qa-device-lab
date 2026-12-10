"""Builds the 'Every test' catalog on the GitHub Pages site (docs/index.html) from the code.

It asks pytest to collect every test (unit, BE and UI; nothing is run), reads each test's
docstring, and rewrites the part of docs/index.html between the test-catalog markers.
Run it after adding or changing tests:

    python scripts/build_test_catalog.py
"""
import re
import sys
from collections import defaultdict
from html import escape
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "index.html"
START, END = "<!-- test-catalog:start -->", "<!-- test-catalog:end -->"

LAYERS = [   # (title, tool, folders)
    ("API &amp; business rules", "pytest + FastAPI TestClient, in-process", ("tests/api/", "tests/rules/")),
    ("Live REST API (BE)", "pytest + httpx over real HTTP: run_tests.py --be", ("tests/be/",)),
    ("UI end-to-end", "Playwright + Page Objects: run_tests.py --ui", ("tests/ui/",)),
]


class _Collector:
    def __init__(self):
        self.items = []

    def pytest_collection_finish(self, session):
        for item in session.items:
            fn = getattr(item, "function", None)
            doc = (fn.__doc__ or "").strip().splitlines()[0].strip() if fn and fn.__doc__ else ""
            param = item.callspec.id if hasattr(item, "callspec") else None
            self.items.append((item.nodeid.split("::")[0], item.originalname, doc, param))


def _describe(name: str, doc: str) -> str:
    if doc:
        return doc
    text = re.sub(r"^test_", "", name)
    text = re.sub(r"^br0?(\d+)_", lambda m: f"BR-{m.group(1)}: ", text)
    text = text.replace("_", " ")
    return text[:1].upper() + text[1:]


def build() -> tuple[str, int]:
    collector = _Collector()
    code = pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")], plugins=[collector])
    if code not in (0, 5):
        sys.exit(f"pytest could not collect the tests (exit code {code})")

    grouped = defaultdict(lambda: defaultdict(dict))        # layer -> file -> name -> {doc, params}
    for path, name, doc, param in collector.items:
        layer = next(i for i, (_, _, folders) in enumerate(LAYERS) if path.startswith(folders))
        entry = grouped[layer][path].setdefault(name, {"doc": doc, "params": []})
        if param:
            entry["params"].append(param)

    total = len(collector.items)
    parts = [START,
             '<h3 id="catalog" style="margin-top:34px">Every test, by suite</h3>',
             f'<p class="section-lead">All {total} tests, listed from the code by '
             '<code>scripts/build_test_catalog.py</code>. Open a suite to see each test and what it checks.</p>']
    for i, (title, tool, _) in enumerate(LAYERS):
        files = grouped[i]
        count = sum(max(1, len(e["params"])) for f in files.values() for e in f.values())
        parts.append(f'<details class="catalog"><summary><b>{title}</b> · {count} tests'
                     f'<span class="muted"> · {tool}</span></summary>')
        for path in sorted(files):
            tests = files[path]
            n = sum(max(1, len(e["params"])) for e in tests.values())
            parts.append(f'<h4><code>{escape(path)}</code> <span class="muted">· {n}</span></h4>')
            parts.append('<table class="cat"><tbody>')
            for name, e in tests.items():
                runs = (f' <span class="runs" title="{escape(", ".join(e["params"]))}">×{len(e["params"])}</span>'
                        if e["params"] else "")
                parts.append(f'<tr><td>{escape(_describe(name, e["doc"]))}{runs}</td>'
                             f'<td><code>{escape(name)}</code></td></tr>')
            parts.append("</tbody></table>")
        parts.append("</details>")
    parts.append(END)
    return "\n".join(parts), total


def main() -> None:
    html, total = build()
    page = PAGE.read_text(encoding="utf-8")
    if START not in page:
        sys.exit(f"Markers {START} / {END} not found in {PAGE}")
    before, rest = page.split(START, 1)
    after = rest.split(END, 1)[1]
    PAGE.write_text(before + html + after, encoding="utf-8")
    print(f"Test catalog updated: {total} tests -> {PAGE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
